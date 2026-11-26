"""Groq vision extractor. The API is OpenAI-compatible and the key stays in the environment."""

import base64
import logging
from typing import Any

import httpx

from app.domain.extraction import coerce_extraction, empty_extraction, parse_model_text
from app.pipeline.prompt import PROMPT_VERSION, system_prompt, user_prompt
from app.ports.extractor import ExtractionResult, ExtractionTimeout
from app.settings import Settings

logger = logging.getLogger("kyc")
DEFAULT_BASE = "https://api.groq.com/openai/v1"
DEFAULT_MODEL = "qwen/qwen3.8-27b"


class GroqExtractor:
    """Reads one document image through Groq. An empty key does not call the network."""

    def __init__(self, settings: Settings, http: httpx.Client | None = None) -> None:
        self.settings = settings
        self._http = http

    def extract(self, image: bytes, declared_type: str, mime: str) -> ExtractionResult:
        model = self.settings.vision_model or DEFAULT_MODEL
        key = (self.settings.vision_api_key or "").strip()
        if not key:
            parsed = coerce_extraction({"document_type": "unknown", "unreadable": False})
            return ExtractionResult(False, parsed, {"text": ""}, model, PROMPT_VERSION)

        base = (self.settings.vision_api_base or DEFAULT_BASE).rstrip("/")
        body = _request_body(model, declared_type, mime, image)
        try:
            payload = self._complete(f"{base}/chat/completions", key, body)
        except ExtractionTimeout:
            raise
        except httpx.HTTPError:
            _log("vision_failed")
            parsed = empty_extraction()
            return ExtractionResult(False, parsed, {"text": ""}, model, PROMPT_VERSION)

        text = _message_text(payload)
        parsed, raw, valid = parse_model_text(text, declared_type)
        return ExtractionResult(valid, parsed, raw, model, PROMPT_VERSION)

    def _complete(self, url: str, key: str, body: dict[str, Any]) -> dict[str, Any]:
        timeout = getattr(self.settings, "vision_timeout_seconds", 20)
        owns_client = self._http is None
        client = self._http or httpx.Client(timeout=httpx.Timeout(timeout), follow_redirects=False)
        try:
            response = client.post(url, headers=_headers(key), json=body)
            if response.status_code == 400 and "response_format" in body:
                retry = {name: value for name, value in body.items() if name != "response_format"}
                retry.pop("temperature", None)
                response = client.post(url, headers=_headers(key), json=retry)
            response.raise_for_status()
            loaded = response.json()
        except httpx.TimeoutException as exc:
            _log("vision_timeout")
            raise ExtractionTimeout("The document could not be read in time.") from exc
        finally:
            if owns_client:
                client.close()
        if not isinstance(loaded, dict):
            raise httpx.HTTPError("The vision response was not a JSON object.")
        return loaded


def _request_body(model: str, declared_type: str, mime: str, image: bytes) -> dict[str, Any]:
    encoded = base64.b64encode(image).decode("ascii")
    return {
        "model": model,
        "temperature": 0,
        "max_completion_tokens": 2048,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt()},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_prompt(declared_type)},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}},
                ],
            },
        ],
    }


def _headers(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def _message_text(payload: dict[str, Any]) -> str:
    try:
        message = payload["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        return ""
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, str) and content.strip():
        return content
    reasoning = message.get("reasoning")
    return reasoning if isinstance(reasoning, str) else ""


VisionExtractor = GroqExtractor


def _log(event: str) -> None:
    logger.warning(
        "vision request did not return fields",
        extra={"request_id": "-", "application_id": None, "event": event, "latency_ms": None},
    )
