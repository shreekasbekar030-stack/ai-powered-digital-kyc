"""Find policy chunks for a question. No embeddings key means a local word overlap index."""

import json
import logging
import math
import re
from pathlib import Path

import httpx

from app.copilot.chunks import Chunk, load_chunks
from app.settings import Settings

logger = logging.getLogger("kyc")
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "is",
        "are",
        "was",
        "when",
        "what",
        "of",
        "to",
        "for",
        "and",
        "or",
        "in",
        "on",
        "with",
        "this",
        "that",
        "does",
        "do",
        "how",
        "why",
        "can",
        "it",
        "be",
        "by",
        "from",
        "at",
    }
)
_TOKEN = re.compile(r"[a-z0-9]+")


def retrieve(question: str, settings: Settings, connection: object | None = None) -> list[Chunk]:
    """Return the best matching notes. An embeddings failure falls back to word overlap."""
    chunks = load_chunks()
    if (settings.embeddings_api_key or "").strip():
        vectors = _vectors(chunks, settings, connection)
        if vectors is not None:
            return _by_cosine(question, chunks, vectors, settings)
    return _by_overlap(question, chunks)


def index_backend(connection: object) -> str:
    """Use pgvector when the extension is installed. Otherwise the JSON index."""
    try:
        row = connection.execute(  # type: ignore[attr-defined]
            "SELECT 1 FROM pg_available_extensions WHERE name = 'vector'"
        ).fetchone()
    except Exception:
        return "json"
    return "pgvector" if row else "json"


def _by_overlap(question: str, chunks: list[Chunk]) -> list[Chunk]:
    wanted = _content_tokens(question)
    if not wanted:
        return []
    scored = [(score, chunk) for chunk in chunks if (score := _overlap(wanted, chunk)) > 0]
    scored.sort(key=lambda item: (-item[0], item[1].file, item[1].heading))
    return [chunk for _score, chunk in scored[:3]]


def _overlap(wanted: set[str], chunk: Chunk) -> int:
    heading = _content_tokens(chunk.heading)
    body = _content_tokens(chunk.body)
    return 2 * len(wanted & heading) + len(wanted & body)


def _content_tokens(text: str) -> set[str]:
    return {token for token in _TOKEN.findall(text.lower()) if token not in _STOPWORDS}


def _vectors(
    chunks: list[Chunk],
    settings: Settings,
    connection: object | None,
) -> list[list[float]] | None:
    cached = _read_cache(settings, chunks)
    if cached is not None:
        return cached
    vectors = []
    for chunk in chunks:
        vector = _embed(f"{chunk.heading}\n{chunk.body}", settings)
        if vector is None:
            return None
        vectors.append(vector)
    _write_cache(settings, chunks, vectors, connection)
    return vectors


def _by_cosine(
    question: str,
    chunks: list[Chunk],
    vectors: list[list[float]],
    settings: Settings,
) -> list[Chunk]:
    query = _embed(question, settings)
    if query is None:
        return _by_overlap(question, chunks)
    scored = [(_cosine(query, vector), chunk) for chunk, vector in zip(chunks, vectors, strict=True)]
    scored = [item for item in scored if item[0] >= 0.25]
    scored.sort(key=lambda item: (-item[0], item[1].file, item[1].heading))
    if not scored:
        return []
    return [chunk for _score, chunk in scored[:3]]


def _embed(text: str, settings: Settings) -> list[float] | None:
    key = (settings.embeddings_api_key or "").strip()
    if not key:
        return None
    base = (settings.embeddings_api_base or settings.vision_api_base or "").rstrip("/")
    if not base:
        return None
    try:
        response = httpx.post(
            f"{base}/embeddings",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": settings.embeddings_model or "text-embedding-3-small", "input": text},
            timeout=httpx.Timeout(settings.vision_timeout_seconds),
            follow_redirects=False,
        )
        response.raise_for_status()
        vector = response.json()["data"][0]["embedding"]
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        logger.warning("policy embeddings were not available; using word overlap")
        return None
    if not isinstance(vector, list) or not vector:
        return None
    return [float(item) for item in vector]


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        return 0.0
    numerator = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return numerator / (left_norm * right_norm)


def _cache_path(settings: Settings) -> Path:
    root = Path(settings.local_store_dir or "./.local-data")
    return root / "policy-index" / "chunks.json"


def _fingerprint(chunks: list[Chunk]) -> str:
    return "\n".join(f"{chunk.file}|{chunk.heading}|{chunk.body}" for chunk in chunks)


def _read_cache(settings: Settings, chunks: list[Chunk]) -> list[list[float]] | None:
    path = _cache_path(settings)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if payload.get("fingerprint") != _fingerprint(chunks):
        return None
    vectors = payload.get("vectors")
    if not isinstance(vectors, list) or len(vectors) != len(chunks):
        return None
    return vectors


def _write_cache(
    settings: Settings,
    chunks: list[Chunk],
    vectors: list[list[float]],
    connection: object | None,
) -> None:
    path = _cache_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"fingerprint": _fingerprint(chunks), "vectors": vectors}),
        encoding="utf-8",
    )
    if connection is not None and index_backend(connection) == "pgvector":
        _store_pgvector(connection, chunks, vectors)


def _store_pgvector(connection: object, chunks: list[Chunk], vectors: list[list[float]]) -> None:
    """Best-effort vector table. A missing extension leaves the JSON index in place."""
    try:
        connection.execute("CREATE EXTENSION IF NOT EXISTS vector")  # type: ignore[attr-defined]
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS policy_chunks (
                chunk_key text PRIMARY KEY,
                filename text NOT NULL,
                heading text NOT NULL,
                body text NOT NULL,
                embedding vector
            )
            """
        )
        for chunk, vector in zip(chunks, vectors, strict=True):
            literal = "[" + ",".join(str(item) for item in vector) + "]"
            connection.execute(
                """
                INSERT INTO policy_chunks (chunk_key, filename, heading, body, embedding)
                VALUES (%s, %s, %s, %s, %s::vector)
                ON CONFLICT (chunk_key) DO UPDATE
                SET body = EXCLUDED.body, embedding = EXCLUDED.embedding
                """,
                (f"{chunk.file}::{chunk.heading}", chunk.file, chunk.heading, chunk.body, literal),
            )
    except Exception:
        logger.warning("pgvector was not available; the policy index stays in JSON")
