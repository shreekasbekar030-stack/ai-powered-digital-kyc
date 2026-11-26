"""Submit routes a document bundle to review or recapture. Groq is not called."""

import io
from collections.abc import Iterator
from datetime import datetime, timezone

import numpy as np
import psycopg
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.adapters.fake_biometrics import FakeExtractor, FakeFaceMatcher, FakeLiveness
from app.adapters.stubs import AccountOpeningStub
from app.db.apply import apply_schema
from app.domain.extraction import extraction_document
from app.main import create_app
from app.settings import get_settings

ADMIN_URL = "postgresql://kyc:kyc@localhost:5432/kyc"
TEST_URL = "postgresql://kyc:kyc@localhost:5432/kyc_test"
ADDRESS = "12 Sample Street, Pune, Maharashtra 411001"


class FixedClock:
    def now(self) -> datetime:
        return datetime(2026, 11, 25, tzinfo=timezone.utc)


def _png(size: int, seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    pixels = rng.integers(0, 256, (size, size, 3), dtype=np.uint8)
    buffer = io.BytesIO()
    Image.fromarray(pixels, "RGB").save(buffer, format="PNG")
    return buffer.getvalue()


SHARP = _png(900, 1)
TINY = _png(40, 2)


def _passing_extractor() -> FakeExtractor:
    pan = extraction_document(
        "pan",
        full_name="Asha R Iyer",
        date_of_birth="1994-03-02",
        document_number="AAAAA9999A",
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


def _profile(pan: str = "AAAAA9999A") -> dict[str, str]:
    return {
        "full_name": "Asha R Iyer",
        "date_of_birth": "1994-03-02",
        "gender": "female",
        "pan": pan,
        "ovd_type": "driving_licence",
        "ovd_number": "MH0120190012345",
        "address": ADDRESS,
    }


@pytest.fixture(scope="module")
def database_url() -> str:
    try:
        with psycopg.connect(ADMIN_URL, autocommit=True) as connection:
            exists = connection.execute("SELECT 1 FROM pg_database WHERE datname = 'kyc_test'").fetchone()
            if exists is None:
                connection.execute("CREATE DATABASE kyc_test")
    except psycopg.OperationalError as exc:
        pytest.fail(f"Postgres is not available for phase 3 tests: {exc}")
    apply_schema(TEST_URL)
    return TEST_URL


@pytest.fixture
def opened(database_url: str, tmp_path, monkeypatch) -> Iterator[tuple[TestClient, FakeExtractor, AccountOpeningStub]]:
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("LOCAL_STORE_DIR", str(tmp_path))
    monkeypatch.setenv("VISION_API_KEY", "not-used")
    get_settings.cache_clear()
    with psycopg.connect(database_url) as connection:
        connection.execute("TRUNCATE applications CASCADE")
        connection.commit()
    extractor = _passing_extractor()
    accounts = AccountOpeningStub()
    with TestClient(
        create_app(
            extractor=extractor,
            clock=FixedClock(),
            accounts=accounts,
            face_matcher=FakeFaceMatcher(0.90),
            liveness=FakeLiveness("pass"),
        )
    ) as client:
        yield client, extractor, accounts
    get_settings.cache_clear()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _ready(client: TestClient, pan_bytes: bytes = SHARP, ovd_bytes: bytes = SHARP) -> dict:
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
    pan = client.post(
        f"/api/applications/{body['id']}/documents",
        headers=headers,
        data={"slot": "pan", "declared_type": "pan"},
        files={"file": ("pan.png", pan_bytes, "image/png")},
    )
    assert pan.status_code == 201, pan.text
    ovd = client.post(
        f"/api/applications/{body['id']}/documents",
        headers=headers,
        data={"slot": "ovd", "declared_type": "driving_licence"},
        files={"file": ("ovd.png", ovd_bytes, "image/png")},
    )
    assert ovd.status_code == 201, ovd.text
    return body


def _frames(client: TestClient, created: dict, turned: bytes | None = None) -> None:
    headers = _auth(created["access_token"])
    selfie = client.post(
        f"/api/applications/{created['id']}/documents",
        headers=headers,
        data={"slot": "selfie", "declared_type": "selfie"},
        files={"file": ("selfie.png", SHARP, "image/png")},
    )
    assert selfie.status_code == 201, selfie.text
    secondary = client.post(
        f"/api/applications/{created['id']}/documents",
        headers=headers,
        data={"slot": "liveness_secondary", "declared_type": "liveness_secondary"},
        files={"file": ("turn.png", SHARP if turned is None else turned, "image/png")},
    )
    assert secondary.status_code == 201, secondary.text


def test_submit_without_biometrics_does_not_open_a_run(opened) -> None:
    client, extractor, accounts = opened
    created = _ready(client)
    headers = _auth(created["access_token"])
    confirmed = client.put(
        f"/api/applications/{created['id']}/confirmation",
        headers=headers,
        json=_profile(),
    )
    assert confirmed.status_code == 200, confirmed.text
    assert any(item["change"] == "unchanged" for item in confirmed.json()["diff"])

    first = client.post(f"/api/applications/{created['id']}/submit", headers=headers)
    assert first.status_code == 422, first.text
    missing = set(first.json()["error"]["details"]["missing"])
    assert missing == {"selfie", "liveness_secondary"}
    assert accounts.calls == 0
    assert extractor.calls == 2
    fetched = client.get(f"/api/applications/{created['id']}", headers=headers)
    assert fetched.json()["latest_run_id"] is None
    assert fetched.json()["status"] == "collecting"
    assert fetched.json()["ready_for_account_opening"] is False


def test_unknown_pan_is_skipped_and_a_mismatch_is_high_severity(opened) -> None:
    client, _extractor, _accounts = opened
    created = _ready(client)
    headers = _auth(created["access_token"])
    unknown = client.put(
        f"/api/applications/{created['id']}/confirmation",
        headers=headers,
        json=_profile(pan="BBBBB1111B"),
    )
    assert unknown.status_code == 200, unknown.text
    _frames(client, created, turned=_png(900, 3))
    submitted = client.post(f"/api/applications/{created['id']}/submit", headers=headers)
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    bureau = next(item for item in body["checks"] if item["check"] == "pan_bureau")
    assert bureau["outcome"] == "skipped"
    assert bureau["code"] == "pan_not_checked"
    assert all(item["code"] != "pan_not_checked" for item in body["reasons"])
    assert body["status"] == "approved"
    assert body["reasons"] == []


def test_pan_mismatch_is_high_severity(database_url: str, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("LOCAL_STORE_DIR", str(tmp_path))
    get_settings.cache_clear()
    with psycopg.connect(database_url) as connection:
        connection.execute("TRUNCATE applications CASCADE")
        connection.commit()
    pan = extraction_document(
        "pan",
        full_name="Asha R Iyer",
        date_of_birth="1994-03-02",
        document_number="ABCDE1234F",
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
    with TestClient(
        create_app(
            extractor=FakeExtractor({"pan": pan, "driving_licence": ovd}),
            clock=FixedClock(),
            face_matcher=FakeFaceMatcher(0.90),
            liveness=FakeLiveness("pass"),
        )
    ) as client:
        created = _ready(client)
        _frames(client, created, turned=_png(900, 4))
        headers = _auth(created["access_token"])
        confirmed = client.put(
            f"/api/applications/{created['id']}/confirmation",
            headers=headers,
            json=_profile(pan="ABCDE1234F"),
        )
        assert confirmed.status_code == 200, confirmed.text
        submitted = client.post(f"/api/applications/{created['id']}/submit", headers=headers)
    get_settings.cache_clear()
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    assert body["status"] == "in_review"
    mismatch = next(item for item in body["checks"] if item["code"] == "pan_mismatch")
    assert mismatch["severity"] == "high"
    assert mismatch["check"] == "pan_bureau"


def test_tiny_image_recaptures_and_skips_the_model(database_url: str, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("LOCAL_STORE_DIR", str(tmp_path))
    get_settings.cache_clear()
    with psycopg.connect(database_url) as connection:
        connection.execute("TRUNCATE applications CASCADE")
        connection.commit()
    extractor = FakeExtractor()
    with TestClient(create_app(extractor=extractor, clock=FixedClock())) as client:
        created = client.post("/api/applications", json={"product": "savings"}).json()
        headers = _auth(created["access_token"])
        client.post(
            f"/api/applications/{created['id']}/consent",
            headers=headers,
            json={"consent_version": "consent.v1", "accepted": True},
        )
        uploaded = client.post(
            f"/api/applications/{created['id']}/documents",
            headers=headers,
            data={"slot": "pan", "declared_type": "pan"},
            files={"file": ("tiny.png", TINY, "image/png")},
        )
        assert uploaded.status_code == 201, uploaded.text
        assert uploaded.json()["quality"]["outcome"] == "recapture"
        assert uploaded.json()["quality"]["reason"] == "too_small"
        assert extractor.calls == 0
        application = client.get(f"/api/applications/{created['id']}", headers=headers)
        assert application.json()["status"] == "recapture_required"
        submit = client.post(f"/api/applications/{created['id']}/submit", headers=headers)
        assert submit.status_code == 409
        assert application.json()["latest_run_id"] is None
        again = client.get(f"/api/applications/{created['id']}", headers=headers)
    get_settings.cache_clear()
    assert again.json()["status"] == "recapture_required"
    assert again.json()["status"] != "approved"
    assert again.json()["latest_run_id"] is None


def test_submit_without_confirmation_or_ovd_does_not_open_a_run(opened) -> None:
    client, _extractor, _accounts = opened
    created = client.post("/api/applications", json={"product": "savings"})
    body = created.json()
    headers = _auth(body["access_token"])
    client.post(
        f"/api/applications/{body['id']}/consent",
        headers=headers,
        json={"consent_version": "consent.v1", "accepted": True},
    )
    uploaded = client.post(
        f"/api/applications/{body['id']}/documents",
        headers=headers,
        data={"slot": "pan", "declared_type": "pan"},
        files={"file": ("pan.png", SHARP, "image/png")},
    )
    assert uploaded.status_code == 201, uploaded.text
    missing = client.post(f"/api/applications/{body['id']}/submit", headers=headers)
    assert missing.status_code == 422
    assert "ovd" in missing.json()["error"]["details"]["missing"]
    assert "confirmed_profile" in missing.json()["error"]["details"]["missing"]
    fetched = client.get(f"/api/applications/{body['id']}", headers=headers)
    assert fetched.json()["latest_run_id"] is None
    assert fetched.json()["status"] == "collecting"
