"""Vision face comparison. Its band is capped so it cannot auto-approve."""

import base64
import json
import logging
from collections.abc import Callable

import httpx

from app.pipeline.biometrics import cap_vision_band
from app.ports.biometrics import FaceMatch
from app.settings import Settings

logger = logging.getLogger("kyc")


class VisionFaceFallback:
    """Ask Groq to compare two images, then refuse a strong band."""

    def __init__(
        self,
        settings: Settings | None = None,
        inner: Callable[[bytes, bytes], FaceMatch] | None = None,
    ) -> None:
        self.settings = settings
        self.inner = inner

    def match(self, selfie: bytes, portrait: bytes) -> FaceMatch:
        try:
            result = self.inner(selfie, portrait) if self.inner is not None else self._compare(selfie, portrait)
        except httpx.TimeoutException:
            _log("face_timeout")
            return FaceMatch(None, "inconclusive", "vision_fallback", "extraction.v1.0")
        except Exception:
            _log("face_failed")
            return FaceMatch(None, "inconclusive", "vision_fallback", "extraction.v1.0")
        return FaceMatch(
            result.score,
            cap_vision_band(result.band),
            "vision_fallback",
            result.matcher_version,
        )

    def _compare(self, selfie: bytes, portrait: bytes) -> FaceMatch:
        settings = self.settings
        key = "" if settings is None else (settings.vision_api_key or "").strip()
        if settings is None or not key:
            return FaceMatch(None, "inconclusive", "vision_fallback", "extraction.v1.0")
        base = (settings.vision_api_base or "https://api.groq.com/openai/v1").rstrip("/")
        timeout = getattr(settings, "face_timeout_seconds", 10)
        body = {
            "model": settings.vision_model or "qwen/qwen3.8-27b",
            "temperature": 0,
            "max_completion_tokens": 200,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                "Compare the selfie and the document portrait. "
                                "Return JSON {\"band\": \"uncertain\" or \"weak\" or \"inconclusive\"}. "
                                "Do not return strong."
                            ),
                        },
                        {"type": "image_url", "image_url": {"url": _data_url(selfie)}},
                        {"type": "image_url", "image_url": {"url": _data_url(portrait)}},
                    ],
                }
            ],
        }
        response = httpx.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json=body,
            timeout=httpx.Timeout(timeout),
            follow_redirects=False,
        )
        response.raise_for_status()
        text = response.json()["choices"][0]["message"].get("content") or ""
        band = "inconclusive"
        try:
            loaded = json.loads(text)
            if isinstance(loaded, dict) and isinstance(loaded.get("band"), str):
                band = loaded["band"]
        except json.JSONDecodeError:
            band = "inconclusive"
        return FaceMatch(None, band, "vision_fallback", "extraction.v1.0")


def _data_url(image: bytes) -> str:
    encoded = base64.b64encode(image).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _log(event: str) -> None:
    logger.warning(
        "vision face comparison did not finish",
        extra={"request_id": "-", "application_id": None, "event": event, "latency_ms": None},
    )
