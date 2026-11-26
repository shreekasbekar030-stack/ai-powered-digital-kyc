"""Reviewer approve, decline, and recapture. The router still cannot decline."""

from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.adapters.fake_biometrics import FakeFaceMatcher, FakeLiveness
from app.adapters.stubs import AccountOpeningStub
from app.db.apply import apply_schema
from app.domain.extraction import extraction_document
from app.main import create_app
from app.settings import get_settings
from tests.test_submit import ADDRESS, SHARP, FakeExtractor, _auth, _frames, _png, _profile, _ready

ADMIN_URL = "postgresql://kyc:kyc@localhost:5432/kyc"
TEST_URL = "postgresql://kyc:kyc@localhost:5432/kyc_test"
REVIEWER_KEY = "local-demo-reviewer"


class StepClock:
    def __init__(self) -> None:
        self.current = datetime(2026, 11, 25, tzinfo=timezone.utc)

    def now(self) -> datetime:
        value = self.current
        self.current += timedelta(seconds=1)
        return value


class BrokenLiveness:
    def assess(self, straight: bytes, turned: bytes) -> object:
        del straight, turned
        raise RuntimeError("detector down")


def _extractor(pan_number: str) -> FakeExtractor:
    pan = extraction_document(
        "pan",
        full_name="Asha R Iyer",
        date_of_birth="1994-03-02",
        document_number=pan_number,
    )
    ovd = extraction_document(
        "driving_licence",
        full_name="Asha R Iyer",
        date_of_birth="1994-03-02",
        document_number="MH0120190012345",
        address=ADDRESS,
        expiry_date="2099-01-01",
    )
    ovd["portrait_bbox"] = {"x": 0.1, "y": 0.1, "w": 0.4, "h": 0.5}
    return FakeExtractor({"pan": pan, "driving_licence": ovd})


def _app(database_url: str, tmp_path, monkeypatch, **kwargs) -> TestClient:
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("LOCAL_STORE_DIR", str(tmp_path))
    monkeypatch.setenv("REVIEWER_API_KEY", REVIEWER_KEY)
    get_settings.cache_clear()
    with psycopg.connect(database_url) as connection:
        connection.execute("TRUNCATE applications CASCADE")
        connection.commit()
    return TestClient(create_app(clock=StepClock(), **kwargs))


def _queue(
    client: TestClient,
    pan_number: str = "ABCDE1234F",
    expected: str = "in_review",
) -> tuple[dict, dict]:
    created = _ready(client)
    _frames(client, created, turned=_png(900, 11))
    headers = _auth(created["access_token"])
    confirmed = client.put(
        f"/api/applications/{created['id']}/confirmation",
        headers=headers,
        json=_profile(pan=pan_number),
    )
    assert confirmed.status_code == 200, confirmed.text
    submitted = client.post(f"/api/applications/{created['id']}/submit", headers=headers)
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == expected, submitted.text
    return created, headers


def _reviewer(key: str | None = REVIEWER_KEY) -> dict[str, str]:
    if key is None:
        return {}
    return {"X-Reviewer-Key": key}


@pytest.fixture(scope="module")
def database_url() -> str:
    try:
        with psycopg.connect(ADMIN_URL, autocommit=True) as connection:
            exists = connection.execute("SELECT 1 FROM pg_database WHERE datname = 'kyc_test'").fetchone()
            if exists is None:
                connection.execute("CREATE DATABASE kyc_test")
    except psycopg.OperationalError as exc:
        pytest.fail(f"Postgres is not available for phase 5 tests: {exc}")
    apply_schema(TEST_URL)
    return TEST_URL


