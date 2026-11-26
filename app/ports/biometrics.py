"""Face match and liveness results. The two checks stay independent."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class FaceMatch:
    score: float | None
    band: str
    matcher_id: str
    matcher_version: str


@dataclass(frozen=True)
class LivenessResult:
    outcome: str
    reason: str


class FaceMatcher(Protocol):
    def match(self, selfie: bytes, portrait: bytes) -> FaceMatch:
        """Compare a straight selfie with the document portrait crop."""


class Liveness(Protocol):
    def assess(self, straight: bytes, turned: bytes) -> LivenessResult:
        """Compare the straight frame with the prompted turn."""
