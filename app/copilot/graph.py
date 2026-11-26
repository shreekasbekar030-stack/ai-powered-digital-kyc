"""Retrieve, then answer. A draft that names a missing note is answered once more.

The verification pipeline does not use this graph. Document images are never
included in the prompt.
"""

from collections.abc import Callable
from dataclasses import dataclass

import httpx

from app.copilot.chunks import Chunk
from app.copilot.retrieve import retrieve
from app.settings import Settings

EMPTY_ANSWER = "The notes do not cover the question."
Completer = Callable[[str, list[Chunk], int], str]


@dataclass(frozen=True)
class CopilotResult:
    answer: str
    citations: tuple[dict[str, str], ...]


def run_graph(
    question: str,
    settings: Settings,
    connection: object | None = None,
    complete: Completer | None = None,
) -> CopilotResult:
    """One retrieval, then at most two answers from those chunks."""
    chunks = retrieve(question, settings, connection)
    if not chunks:
        return CopilotResult(EMPTY_ANSWER, ())
    answerer = complete or _complete
    draft = answerer(question, chunks, 0)
    if _names_missing_file(draft, chunks):
        draft = answerer(question, chunks, 1)
    if _names_missing_file(draft, chunks):
        draft = _extractive(chunks)
    return CopilotResult(draft, tuple(_citation(chunk) for chunk in chunks))


def messages(question: str, chunks: list[Chunk], attempt: int) -> list[dict[str, str]]:
    """Text prompt only. There is no image part and no case file."""
    supplied = "\n\n".join(f"[{chunk.file} :: {chunk.heading}]\n{chunk.body}" for chunk in chunks)
    rule = (
        "Answer only from the notes below. "
        "Cite the filename and heading you used. "
        "Do not approve, decline, or recapture a case."
    )
    if attempt:
        names = ", ".join(sorted({chunk.file for chunk in chunks}))
        rule += f" Use only these files: {names}."
    return [
        {
            "role": "user",
            "content": f"{rule}\n\n{supplied}\n\nQuestion: {question}",
        }
    ]


def _complete(question: str, chunks: list[Chunk], attempt: int) -> str:
    return _extractive(chunks)


def _extractive(chunks: list[Chunk]) -> str:
    return "\n\n".join(chunk.body for chunk in chunks)


def _names_missing_file(draft: str, chunks: list[Chunk]) -> bool:
    allowed = {chunk.file for chunk in chunks}
    for name in ("policy/kyc-checklist.md", "policy/recapture.md", "policy/override.md"):
        if name in draft and name not in allowed:
            return True
    return False


def _citation(chunk: Chunk) -> dict[str, str]:
    return {"file": chunk.file, "heading": chunk.heading}


def live_complete(question: str, chunks: list[Chunk], attempt: int, settings: Settings) -> str:
    """Ask the configured chat model. Images are not attached. Failure uses the note text."""
    key = (settings.vision_api_key or "").strip()
    if not key:
        return _extractive(chunks)
    base = (settings.vision_api_base or "https://api.groq.com/openai/v1").rstrip("/")
    try:
        response = httpx.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": settings.vision_model or "qwen/qwen3.8-27b",
                "temperature": 0,
                "max_completion_tokens": 400,
                "messages": messages(question, chunks, attempt),
            },
            timeout=httpx.Timeout(settings.vision_timeout_seconds),
            follow_redirects=False,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"].get("content") or ""
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        return _extractive(chunks)
    text = content.strip()
    return text or _extractive(chunks)
