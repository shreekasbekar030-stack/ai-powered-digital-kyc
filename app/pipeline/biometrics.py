"""Turn the document portrait box and the two frames into checks."""

import io
from typing import Any

from app.domain.files import sha256_hex
from app.pipeline.routing import Check
from app.ports.biometrics import FaceMatch, FaceMatcher, Liveness, LivenessResult

_BBOX_KEYS = ("x", "y", "w", "h")


def band_for_score(score: float, strong: float, weak: float) -> str:
    if score >= strong:
        return "strong"
    if score < weak:
        return "weak"
    return "uncertain"


def cap_vision_band(band: str) -> str:
    """A vision comparison cannot be stored as a strong match."""
    if band == "weak":
        return "weak"
    if band == "inconclusive":
        return "inconclusive"
    return "uncertain"


def assess_biometrics(
    *,
    documents: list[dict[str, Any]],
    extractions: dict[Any, dict[str, Any]],
    images: dict[str, bytes],
    liveness: Liveness,
    matcher: FaceMatcher,
) -> list[Check]:
    by_slot = {item["slot"]: item for item in documents}
    selfie = by_slot.get("selfie")
    secondary = by_slot.get("liveness_secondary")
    straight = images.get("selfie", b"")
    turned = images.get("liveness_secondary", b"")
    if selfie and secondary and selfie["sha256"] == secondary["sha256"]:
        live = LivenessResult("inconclusive", "identical_frames")
    elif not straight or not turned:
        live = LivenessResult("inconclusive", "frame_missing")
    else:
        live = liveness.assess(straight, turned)
    return [liveness_check(live), _face_check(documents, extractions, images, matcher)]


def liveness_check(result: LivenessResult) -> Check:
    if result.outcome == "pass":
        return Check("liveness", "pass", "info", {"code": "liveness_pass", "reason": result.reason})
    if result.outcome == "fail":
        return Check("liveness", "fail", "high", {"code": "liveness_failed", "reason": result.reason})
    return Check(
        "liveness",
        "fail",
        "normal",
        {"code": result.reason or "liveness_inconclusive", "reason": result.reason},
    )


def crop_portrait(image: bytes, bbox: dict[str, Any] | None) -> bytes | None:
    if not _valid_bbox(bbox):
        return None
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(io.BytesIO(image)) as opened:
            rgb = opened.convert("RGB")
            width, height = rgb.size
            left = int(float(bbox["x"]) * width)
            top = int(float(bbox["y"]) * height)
            right = int((float(bbox["x"]) + float(bbox["w"])) * width)
            bottom = int((float(bbox["y"]) + float(bbox["h"])) * height)
            if right - left < 1 or bottom - top < 1:
                return None
            crop = rgb.crop((left, top, min(width, right), min(height, bottom)))
            buffer = io.BytesIO()
            crop.save(buffer, format="PNG")
    except Exception:
        return None
    return buffer.getvalue()


def same_frame(left: bytes, right: bytes) -> bool:
    return sha256_hex(left) == sha256_hex(right)


def _face_check(
    documents: list[dict[str, Any]],
    extractions: dict[Any, dict[str, Any]],
    images: dict[str, bytes],
    matcher: FaceMatcher,
) -> Check:
    ovd = next((item for item in documents if item["slot"] == "ovd"), None)
    selfie = images.get("selfie", b"")
    if ovd is None or not selfie:
        return _portrait_missing()
    parsed = _parsed(extractions.get(ovd["id"]))
    portrait = crop_portrait(images.get("ovd", b""), parsed.get("portrait_bbox"))
    if portrait is None:
        return _portrait_missing()
    match = matcher.match(selfie, portrait)
    return face_check(match)


def face_check(match: FaceMatch) -> Check:
    payload = {
        "band": match.band,
        "score": match.score,
        "matcher_id": match.matcher_id,
        "matcher_version": match.matcher_version,
    }
    if match.band == "strong":
        return Check("face_match", "pass", "info", {"code": "face_strong", **payload})
    if match.band == "weak":
        return Check("face_match", "fail", "high", {"code": "face_weak", **payload})
    if match.band == "inconclusive":
        return Check("face_match", "fail", "high", {"code": "face_inconclusive", **payload})
    return Check("face_match", "fail", "normal", {"code": "face_uncertain", **payload})


def _portrait_missing() -> Check:
    return Check(
        "face_match",
        "fail",
        "high",
        {"code": "portrait_not_located", "band": "inconclusive", "reason": "portrait_not_located"},
    )


def _parsed(record: dict[str, Any] | None) -> dict[str, Any]:
    if not record or not record.get("valid"):
        return {}
    parsed = record.get("parsed") or {}
    return parsed if isinstance(parsed, dict) else {}


def _valid_bbox(bbox: dict[str, Any] | None) -> bool:
    if not isinstance(bbox, dict):
        return False
    try:
        values = {key: float(bbox[key]) for key in _BBOX_KEYS}
    except (KeyError, TypeError, ValueError):
        return False
    if values["w"] <= 0 or values["h"] <= 0:
        return False
    if any(number < 0 or number > 1 for number in values.values()):
        return False
    if values["x"] + values["w"] > 1.001 or values["y"] + values["h"] > 1.001:
        return False
    return True
