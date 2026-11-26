"""Auto-approve only when liveness passes and the face band is strong."""

import psycopg
from fastapi.testclient import TestClient

from app.adapters.fake_biometrics import FakeFaceMatcher, FakeLiveness
from app.adapters.stubs import AccountOpeningStub
from app.adapters.vision_face_fallback import VisionFaceFallback
from app.domain.extraction import extraction_document
from app.main import create_app
from app.ports.biometrics import FaceMatch
from app.settings import get_settings
from tests.test_submit import ADDRESS, SHARP, FakeExtractor, FixedClock, _auth, _frames, _png, _profile, _ready

TEST_URL = "postgresql://kyc:kyc@localhost:5432/kyc_test"


def _ovd() -> dict:
    return extraction_document(
        "driving_licence",
        full_name="Asha R Iyer",
        date_of_birth="1994-03-02",
        document_number="MH0120190012345",
        address=ADDRESS,
        expiry_date="2099-01-01",
    )


def _pan(number: str = "AAAAA9999A") -> dict:
    return extraction_document(
        "pan",
        full_name="Asha R Iyer",
        date_of_birth="1994-03-02",
        document_number=number,
    )


def _client(database_url: str, tmp_path, monkeypatch, **kwargs) -> TestClient:
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("LOCAL_STORE_DIR", str(tmp_path))
    get_settings.cache_clear()
    with psycopg.connect(database_url) as connection:
        connection.execute("TRUNCATE applications CASCADE")
        connection.commit()
    return TestClient(create_app(clock=FixedClock(), **kwargs))


def _bundle(client: TestClient, turned: bytes) -> tuple[dict, dict]:
    created = _ready(client)
    _frames(client, created, turned=turned)
    headers = _auth(created["access_token"])
    confirmed = client.put(
        f"/api/applications/{created['id']}/confirmation",
        headers=headers,
        json=_profile(),
    )
    assert confirmed.status_code == 200, confirmed.text
    return created, headers


def test_strong_face_and_passing_liveness_approves(tmp_path, monkeypatch) -> None:
    accounts = AccountOpeningStub()
    ovd = _ovd()
    ovd["portrait_bbox"] = {"x": 0.1, "y": 0.1, "w": 0.4, "h": 0.5}
    with _client(
        TEST_URL,
        tmp_path,
        monkeypatch,
        extractor=FakeExtractor({"pan": _pan(), "driving_licence": ovd}),
        accounts=accounts,
        face_matcher=FakeFaceMatcher(0.90),
        liveness=FakeLiveness("pass"),
    ) as client:
        created, headers = _bundle(client, _png(900, 7))
        first = client.post(f"/api/applications/{created['id']}/submit", headers=headers)
        assert first.status_code == 200, first.text
        body = first.json()
        assert body["status"] == "approved"
        assert body["latest_route"] == "route_approve"
        face = next(item for item in body["checks"] if item["check"] == "face_match")
        live = next(item for item in body["checks"] if item["check"] == "liveness")
        assert face["code"] == "face_strong"
        assert live["outcome"] == "pass"
        assert accounts.calls == 1
        fetched = client.get(f"/api/applications/{created['id']}", headers=headers)
        assert fetched.json()["ready_for_account_opening"] is True
        second = client.post(f"/api/applications/{created['id']}/submit", headers=headers)
        assert second.status_code == 409
        assert second.json()["error"]["details"]["status"] == "approved"
    with psycopg.connect(TEST_URL) as connection:
        runs = connection.execute("SELECT count(*) FROM verification_runs").fetchone()[0]
    assert runs == 1
    get_settings.cache_clear()


def test_liveness_fail_reviews_even_when_the_face_score_is_strong(tmp_path, monkeypatch) -> None:
    accounts = AccountOpeningStub()
    ovd = _ovd()
    ovd["portrait_bbox"] = {"x": 0.1, "y": 0.1, "w": 0.4, "h": 0.5}
    with _client(
        TEST_URL,
        tmp_path,
        monkeypatch,
        extractor=FakeExtractor({"pan": _pan(), "driving_licence": ovd}),
        accounts=accounts,
        face_matcher=FakeFaceMatcher(0.90),
        liveness=FakeLiveness("fail", "pose_unchanged"),
    ) as client:
        created, headers = _bundle(client, _png(900, 8))
        submitted = client.post(f"/api/applications/{created['id']}/submit", headers=headers)
    get_settings.cache_clear()
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    assert body["status"] == "in_review"
    live = next(item for item in body["checks"] if item["check"] == "liveness")
    assert live["outcome"] == "fail"
    assert live["severity"] == "high"
    assert accounts.calls == 0


def test_vision_strong_label_is_stored_as_uncertain(tmp_path, monkeypatch) -> None:
    ovd = _ovd()
    ovd["portrait_bbox"] = {"x": 0.1, "y": 0.1, "w": 0.4, "h": 0.5}

    def faulty(_selfie: bytes, _portrait: bytes) -> FaceMatch:
        return FaceMatch(0.99, "strong", "faulty", "v1")

    with _client(
        TEST_URL,
        tmp_path,
        monkeypatch,
        extractor=FakeExtractor({"pan": _pan(), "driving_licence": ovd}),
        face_matcher=VisionFaceFallback(inner=faulty),
        liveness=FakeLiveness("pass"),
    ) as client:
        created, headers = _bundle(client, _png(900, 9))
        submitted = client.post(f"/api/applications/{created['id']}/submit", headers=headers)
    get_settings.cache_clear()
    body = submitted.json()
    assert body["status"] == "in_review"
    face = next(item for item in body["checks"] if item["check"] == "face_match")
    assert face["detail"]["band"] == "uncertain"
    assert face["code"] == "face_uncertain"


def test_missing_portrait_box_does_not_call_the_matcher(tmp_path, monkeypatch) -> None:
    matcher = FakeFaceMatcher(0.90)
    with _client(
        TEST_URL,
        tmp_path,
        monkeypatch,
        extractor=FakeExtractor({"pan": _pan(), "driving_licence": _ovd()}),
        face_matcher=matcher,
        liveness=FakeLiveness("pass"),
    ) as client:
        created, headers = _bundle(client, _png(900, 10))
        submitted = client.post(f"/api/applications/{created['id']}/submit", headers=headers)
    get_settings.cache_clear()
    body = submitted.json()
    assert matcher.calls == 0
    assert body["status"] == "in_review"
    face = next(item for item in body["checks"] if item["check"] == "face_match")
    assert face["code"] == "portrait_not_located"
    assert face["severity"] == "high"


def test_identical_frames_are_inconclusive(tmp_path, monkeypatch) -> None:
    liveness = FakeLiveness("pass")
    ovd = _ovd()
    ovd["portrait_bbox"] = {"x": 0.1, "y": 0.1, "w": 0.4, "h": 0.5}
    with _client(
        TEST_URL,
        tmp_path,
        monkeypatch,
        extractor=FakeExtractor({"pan": _pan(), "driving_licence": ovd}),
        face_matcher=FakeFaceMatcher(0.90),
        liveness=liveness,
    ) as client:
        created, headers = _bundle(client, SHARP)
        submitted = client.post(f"/api/applications/{created['id']}/submit", headers=headers)
    get_settings.cache_clear()
    body = submitted.json()
    assert liveness.calls == 0
    assert body["status"] == "in_review"
    live = next(item for item in body["checks"] if item["check"] == "liveness")
    assert live["code"] == "identical_frames"
