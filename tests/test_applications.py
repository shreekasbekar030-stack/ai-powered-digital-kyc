"""API tests for the phase 1 case shell. They use the local Postgres database."""

import logging
from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.db.apply import apply_schema
from app.domain.files import MAX_BYTES
from app.main import create_app
from app.settings import get_settings

ADMIN_URL = "postgresql://kyc:kyc@localhost:5432/kyc"
TEST_URL = "postgresql://kyc:kyc@localhost:5432/kyc_test"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


class FailingStore:
    def put(self, key: str, data: bytes, mime: str) -> None:
        del key, data, mime
        raise OSError("disk full")

    def get(self, key: str) -> bytes:
        raise FileNotFoundError(key)

    def delete(self, key: str) -> None:
        return None


@pytest.fixture(scope="session")
def database_url() -> str:
    try:
        with psycopg.connect(ADMIN_URL, autocommit=True) as connection:
            exists = connection.execute(
                "SELECT 1 FROM pg_database WHERE datname = 'kyc_test'"
            ).fetchone()
            if exists is None:
                connection.execute("CREATE DATABASE kyc_test")
    except psycopg.OperationalError as exc:
        pytest.fail(f"Postgres is not available for phase 1 tests: {exc}")
    apply_schema(TEST_URL)
    return TEST_URL


@pytest.fixture
def client(database_url: str, tmp_path, monkeypatch) -> Iterator[TestClient]:
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("LOCAL_STORE_DIR", str(tmp_path))
    get_settings.cache_clear()
    with psycopg.connect(database_url) as connection:
        connection.execute("TRUNCATE applications CASCADE")
        connection.commit()
    with TestClient(create_app()) as test_client:
        yield test_client
    get_settings.cache_clear()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create(client: TestClient, product: str = "savings") -> dict:
    response = client.post("/api/applications", json={"product": product})
    assert response.status_code == 201, response.text
    return response.json()


def _consent(client: TestClient, created: dict) -> None:
    response = client.post(
        f"/api/applications/{created['id']}/consent",
        headers=_auth(created["access_token"]),
        json={"consent_version": "consent.v1", "accepted": True},
    )
    assert response.status_code == 200, response.text


def _upload(
    client: TestClient,
    created: dict,
    content: bytes,
    slot: str = "pan",
    declared_type: str = "pan",
    filename: str = "pan.png",
    extra_files: list | None = None,
) -> object:
    files = [("file", (filename, content, "image/png"))]
    if extra_files:
        files.extend(extra_files)
    return client.post(
        f"/api/applications/{created['id']}/documents",
        headers=_auth(created["access_token"]),
        data={"slot": slot, "declared_type": declared_type},
        files=files,
    )


def _count(database_url: str, query: str, params: tuple) -> int:
    with psycopg.connect(database_url) as connection:
        row = connection.execute(query, params).fetchone()
    assert row is not None
    return int(row[0])


def test_ec_b1_product_is_required(client: TestClient) -> None:
    response = client.post("/api/applications", json={})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_ec_b2_only_savings_is_accepted(client: TestClient) -> None:
    response = client.post("/api/applications", json={"product": "current"})
    assert response.status_code == 422
    assert _count(TEST_URL, "SELECT count(*) FROM applications", ()) == 0


def test_create_returns_the_token_once_and_get_does_not(client: TestClient) -> None:
    created = _create(client)
    assert created["reference_code"].startswith("KYC-")
    assert len(created["reference_code"]) == 10
    assert created["status"] == "draft"
    fetched = client.get(f"/api/applications/{created['id']}", headers=_auth(created["access_token"]))
    assert fetched.status_code == 200
    body = fetched.json()
    assert "access_token" not in body
    assert "access_token_hash" not in body
    assert body["reference_code"] == created["reference_code"]
    assert body["current_documents"] == []


def test_two_creates_have_distinct_tokens(client: TestClient) -> None:
    first = _create(client)
    second = _create(client)
    assert first["id"] != second["id"]
    assert first["access_token"] != second["access_token"]
    assert first["reference_code"] != second["reference_code"]


