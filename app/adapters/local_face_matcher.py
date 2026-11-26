"""Local face score from cosine similarity of two grayscale crops."""

import io

from app.pipeline.biometrics import band_for_score
from app.ports.biometrics import FaceMatch


class LocalFaceMatcher:
    def __init__(self, strong: float = 0.85, weak: float = 0.60) -> None:
        self.strong = strong
        self.weak = weak

    def match(self, selfie: bytes, portrait: bytes) -> FaceMatch:
        try:
            left = _vector(selfie)
            right = _vector(portrait)
        except Exception:
            return FaceMatch(None, "inconclusive", "local", "cosine.v1")
        if left is None or right is None:
            return FaceMatch(None, "inconclusive", "local", "cosine.v1")
        score = float(left @ right)
        return FaceMatch(round(score, 4), band_for_score(score, self.strong, self.weak), "local", "cosine.v1")


def _vector(image: bytes):
    import numpy as np
    from PIL import Image

    with Image.open(io.BytesIO(image)) as opened:
        gray = opened.convert("L").resize((32, 32))
    values = np.asarray(gray, dtype="float64").reshape(-1)
    norm = float(np.linalg.norm(values))
    if norm == 0:
        return None
    return values / norm