def test_reviewer_route_rejects_a_missing_key_and_an_applicant_token(database_url, tmp_path, monkeypatch) -> None:
    with _app(
        database_url,
        tmp_path,
        monkeypatch,
        extractor=_extractor("ABCDE1234F"),
        face_matcher=FakeFaceMatcher(0.90),
        liveness=FakeLiveness("pass"),
    ) as client:
        missing = client.get("/api/review/queue")
        assert missing.status_code == 401
        created = client.post("/api/applications", json={"product": "savings"})
        token = created.json()["access_token"]
        applicant = client.get("/api/review/queue", headers=_auth(token))
        assert applicant.status_code == 403
        opened = client.get("/api/review/queue", headers=_reviewer())
        assert opened.status_code == 200
    get_settings.cache_clear()


def test_high_severity_approval_requires_a_note_and_records_an_override(database_url, tmp_path, monkeypatch) -> None:
    accounts = AccountOpeningStub()
    with _app(
        database_url,
        tmp_path,
        monkeypatch,
        extractor=_extractor("ABCDE1234F"),
        accounts=accounts,
        face_matcher=FakeFaceMatcher(0.90),
        liveness=FakeLiveness("pass"),
    ) as client:
        created, headers = _queue(client)
        empty = client.post(
            f"/api/review/applications/{created['id']}/actions",
            headers=_reviewer(),
            json={"action": "approve", "note": "   "},
        )
        assert empty.status_code == 422
        assert accounts.calls == 0
        assert client.get(f"/api/applications/{created['id']}", headers=headers).json()["status"] == "in_review"
        approved = client.post(
            f"/api/review/applications/{created['id']}/actions",
            headers=_reviewer(),
            json={"action": "approve", "note": "PAN mismatch reviewed against the sample registry."},
        )
        assert approved.status_code == 200, approved.text
        body = approved.json()
        assert body["status"] == "approved"
        assert body["override"] is True
        assert body["ready_for_account_opening"] is True
        assert accounts.calls == 1
        again = client.post(
            f"/api/review/applications/{created['id']}/actions",
            headers=_reviewer(),
            json={"action": "approve", "note": "Again"},
        )
        assert again.status_code == 409
        detail = client.get(f"/api/review/applications/{created['id']}", headers=_reviewer())
        timeline = [item["event_type"] for item in detail.json()["timeline"]]
        assert timeline.index("routed") < timeline.index("reviewer_action")
        human = next(item for item in detail.json()["timeline"] if item["event_type"] == "reviewer_action")
        system = next(item for item in detail.json()["timeline"] if item["event_type"] == "routed")
        assert human["actor_type"] == "reviewer"
        assert system["actor_type"] == "system"
    get_settings.cache_clear()
    with psycopg.connect(database_url) as connection:
        override = connection.execute(
            "SELECT override FROM decisions WHERE actor_type = 'reviewer'"
        ).fetchone()[0]
    assert override is True


def test_decline_requires_a_note(database_url, tmp_path, monkeypatch) -> None:
    with _app(
        database_url,
        tmp_path,
        monkeypatch,
        extractor=_extractor("ABCDE1234F"),
        face_matcher=FakeFaceMatcher(0.90),
        liveness=FakeLiveness("pass"),
    ) as client:
        created, headers = _queue(client)
        empty = client.post(
            f"/api/review/applications/{created['id']}/actions",
            headers=_reviewer(),
            json={"action": "decline", "note": ""},
        )
        assert empty.status_code == 422
        declined = client.post(
            f"/api/review/applications/{created['id']}/actions",
            headers=_reviewer(),
            json={"action": "decline", "note": "The sample PAN does not match."},
        )
        assert declined.status_code == 200, declined.text
        assert declined.json()["status"] == "declined"
        fetched = client.get(f"/api/applications/{created['id']}", headers=headers)
        assert fetched.json()["status"] == "declined"
        assert fetched.json()["reviewer_note"] == "The sample PAN does not match."
        assert fetched.json()["ready_for_account_opening"] is False
    get_settings.cache_clear()


