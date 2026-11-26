"""The policy copilot cites notes and cannot decide a case."""

from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.copilot.graph import messages, run_graph
from app.copilot.service import Copilot
from app.db.apply import apply_schema
from app.main import create_app
from app.settings import Settings, get_settings

ADMIN_URL = "postgresql://kyc:kyc@localhost:5432/kyc"
TEST_URL = "postgresql://kyc:kyc@localhost:5432/kyc_test"
REVIEWER_KEY = "local-demo-reviewer"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def database_url() -> str:
    try:
        with psycopg.connect(ADMIN_URL, autocommit=True) as connection:
            exists = connection.execute("SELECT 1 FROM pg_database WHERE datname = 'kyc_test'").fetchone()
            if exists is None:
                connection.execute("CREATE DATABASE kyc_test")
    except psycopg.OperationalError as exc:
        pytest.fail(f"Postgres is not available for the copilot tests: {exc}")
    apply_schema(TEST_URL)
    return TEST_URL


def _client(database_url: str, tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("LOCAL_STORE_DIR", str(tmp_path))
    monkeypatch.setenv("REVIEWER_API_KEY", REVIEWER_KEY)
    monkeypatch.setenv("VISION_API_KEY", "")
    monkeypatch.setenv("EMBEDDINGS_API_KEY", "")
    get_settings.cache_clear()
    with psycopg.connect(database_url) as connection:
        connection.execute("TRUNCATE applications CASCADE")
        connection.commit()
    return TestClient(create_app())


def _application(client: TestClient) -> tuple[str, str]:
    created = client.post("/api/applications", json={"product": "savings"})
    assert created.status_code == 201, created.text
    body = created.json()
    return body["id"], body["access_token"]


def test_override_question_cites_only_that_note(database_url, tmp_path, monkeypatch) -> None:
    with _client(database_url, tmp_path, monkeypatch) as client:
        application_id, _token = _application(client)
        before = client.get(
            f"/api/review/applications/{application_id}",
            headers={"X-Reviewer-Key": REVIEWER_KEY},
        )
        response = client.post(
            "/api/review/copilot",
            headers={"X-Reviewer-Key": REVIEWER_KEY},
            json={"application_id": application_id, "question": "When is a reviewer note required?"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["citations"] == [
            {"file": "policy/override.md", "heading": "When a reviewer note is required"}
        ]
        assert "reviewer note is required" in body["answer"].lower()
        after = client.get(
            f"/api/review/applications/{application_id}",
            headers={"X-Reviewer-Key": REVIEWER_KEY},
        )
        assert after.json()["status"] == before.json()["status"] == "draft"
    get_settings.cache_clear()


def test_unrelated_question_is_empty_and_audited(database_url, tmp_path, monkeypatch) -> None:
    with _client(database_url, tmp_path, monkeypatch) as client:
        application_id, _token = _application(client)
        response = client.post(
            "/api/review/copilot",
            headers={"X-Reviewer-Key": REVIEWER_KEY},
            json={"application_id": application_id, "question": "What is the current USD rate?"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["answer"] == "The notes do not cover the question."
        assert response.json()["citations"] == []
    get_settings.cache_clear()
    with psycopg.connect(database_url) as connection:
        row = connection.execute(
            """
            SELECT payload FROM audit_events
            WHERE application_id = %s AND event_type = 'copilot_asked'
            """,
            (application_id,),
        ).fetchone()
    assert row is not None
    assert row[0]["covered"] is False


def test_applicant_token_cannot_ask(database_url, tmp_path, monkeypatch) -> None:
    with _client(database_url, tmp_path, monkeypatch) as client:
        application_id, token = _application(client)
        response = client.post(
            "/api/review/copilot",
            headers={"Authorization": f"Bearer {token}"},
            json={"application_id": application_id, "question": "When is a reviewer note required?"},
        )
        assert response.status_code == 403
    get_settings.cache_clear()


def test_copilot_exposes_no_decision_method_and_skips_actions() -> None:
    copilot = Copilot(Settings())
    assert not hasattr(copilot, "approve")
    assert not hasattr(copilot, "decline")
    assert not hasattr(copilot, "recapture")
    source = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "app" / "copilot").glob("*.py"))
    assert "app.api.review" not in source
    assert "apply_action" not in source
    assert "image_url" not in source


def test_a_draft_that_names_a_missing_note_is_answered_again() -> None:
    calls: list[int] = []

    def complete(_question: str, chunks: list, attempt: int) -> str:
        calls.append(attempt)
        if attempt == 0:
            return "See policy/kyc-checklist.md."
        return chunks[0].body

    result = run_graph(
        "When is a reviewer note required?",
        Settings(vision_api_key="", embeddings_api_key=""),
        complete=complete,
    )
    assert calls == [0, 1]
    assert result.citations[0]["file"] == "policy/override.md"
    assert "policy/kyc-checklist.md" not in result.answer
    prompt = messages("When is a reviewer note required?", [], 0)
    assert prompt[0]["content"].__class__ is str
    assert "image_url" not in prompt[0]["content"]
