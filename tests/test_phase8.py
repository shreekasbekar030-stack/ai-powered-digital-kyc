"""The local nine-step demo, plus the reviewer summary and the storage switch."""

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from app.adapters.supabase_store import SupabaseObjectStore
from app.db.apply import apply_schema
from app.main import create_app
from app.settings import get_settings
from tests.test_submit import SHARP, _auth, _png

ADMIN_URL = "postgresql://kyc:kyc@localhost:5432/kyc"
TEST_URL = "postgresql://kyc:kyc@localhost:5432/kyc_test"
REVIEWER = {"X-Reviewer-Key": "local-demo-reviewer"}
PROFILE = {
    "full_name": "Asha R Iyer",
    "date_of_birth": "1994-03-02",
    "gender": "female",
    "pan": "AAAAA9999A",
    "ovd_type": "passport",
    "ovd_number": "Z1234567",
    "address": "12 Sample Street, Pune, Maharashtra 411001",
}


@pytest.fixture(scope="module")
def database_url() -> str:
    try:
        with psycopg.connect(ADMIN_URL, autocommit=True) as connection:
            exists = connection.execute("SELECT 1 FROM pg_database WHERE datname = 'kyc_test'").fetchone()
            if exists is None:
                connection.execute("CREATE DATABASE kyc_test")
    except psycopg.OperationalError as exc:
        pytest.fail(f"Postgres is not available for the demo script: {exc}")
    apply_schema(TEST_URL)
    return TEST_URL


