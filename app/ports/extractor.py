"""Document reader. Production uses Groq. Tests pass a fake."""

from dataclasses import dataclass
from typing import Any, Protocol


class ExtractionTimeout(Exception):
    """The vision provider did not answer before the deadline."""


@dataclass(frozen=True)
class ExtractionResult:
    valid: bool
    parsed: dict[str, Any]
    raw_response: dict[str, Any]
    model_name: str
    prompt_version: str


class DocumentExtractor(Protocol):
    def extract(self, image: bytes, declared_type: str, mime: str) -> ExtractionResult:
        """Read one image. Do not invent fields that are not visible."""
