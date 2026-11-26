"""Object storage for document bytes."""

from typing import Protocol


class ObjectStore(Protocol):
    def put(self, key: str, data: bytes, mime: str) -> None:
        """Store bytes at key. Raise OSError when the write does not finish."""

    def get(self, key: str) -> bytes:
        """Return bytes. Raise FileNotFoundError when the key is absent."""

    def delete(self, key: str) -> None:
        """Remove the key when it exists."""
