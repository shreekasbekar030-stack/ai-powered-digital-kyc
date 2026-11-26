"""Choose the face matcher. A missing local library falls back once."""

import logging

from app.adapters.local_face_matcher import LocalFaceMatcher
from app.adapters.vision_face_fallback import VisionFaceFallback
from app.ports.biometrics import FaceMatcher
from app.settings import Settings

logger = logging.getLogger("kyc")
_logged_fallback = False


def default_face_matcher(settings: Settings) -> FaceMatcher:
    global _logged_fallback
    if settings.face_matcher == "local":
        try:
            import cv2

            del cv2
        except ImportError:
            if not _logged_fallback:
                logger.warning(
                    "local face library is unavailable",
                    extra={"request_id": "-", "application_id": None, "event": "face_library_missing", "latency_ms": None},
                )
                _logged_fallback = True
            return VisionFaceFallback(settings)
        return LocalFaceMatcher(settings.face_strong, settings.face_weak)
    return VisionFaceFallback(settings)
