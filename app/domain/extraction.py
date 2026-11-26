"""Extraction schema, parsing, and Aadhaar masking. The model output is not trusted blindly."""

import json
import re
from typing import Any

FIELD_NAMES = (
    "full_name",
    "fathers_name",
    "date_of_birth",
    "year_of_birth",
    "gender",
    "document_number",
    "address",
    "expiry_date",
    "nationality",
)
DOCUMENT_TYPES = frozenset({"pan", "passport", "driving_licence", "voter_id", "aadhaar", "unknown"})
CONFIDENCE = frozenset({"high", "medium", "low"})
SCHEMA_VERSION = "extraction.v1"

_AADHAAR = re.compile(r"(?<!\d)(?:\d[\s-]?){11}\d(?!\d)")


def empty_extraction() -> dict[str, Any]:
    return coerce_extraction({"document_type": "unknown", "unreadable": True})


def extraction_document(document_type: str, **field_values: str) -> dict[str, Any]:
    """Build a valid extraction. Tests and the fake reader use this."""
    fields = {
        name: {"value": field_values.get(name, ""), "confidence": "high" if field_values.get(name) else "low"}
        for name in FIELD_NAMES
    }
    return coerce_extraction(
        {
            "document_type": document_type,
            "type_confidence": "high",
            "fields": fields,
            "unreadable": False,
        }
    )


def coerce_extraction(data: dict[str, Any]) -> dict[str, Any]:
    document_type = str(data.get("document_type") or "unknown")
    if document_type not in DOCUMENT_TYPES:
        document_type = "unknown"
    type_confidence = str(data.get("type_confidence") or "low")
    if type_confidence not in CONFIDENCE:
        type_confidence = "low"
    incoming = data.get("fields") if isinstance(data.get("fields"), dict) else {}
    fields: dict[str, dict[str, str]] = {}
    for name in FIELD_NAMES:
        raw = incoming.get(name) if isinstance(incoming.get(name), dict) else {}
        value = raw.get("value")
        text = "" if value is None else str(value).strip()[:500]
        confidence = str(raw.get("confidence") or "low")
        if confidence not in CONFIDENCE:
            confidence = "low"
        fields[name] = {"value": text, "confidence": confidence}
    return {
        "schema_version": SCHEMA_VERSION,
        "document_type": document_type,
        "type_confidence": type_confidence,
        "fields": fields,
        "portrait_bbox": _bbox(data.get("portrait_bbox")),
        "unreadable": bool(data.get("unreadable")),
    }


def parse_model_text(text: str, declared_type: str) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """Return parsed fields, a masked raw payload, and whether the JSON was usable."""
    parsed_json = _load_json(text)
    if parsed_json is None:
        parsed = empty_extraction()
        return parsed, {"text": _mask_text(text, declared_type, parsed)}, False
    parsed = coerce_extraction(parsed_json)
    if declared_type == "aadhaar" or parsed["document_type"] == "aadhaar":
        for field in parsed["fields"].values():
            field["value"] = mask_aadhaar_text(field["value"])
    return parsed, {"text": _mask_text(text, declared_type, parsed)}, True


def mask_aadhaar_text(value: str) -> str:
    """Replace a 12-digit Aadhaar-like number with its last four digits."""

    def last_four(match: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", match.group(0))
        if len(digits) != 12:
            return match.group(0)
        return digits[-4:]

    return _AADHAAR.sub(last_four, value)


def _mask_text(text: str, declared_type: str, parsed: dict[str, Any]) -> str:
    if declared_type == "aadhaar" or parsed.get("document_type") == "aadhaar":
        text = mask_aadhaar_text(text)
    return text[:20000]


def _load_json(text: str) -> dict[str, Any] | None:
    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```(?:json)?", "", candidate, count=1, flags=re.IGNORECASE).strip()
        candidate = re.sub(r"```$", "", candidate).strip()
    for blob in (candidate, _first_object(candidate)):
        if not blob:
            continue
        try:
            loaded = json.loads(blob)
        except json.JSONDecodeError:
            continue
        if isinstance(loaded, dict):
            return loaded
    return None


def _first_object(text: str) -> str:
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    return match.group(0) if match else ""


def _bbox(value: Any) -> dict[str, float] | None:
    if not isinstance(value, dict):
        return None
    try:
        box = {key: float(value[key]) for key in ("x", "y", "w", "h")}
    except (KeyError, TypeError, ValueError):
        return None
    if any(number < 0 or number > 1 for number in box.values()):
        return None
    return box
