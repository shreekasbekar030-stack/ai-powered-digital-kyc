"""Image quality. A hard failure keeps the file and asks for a new photo."""

import io
from dataclasses import dataclass

from app.domain.files import MAX_BYTES
from app.domain.states import next_status


@dataclass(frozen=True)
class QualityAssessment:
    outcome: str
    severity: str
    reason: str
    long_edge: int | None
    blur_variance: float | None
    data: bytes
    mime: str

    def as_dict(self) -> dict:
        return {
            "outcome": self.outcome,
            "severity": self.severity,
            "reason": self.reason,
            "long_edge": self.long_edge,
            "blur_variance": self.blur_variance,
        }


def assess_image(data: bytes, mime: str, *, min_edge: int, min_variance: float) -> QualityAssessment:
    """Score one image. A missing decoder is unavailable, never a pass."""
    try:
        import cv2
        import numpy as np
        from PIL import Image, ImageOps
    except ImportError:
        return QualityAssessment("unavailable", "normal", "quality_unavailable", None, None, data, mime)

    try:
        with Image.open(io.BytesIO(data)) as image:
            orientation = image.getexif().get(274, 1)
            upright = ImageOps.exif_transpose(image)
            upright.load()
            rgb = upright.convert("RGB")
            width, height = rgb.size
    except Exception:
        return QualityAssessment("recapture", "normal", "unreadable", None, None, data, mime)

    stored = data
    stored_mime = mime
    if orientation not in (None, 1):
        encoded = _encode_png(rgb)
        if encoded is not None and len(encoded) <= MAX_BYTES:
            stored = encoded
            stored_mime = "image/png"

    long_edge = max(width, height)
    if long_edge < min_edge:
        return QualityAssessment("recapture", "normal", "too_small", long_edge, None, stored, stored_mime)

    gray = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2GRAY)
    variance = round(float(cv2.Laplacian(gray, cv2.CV_64F).var()), 2)
    if variance < min_variance:
        return QualityAssessment("recapture", "normal", "blurry", long_edge, variance, stored, stored_mime)
    return QualityAssessment("pass", "info", "sharp_enough", long_edge, variance, stored, stored_mime)


def collection_status(current: str, outcomes: list[str]) -> str:
    """Any current recapture keeps the case waiting for a replacement image."""
    if any(outcome == "recapture" for outcome in outcomes):
        if current == "collecting":
            return next_status(current, "quality_fail")
        return "recapture_required"
    if current == "recapture_required":
        return next_status(current, "slot_replaced")
    return current


def _encode_png(image: object) -> bytes | None:
    buffer = io.BytesIO()
    try:
        image.save(buffer, format="PNG")  # type: ignore[attr-defined]
    except Exception:
        return None
    return buffer.getvalue()