def test_ec_a1_missing_bearer_token_is_401(client: TestClient) -> None:
    created = _create(client)
    response = client.get(f"/api/applications/{created['id']}")
    assert response.status_code == 401
    assert created["reference_code"] not in response.text


def test_ec_a2_token_for_another_case_is_403(client: TestClient) -> None:
    first = _create(client)
    second = _create(client)
    response = client.get(f"/api/applications/{second['id']}", headers=_auth(first["access_token"]))
    assert response.status_code == 403
    assert second["reference_code"] not in response.text


def test_ec_a7_logs_do_not_contain_the_access_token(client: TestClient, caplog) -> None:
    kyc_logger = logging.getLogger("kyc")
    kyc_logger.addHandler(caplog.handler)
    caplog.set_level(logging.INFO, logger="kyc")
    created = _create(client)
    assert created["access_token"] not in caplog.text
    kyc_logger.removeHandler(caplog.handler)


def test_ec_b4_upload_from_draft_is_409(client: TestClient) -> None:
    created = _create(client)
    response = _upload(client, created, PNG)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "invalid_state"


def test_ec_b5_rejected_consent_stays_draft(client: TestClient, database_url: str) -> None:
    created = _create(client)
    response = client.post(
        f"/api/applications/{created['id']}/consent",
        headers=_auth(created["access_token"]),
        json={"consent_version": "consent.v1", "accepted": False},
    )
    assert response.status_code == 422
    assert _count(
        database_url,
        "SELECT count(*) FROM audit_events WHERE application_id = %s AND event_type = 'consent_accepted'",
        (created["id"],),
    ) == 0
    fetched = client.get(f"/api/applications/{created['id']}", headers=_auth(created["access_token"]))
    assert fetched.json()["status"] == "draft"


def test_ec_b6_unknown_consent_version_is_422(client: TestClient) -> None:
    created = _create(client)
    response = client.post(
        f"/api/applications/{created['id']}/consent",
        headers=_auth(created["access_token"]),
        json={"consent_version": "consent.v0", "accepted": True},
    )
    assert response.status_code == 422


def test_ec_b7_second_consent_does_not_write_another_event(client: TestClient, database_url: str) -> None:
    created = _create(client)
    _consent(client, created)
    again = client.post(
        f"/api/applications/{created['id']}/consent",
        headers=_auth(created["access_token"]),
        json={"consent_version": "consent.v1", "accepted": True},
    )
    assert again.status_code == 200
    assert _count(
        database_url,
        "SELECT count(*) FROM audit_events WHERE application_id = %s AND event_type = 'consent_accepted'",
        (created["id"],),
    ) == 1


def test_consent_writes_audit_events(client: TestClient, database_url: str) -> None:
    created = _create(client)
    _consent(client, created)
    assert _count(
        database_url,
        "SELECT count(*) FROM audit_events WHERE application_id = %s AND event_type = 'application_created'",
        (created["id"],),
    ) == 1
    assert _count(
        database_url,
        "SELECT count(*) FROM audit_events WHERE application_id = %s AND event_type = 'status_changed'",
        (created["id"],),
    ) == 1


def test_text_file_and_oversized_file_are_400(client: TestClient, database_url: str) -> None:
    created = _create(client)
    _consent(client, created)
    text = _upload(client, created, b"not an image")
    oversized = _upload(client, created, b"a" * (9 * 1024 * 1024))
    assert text.status_code == 400
    assert oversized.status_code == 400
    assert _count(
        database_url,
        "SELECT count(*) FROM documents WHERE application_id = %s",
        (created["id"],),
    ) == 0


def test_ec_c3_exactly_eight_megabytes_is_stored(client: TestClient) -> None:
    created = _create(client)
    _consent(client, created)
    payload = b"\x89PNG\r\n\x1a\n" + b"\x00" * (MAX_BYTES - 8)
    response = _upload(client, created, payload)
    assert response.status_code == 201
    assert response.json()["byte_size"] == MAX_BYTES


