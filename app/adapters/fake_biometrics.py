"""Stand-ins for tests and the fake evaluation. They do not look at the images."""

from app.domain.extraction import extraction_document
from app.pipeline.biometrics import band_for_score
from app.ports.biometrics import FaceMatch, LivenessResult
from app.ports.extractor import ExtractionResult


class FakeExtractor:
    """Return the extraction stored for a declared document type."""

    def __init__(self, documents: dict[str, dict] | None = None) -> None:
        self.documents = documents or {}
        self.calls = 0

    def extract(self, image: bytes, declared_type: str, mime: str) -> ExtractionResult:
        del image, mime
        self.calls += 1
        parsed = self.documents.get(declared_type)
        if parsed is None:
            parsed = extraction_document(declared_type)
            return ExtractionResult(False, parsed, {"text": ""}, "fake", "extraction.v1.0")
        return ExtractionResult(True, parsed, {"text": "fake"}, "fake", "extraction.v1.0")


class FakeFaceMatcher:
    def __init__(self, score: float = 0.90, band: str | None = None) -> None:
        self.score = score
        self.band = band
        self.calls = 0

    def match(self, selfie: bytes, portrait: bytes) -> FaceMatch:
        del selfie, portrait
        self.calls += 1
        band = self.band or band_for_score(self.score, 0.85, 0.60)
        return FaceMatch(self.score, band, "fake", "fake")


class FakeLiveness:
    def __init__(self, outcome: str = "pass", reason: str = "pose_moved") -> None:
        self.outcome = outcome
        self.reason = reason
        self.calls = 0

    def assess(self, straight: bytes, turned: bytes) -> LivenessResult:
        del straight, turned
        self.calls += 1
        return LivenessResult(self.outcome, self.reason)