def _client(database_url: str, tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("LOCAL_STORE_DIR", str(tmp_path))
    monkeypatch.setenv("REVIEWER_API_KEY", "local-demo-reviewer")
    monkeypatch.setenv("VISION_API_KEY", "")
    monkeypatch.setenv("OBJECT_STORE", "local")
    get_settings.cache_clear()
    with psycopg.connect(database_url) as connection:
        connection.execute("TRUNCATE applications CASCADE")
        connection.commit()
    return TestClient(create_app())


def _upload(client: TestClient, created: dict, slot: str, declared_type: str, data: bytes, name: str) -> None:
    response = client.post(
        f"/api/applications/{created['id']}/documents",
        headers=_auth(created["access_token"]),
        data={"slot": slot, "declared_type": declared_type},
        files={"file": (name, data, "image/png")},
    )
    assert response.status_code == 201, response.text


def _open_case(client: TestClient) -> dict:
    created = client.post("/api/applications", json={"product": "savings"})
    assert created.status_code == 201, created.text
    body = created.json()
    headers = _auth(body["access_token"])
    consent = client.post(
        f"/api/applications/{body['id']}/consent",
        headers=headers,
        json={"consent_version": "consent.v1", "accepted": True},
    )
    assert consent.status_code == 200, consent.text
    _upload(client, body, "pan", "pan", SHARP, "pan.png")
    _upload(client, body, "ovd", "passport", _png(900, 3), "passport.png")
    first = client.put(f"/api/applications/{body['id']}/confirmation", headers=headers, json=PROFILE)
    assert first.status_code == 200, first.text
    edited = {**PROFILE, "full_name": "Asha Edited Iyer"}
    second = client.put(f"/api/applications/{body['id']}/confirmation", headers=headers, json=edited)
    assert second.status_code == 200, second.text
    assert second.json()["confirmed_profile"]["full_name"] == "Asha Edited Iyer"
    name_change = next(item for item in second.json()["diff"] if item["field"] == "full_name")
    assert name_change["change"] in {"edited", "filled"}
    _upload(client, body, "selfie", "selfie", _png(900, 4), "selfie.png")
    _upload(client, body, "liveness_secondary", "liveness_secondary", _png(900, 5), "turn.png")
    submitted = client.post(f"/api/applications/{body['id']}/submit", headers=headers)
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "in_review"
    return body


def test_nine_step_script_on_a_clean_database(database_url, tmp_path, monkeypatch) -> None:
    with _client(database_url, tmp_path, monkeypatch) as client:
        first = _open_case(client)
        headers = _auth(first["access_token"])
        recapture = client.post(
            f"/api/review/applications/{first['id']}/actions",
            headers=REVIEWER,
            json={"action": "recapture", "note": "Replace the PAN photo.", "slots": ["pan"]},
        )
        assert recapture.status_code == 200, recapture.text
        assert recapture.json()["status"] == "recapture_required"
        _upload(client, first, "pan", "pan", _png(900, 6), "pan-again.png")
        replaced = client.get(f"/api/applications/{first['id']}", headers=headers)
        assert replaced.json()["status"] == "collecting"
        again = client.post(f"/api/applications/{first['id']}/submit", headers=headers)
        assert again.status_code == 200, again.text
        assert again.json()["status"] == "in_review"

        approved = client.post(
            f"/api/review/applications/{first['id']}/actions",
            headers=REVIEWER,
            json={"action": "approve", "note": "The sample fields were checked by hand.", "slots": []},
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["status"] == "approved"
        assert approved.json()["ready_for_account_opening"] is True
        assert approved.json()["reference_code"] == first["reference_code"]
        detail = client.get(f"/api/review/applications/{first['id']}", headers=REVIEWER)
        timeline = detail.json()["timeline"]
        stamps = [item["created_at"] for item in timeline]
        assert stamps == sorted(stamps)
        assert timeline[0]["actor_type"] == "system"
        assert any(item["actor_type"] == "reviewer" and item["event_type"] == "reviewer_action" for item in timeline)

        second = _open_case(client)
        declined = client.post(
            f"/api/review/applications/{second['id']}/actions",
            headers=REVIEWER,
            json={"action": "decline", "note": "The sample case is closed.", "slots": []},
        )
        assert declined.status_code == 200, declined.text
        assert declined.json()["status"] == "declined"
        assert declined.json()["ready_for_account_opening"] is False
        blocked = client.post(
            f"/api/applications/{second['id']}/documents",
            headers=_auth(second["access_token"]),
            data={"slot": "pan", "declared_type": "pan"},
            files={"file": ("pan.png", _png(900, 7), "image/png")},
        )
        assert blocked.status_code == 409

        counts = client.get("/api/review/counts", headers=REVIEWER)
        assert counts.status_code == 200, counts.text
        body = counts.json()
        assert body["by_status"]["approved"] == 1
        assert body["by_status"]["declined"] == 1
        assert body["route_approve_share"] == 0.0
        assert body["override_share"] == 1.0
        assert body["median_run_seconds"] is not None
        assert body["recapture_by_slot"] == {}
    get_settings.cache_clear()


def test_supabase_storage_is_selected_without_a_network_call(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", TEST_URL)
    monkeypatch.setenv("LOCAL_STORE_DIR", str(tmp_path))
    monkeypatch.setenv("OBJECT_STORE", "supabase")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "service-role")
    monkeypatch.setenv("VISION_API_KEY", "")
    get_settings.cache_clear()
    app = create_app()
    assert isinstance(app.state.cases.store, SupabaseObjectStore)
    get_settings.cache_clear()


def test_supabase_store_calls_the_private_bucket() -> None:
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url)))
        if request.method == "GET":
            return httpx.Response(200, content=b"png")
        return httpx.Response(200)

    store = SupabaseObjectStore(
        "https://example.supabase.co",
        "service-role",
        transport=httpx.MockTransport(handler),
    )
    store.put("applications/1/pan/2", b"png", "image/png")
    assert store.get("applications/1/pan/2") == b"png"
    store.delete("applications/1/pan/2")
    assert [method for method, _url in seen] == ["POST", "GET", "DELETE"]
    assert seen[0][1].endswith("/storage/v1/object/kyc-documents/applications/1/pan/2")


def test_supabase_store_fails_closed_without_credentials() -> None:
    store = SupabaseObjectStore("", "")
    with pytest.raises(OSError):
        store.put("applications/1/pan/2", b"png", "image/png")
