"""Local disk object store. Keys stay under the configured root."""

from pathlib import Path

from app.domain.errors import BadRequest


class LocalObjectStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def put(self, key: str, data: bytes, mime: str) -> None:
        del mime
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def get(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise FileNotFoundError(key)
        return path.read_bytes()

    def delete(self, key: str) -> None:
        path = self._path(key)
        if path.is_file():
            path.unlink()

    def _path(self, key: str) -> Path:
        parts = Path(key).parts
        if not key or ".." in parts or Path(key).is_absolute():
            raise BadRequest("The document key is not valid.")
        root = self.root.resolve()
        path = (root / key).resolve()
        if path != root and root not in path.parents:
            raise BadRequest("The document key is not valid.")
        return path