def test_recapture_asks_for_a_new_pan_and_a_second_run(database_url, tmp_path, monkeypatch) -> None:
    with _app(
        database_url,
        tmp_path,
        monkeypatch,
        extractor=_extractor("ABCDE1234F"),
        face_matcher=FakeFaceMatcher(0.90),
        liveness=FakeLiveness("pass"),
    ) as client:
        created, headers = _queue(client)
        empty = client.post(
            f"/api/review/applications/{created['id']}/actions",
            headers=_reviewer(),
            json={"action": "recapture", "note": "Replace the PAN.", "slots": []},
        )
        assert empty.status_code == 422
        sent = client.post(
            f"/api/review/applications/{created['id']}/actions",
            headers=_reviewer(),
            json={"action": "recapture", "note": "Replace the PAN.", "slots": ["pan"]},
        )
        assert sent.status_code == 200, sent.text
        assert sent.json()["status"] == "recapture_required"
        waiting = client.get(f"/api/applications/{created['id']}", headers=headers)
        assert waiting.json()["recapture_slots"] == ["pan"]
        blocked = client.post(f"/api/applications/{created['id']}/submit", headers=headers)
        assert blocked.status_code == 409
        uploaded = client.post(
            f"/api/applications/{created['id']}/documents",
            headers=headers,
            data={"slot": "pan", "declared_type": "pan"},
            files={"file": ("pan-new.png", _png(900, 12), "image/png")},
        )
        assert uploaded.status_code == 201, uploaded.text
        replaced = client.get(f"/api/applications/{created['id']}", headers=headers)
        assert replaced.json()["status"] == "collecting"
        submitted = client.post(f"/api/applications/{created['id']}/submit", headers=headers)
        assert submitted.status_code == 200, submitted.text
    get_settings.cache_clear()
    with psycopg.connect(database_url) as connection:
        runs = connection.execute("SELECT count(*) FROM verification_runs").fetchone()[0]
    assert runs == 2


def test_unavailable_case_can_be_declined_but_not_approved(database_url, tmp_path, monkeypatch) -> None:
    with _app(
        database_url,
        tmp_path,
        monkeypatch,
        extractor=_extractor("AAAAA9999A"),
        face_matcher=FakeFaceMatcher(0.90),
        liveness=BrokenLiveness(),
    ) as client:
        created, headers = _queue(client, pan_number="AAAAA9999A", expected="verification_unavailable")
        assert client.get(f"/api/applications/{created['id']}", headers=headers).json()["status"] == (
            "verification_unavailable"
        )
        approved = client.post(
            f"/api/review/applications/{created['id']}/actions",
            headers=_reviewer(),
            json={"action": "approve", "note": "Trying to approve an unfinished run."},
        )
        assert approved.status_code == 409
        declined = client.post(
            f"/api/review/applications/{created['id']}/actions",
            headers=_reviewer(),
            json={"action": "decline", "note": "The run did not finish."},
        )
        assert declined.status_code == 200, declined.text
        assert declined.json()["status"] == "declined"
    get_settings.cache_clear()


def test_reviewer_can_read_an_image_and_delete_the_case(database_url, tmp_path, monkeypatch) -> None:
    with _app(
        database_url,
        tmp_path,
        monkeypatch,
        extractor=_extractor("ABCDE1234F"),
        face_matcher=FakeFaceMatcher(0.90),
        liveness=FakeLiveness("pass"),
    ) as client:
        created, headers = _queue(client)
        document_id = client.get(f"/api/applications/{created['id']}", headers=headers).json()["current_documents"][0][
            "document_id"
        ]
        denied = client.get(
            f"/api/review/applications/{created['id']}/documents/{document_id}/content",
            headers=_auth(created["access_token"]),
        )
        assert denied.status_code == 403
        content = client.get(
            f"/api/review/applications/{created['id']}/documents/{document_id}/content",
            headers=_reviewer(),
        )
        assert content.status_code == 200
        assert content.content.startswith(b"\x89PNG")
        removed = client.delete(f"/api/applications/{created['id']}", headers=_reviewer())
        assert removed.status_code == 204
        missing = client.get(f"/api/review/applications/{created['id']}", headers=_reviewer())
        assert missing.status_code == 404
    get_settings.cache_clear()
