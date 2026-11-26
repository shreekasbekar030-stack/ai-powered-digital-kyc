"""Confirmed profile. The applicant's saved values are what later checks use."""

from datetime import datetime
from typing import Any

from app.domain.errors import Unprocessable
from app.domain.files import OVD_TYPES
from app.domain.pan import normalize_pan

_LIMITS = {
    "full_name": 200,
    "gender": 40,
    "pan": 20,
    "ovd_number": 40,
    "address": 500,
}


def validate_profile(payload: dict[str, Any]) -> dict[str, str]:
    if not isinstance(payload, dict):
        raise Unprocessable("The confirmed fields are not valid.")
    profile = {
        "full_name": _text(payload.get("full_name"), "Full name", _LIMITS["full_name"], required=True),
        "date_of_birth": _date(payload.get("date_of_birth")),
        "gender": _text(payload.get("gender", ""), "Gender", _LIMITS["gender"], required=False),
        "pan": normalize_pan(_text(payload.get("pan"), "PAN", _LIMITS["pan"], required=True)),
        "ovd_type": _text(payload.get("ovd_type"), "Identity document type", 40, required=True),
        "ovd_number": _text(payload.get("ovd_number"), "Identity document number", _LIMITS["ovd_number"], True),
        "address": _text(payload.get("address", ""), "Address", _LIMITS["address"], required=False),
    }
    if profile["ovd_type"] not in OVD_TYPES:
        raise Unprocessable("The identity document type is not valid.")
    return profile


def profile_diff(sources: dict[str, Any], profile: dict[str, str]) -> list[dict[str, str]]:
    """Label each confirmed field unchanged, edited, or filled. Values are not copied."""
    pan = sources.get("pan") or {}
    ovd = sources.get("ovd") or {}
    ovd_type = ovd.get("document_type") or ""
    if ovd_type in {"", "unknown"}:
        ovd_type = ""
    pairs = (
        ("full_name", _field(pan, "full_name") or _field(ovd, "full_name"), profile["full_name"]),
        ("date_of_birth", _field(pan, "date_of_birth") or _field(ovd, "date_of_birth"), profile["date_of_birth"]),
        ("gender", _field(pan, "gender") or _field(ovd, "gender"), profile["gender"]),
        ("pan", normalize_pan(_field(pan, "document_number")), profile["pan"]),
        ("ovd_type", ovd_type, profile["ovd_type"]),
        ("ovd_number", _field(ovd, "document_number"), profile["ovd_number"]),
        ("address", _field(ovd, "address"), profile["address"]),
    )
    return [{"field": name, "change": _change(previous, confirmed)} for name, previous, confirmed in pairs]


def _field(parsed: dict[str, Any], name: str) -> str:
    fields = parsed.get("fields") if isinstance(parsed.get("fields"), dict) else {}
    raw = fields.get(name) if isinstance(fields.get(name), dict) else {}
    value = raw.get("value")
    return "" if value is None else str(value).strip()


def _change(previous: str, confirmed: str) -> str:
    left = previous.strip()
    right = confirmed.strip()
    if left == right:
        return "unchanged"
    if left == "":
        return "filled"
    return "edited"


def _text(value: object, label: str, limit: int, required: bool) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise Unprocessable(f"{label} is not valid.")
    text = value.strip()
    if any(ord(character) < 32 for character in text):
        raise Unprocessable(f"{label} contains a character that is not allowed.")
    if required and not text:
        raise Unprocessable(f"{label} is required.")
    if len(text) > limit:
        raise Unprocessable(f"{label} is too long.")
    return text


def _date(value: object) -> str:
    if not isinstance(value, str):
        raise Unprocessable("Date of birth must be YYYY-MM-DD.")
    try:
        parsed = datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError as exc:
        raise Unprocessable("Date of birth must be YYYY-MM-DD.") from exc
    return parsed.isoformat()
