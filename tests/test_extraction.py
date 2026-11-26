"""Groq response parsing and Aadhaar masking. No network."""

import json

import httpx

from app.adapters.groq_extractor import GroqExtractor
from app.domain.extraction import mask_aadhaar_text, parse_model_text
from app.settings import Settings

_AADHAAR = "234567890123"
_FIELDS = {
    "full_name": {"value": "Asha R Iyer", "confidence": "high"},
    "fathers_name": {"value": "", "confidence": "low"},
    "date_of_birth": {"value": "1994-03-02", "confidence": "high"},
    "year_of_birth": {"value": "", "confidence": "low"},
    "gender": {"value": "", "confidence": "low"},
    "document_number": {"value": "ABCDE1234F", "confidence": "high"},
    "address": {"value": "", "confidence": "low"},
    "expiry_date": {"value": "", "confidence": "low"},
    "nationality": {"value": "", "confidence": "low"},
}


def test_fenced_json_parses_and_plain_text_fails_closed() -> None:
    body = {"document_type": "pan", "type_confidence": "high", "fields": _FIELDS, "unreadable": False}
    parsed, _raw, valid = parse_model_text("```json\n" + json.dumps(body) + "\n```", "pan")
    assert valid is True
    assert parsed["document_type"] == "pan"
    assert parsed["fields"]["document_number"]["value"] == "ABCDE1234F"

    failed, raw, ok = parse_model_text("I cannot read this image", "pan")
    assert ok is False
    assert failed["unreadable"] is True
    assert raw["text"] == "I cannot read this image"


def test_aadhaar_number_is_masked_and_pan_is_not() -> None:
    spaced = "2345 6789 0123"
    assert "234567890123" not in mask_aadhaar_text(f"number {_AADHAAR} end")
    assert mask_aadhaar_text(spaced) == "0123"

    body = {
        "document_type": "aadhaar",
        "type_confidence": "high",
        "fields": {
            **_FIELDS,
            "document_number": {"value": _AADHAAR, "confidence": "high"},
        },
        "unreadable": False,
    }
    parsed, raw, valid = parse_model_text(json.dumps(body), "aadhaar")
    assert valid is True
    assert parsed["fields"]["document_number"]["value"] == "0123"
    assert _AADHAAR not in json.dumps(raw)

    pan_text = json.dumps({"document_type": "pan", "fields": _FIELDS})
    _parsed, pan_raw, _valid = parse_model_text(pan_text, "pan")
    assert "ABCDE1234F" in pan_raw["text"]


def test_groq_request_uses_the_vision_model_and_an_empty_key_does_not_call(monkeypatch) -> None:
    settings = Settings(
        vision_api_base="https://api.groq.com/openai/v1",
        vision_api_key="",
        vision_model="qwen/qwen3.8-27b",
    )
    quiet = GroqExtractor(settings)
    result = quiet.extract(b"image", "pan", "image/png")
    assert result.valid is False
    assert result.parsed["unreadable"] is False
    assert result.model_name == "qwen/qwen3.8-27b"

    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        body = json.loads(request.content.decode())
        seen["model"] = body["model"]
        seen["image"] = body["messages"][1]["content"][1]["image_url"]["url"]
        content = json.dumps(
            {"document_type": "pan", "type_confidence": "high", "fields": _FIELDS, "unreadable": False}
        )
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    live = GroqExtractor(
        Settings(
            vision_api_base="https://api.groq.com/openai/v1",
            vision_api_key="test-key",
            vision_model="qwen/qwen3.8-27b",
        ),
        http=client,
    )
    extracted = live.extract(b"\x89PNG", "pan", "image/png")
    assert seen["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert seen["model"] == "qwen/qwen3.8-27b"
    assert seen["auth"] == "Bearer test-key"
    assert str(seen["image"]).startswith("data:image/png;base64,")
    assert extracted.valid is True
    assert extracted.parsed["document_type"] == "pan"
    monkeypatch.delenv("VISION_API_KEY", raising=False)
