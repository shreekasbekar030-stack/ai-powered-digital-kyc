"""Split the project policy notes into heading-sized chunks."""

from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
POLICY_DIR = ROOT / "policy"


@dataclass(frozen=True)
class Chunk:
    file: str
    heading: str
    body: str


def load_chunks() -> list[Chunk]:
    """Read every markdown note under policy/."""
    found: list[Chunk] = []
    for path in sorted(POLICY_DIR.glob("*.md")):
        relative = path.relative_to(ROOT).as_posix()
        found.extend(_chunks(relative, path.read_text(encoding="utf-8")))
    return found


def _chunks(filename: str, text: str) -> list[Chunk]:
    heading = ""
    lines: list[str] = []
    chunks: list[Chunk] = []

    def flush() -> None:
        body = "\n".join(lines).strip()
        if heading and body:
            chunks.append(Chunk(filename, heading, body))

    for line in text.splitlines():
        if line.startswith("#"):
            flush()
            heading = line.lstrip("#").strip()
            lines = []
            continue
        lines.append(line)
    flush()
    return chunks
