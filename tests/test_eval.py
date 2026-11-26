"""The default test run calls the fake fixture eval and never the live model."""

import psycopg
import pytest

from app.db.apply import apply_schema
from app.settings import get_settings
from eval.run import main

ADMIN_URL = "postgresql://kyc:kyc@localhost:5432/kyc"
TEST_URL = "postgresql://kyc:kyc@localhost:5432/kyc_test"


@pytest.fixture(scope="module")
def database_url() -> str:
    try:
        with psycopg.connect(ADMIN_URL, autocommit=True) as connection:
            exists = connection.execute("SELECT 1 FROM pg_database WHERE datname = 'kyc_test'").fetchone()
            if exists is None:
                connection.execute("CREATE DATABASE kyc_test")
    except psycopg.OperationalError as exc:
        pytest.fail(f"Postgres is not available for the fixture eval: {exc}")
    apply_schema(TEST_URL)
    return TEST_URL


def test_fake_eval_matches_every_case(database_url: str, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("LOCAL_STORE_DIR", str(tmp_path))
    monkeypatch.setenv("VISION_API_KEY", "")
    get_settings.cache_clear()
    assert main(["--fake"]) == 0
    get_settings.cache_clear()


def test_live_eval_is_opt_in() -> None:
    assert main(["--live", "--fake"]) == 2