def test_two_pan_uploads_keep_one_current_and_two_events(client: TestClient, database_url: str) -> None:
    created = _create(client)
    _consent(client, created)
    first = _upload(client, created, PNG, filename="first.png")
    second = _upload(client, created, PNG + b"x", filename="../../etc/passwd.png")
    assert first.status_code == 201
    assert second.status_code == 201
    assert _count(
        database_url,
        "SELECT count(*) FROM documents WHERE application_id = %s AND slot = 'pan' AND is_current",
        (created["id"],),
    ) == 1
    assert _count(
        database_url,
        "SELECT count(*) FROM documents WHERE application_id = %s AND slot = 'pan'",
        (created["id"],),
    ) == 2
    assert _count(
        database_url,
        "SELECT count(*) FROM audit_events WHERE application_id = %s AND event_type = 'file_stored'",
        (created["id"],),
    ) == 2
    with psycopg.connect(database_url) as connection:
        keys = connection.execute(
            "SELECT storage_key FROM documents WHERE application_id = %s",
            (created["id"],),
        ).fetchall()
    assert all("passwd" not in key[0] for key in keys)
    listed = client.get(f"/api/applications/{created['id']}", headers=_auth(created["access_token"]))
    assert len(listed.json()["current_documents"]) == 1
    assert listed.json()["current_documents"][0]["document_id"] == second.json()["document_id"]


def test_document_bytes_round_trip(client: TestClient) -> None:
    created = _create(client)
    _consent(client, created)
    uploaded = _upload(client, created, PNG)
    document_id = uploaded.json()["document_id"]
    content = client.get(
        f"/api/applications/{created['id']}/documents/{document_id}/content",
        headers=_auth(created["access_token"]),
    )
    assert content.status_code == 200
    assert content.content == PNG


def test_ec_c7_slot_and_type_must_agree(client: TestClient) -> None:
    created = _create(client)
    _consent(client, created)
    response = _upload(client, created, PNG, slot="pan", declared_type="passport")
    assert response.status_code == 422


def test_ec_c6_unknown_slot_and_two_files_are_400(client: TestClient) -> None:
    created = _create(client)
    _consent(client, created)
    unknown = _upload(client, created, PNG, slot="utility_bill", declared_type="pan")
    two = _upload(
        client,
        created,
        PNG,
        extra_files=[("file", ("other.png", PNG, "image/png"))],
    )
    assert unknown.status_code == 400
    assert two.status_code == 400


def test_ec_c13_upload_onto_declined_is_409(client: TestClient, database_url: str) -> None:
    created = _create(client)
    _consent(client, created)
    with psycopg.connect(database_url) as connection:
        connection.execute("UPDATE applications SET status = 'declined' WHERE id = %s", (created["id"],))
        connection.commit()
    response = _upload(client, created, PNG)
    assert response.status_code == 409


def test_ec_b8_consent_after_decline_is_409(client: TestClient, database_url: str) -> None:
    created = _create(client)
    with psycopg.connect(database_url) as connection:
        connection.execute("UPDATE applications SET status = 'declined' WHERE id = %s", (created["id"],))
        connection.commit()
    response = client.post(
        f"/api/applications/{created['id']}/consent",
        headers=_auth(created["access_token"]),
        json={"consent_version": "consent.v1", "accepted": True},
    )
    assert response.status_code == 409


def test_ec_c10_store_failure_writes_no_document_row(database_url: str, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("LOCAL_STORE_DIR", str(tmp_path))
    get_settings.cache_clear()
    with psycopg.connect(database_url) as connection:
        connection.execute("TRUNCATE applications CASCADE")
        connection.commit()
    with TestClient(create_app(store=FailingStore())) as test_client:
        created = _create(test_client)
        _consent(test_client, created)
        response = _upload(test_client, created, PNG)
    assert response.status_code == 503
    assert _count(
        database_url,
        "SELECT count(*) FROM documents WHERE application_id = %s",
        (created["id"],),
    ) == 0
    get_settings.cache_clear()
