"""Phase 0: health stays up with no database, and errors use the JSON envelope."""

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import get_settings


def _client() -> TestClient:
    return TestClient(create_app())


def test_browser_pages_are_served_without_a_database() -> None:
    client = _client()
    applicant = client.get("/app/")
    reviewer = client.get("/app/reviewer.html")
    assert applicant.status_code == 200
    assert "This is sample KYC. It does not open a bank account." in applicant.text
    assert "Turn slightly to your left." in applicant.text
    assert reviewer.status_code == 200
    assert "This box cannot approve, decline, or recapture." in reviewer.text


def test_health_is_ok_without_a_database() -> None:
    response = _client().get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["request_id"]


def test_each_response_has_its_own_request_id() -> None:
    client = _client()
    first = client.get("/health").headers["request_id"]
    second = client.get("/health").headers["request_id"]

    assert first != second


def test_unknown_path_uses_the_error_envelope() -> None:
    response = _client().get("/missing")

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "not_found",
            "message": "Not Found",
            "details": {},
        }
    }
    assert response.headers["request_id"]


def test_unhandled_error_hides_the_exception_text() -> None:
    app = create_app()

    @app.get("/_boom")
    def boom() -> None:
        raise RuntimeError("VISION_API_KEY=super-secret")

    response = TestClient(app, raise_server_exceptions=False).get("/_boom")

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "internal_error"
    assert body["error"]["details"] == {}
    assert "super-secret" not in response.text
    assert response.headers["request_id"]


def test_http_exception_uses_the_error_envelope() -> None:
    app = create_app()

    @app.get("/_blocked")
    def blocked() -> None:
        raise HTTPException(status_code=409, detail="Consent is required before upload.")

    response = TestClient(app).get("/_blocked")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "invalid_state"
    assert response.json()["error"]["message"] == "Consent is required before upload."


def test_settings_boot_when_the_vision_key_is_empty(monkeypatch) -> None:
    monkeypatch.setenv("VISION_API_KEY", "")
    monkeypatch.setenv("DATABASE_URL", "postgresql://kyc:kyc@127.0.0.1:1/kyc")
    get_settings.cache_clear()

    settings = get_settings()
    response = TestClient(create_app()).get("/health")

    assert settings.vision_api_key == ""
    assert settings.object_store == "local"
    assert settings.name_agree == 0.92
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
