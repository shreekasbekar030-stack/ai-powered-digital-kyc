"""Sample registries. They are not UIDAI, NSDL, CKYC, or a core banking system."""

from pathlib import Path

from app.domain.pan import normalize_pan


class FixturePanVerifier:
    """Verified and mismatch PANs come from local fixture files. Anything else is skipped."""

    def __init__(self, root: Path | None = None) -> None:
        base = root or Path(__file__).resolve().parents[2] / "fixtures"
        self.verified = _read(base / "pan_verified.txt")
        self.mismatch = _read(base / "pan_mismatch.txt")

    def verify(self, pan: str) -> str:
        normalized = normalize_pan(pan)
        if normalized in self.mismatch:
            return "mismatch"
        if normalized in self.verified:
            return "verified"
        return "skipped"


class CkycStub:
    def lookup(self, pan: str) -> str:
        del pan
        return "not_checked"


class AccountOpeningStub:
    """Idle until a later phase approves a case. This phase never calls it."""

    def __init__(self) -> None:
        self.calls = 0

    def mark_ready(self, application_id: object) -> None:
        self.calls += 1
        del application_id


def _read(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    values = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.split("#", 1)[0].strip()
        if text:
            values.add(normalize_pan(text))
    return values
