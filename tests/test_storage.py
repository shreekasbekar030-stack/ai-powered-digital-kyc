"""A failed database insert removes the object that was just stored."""

from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.services.cases import CaseService


class RecordingStore:
    def __init__(self) -> None:
        self.keys: list[str] = []
        self.deleted: list[str] = []

    def put(self, key: str, data: bytes, mime: str) -> None:
        del data, mime
        self.keys.append(key)

    def get(self, key: str) -> bytes:
        raise FileNotFoundError(key)

    def delete(self, key: str) -> None:
        self.deleted.append(key)


class ExplodingDatabase:
    url = "postgresql://unused"

    @contextmanager
    def transaction(self):
        raise RuntimeError("insert failed")
        yield  # pragma: no cover


class FixedClock:
    def now(self) -> datetime:
        return datetime(2026, 11, 25, tzinfo=timezone.utc)


def test_failed_insert_deletes_the_stored_object() -> None:
    store = RecordingStore()
    service = CaseService(ExplodingDatabase(), store, FixedClock())

    with pytest.raises(RuntimeError, match="insert failed"):
        service.upload(uuid4(), "pan", "pan", b"\x89PNG\r\n\x1a\nrest")

    assert store.deleted == store.keys
    assert store.keys
