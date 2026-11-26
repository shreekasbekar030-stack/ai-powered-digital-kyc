"""Deterministic checks. They use the confirmed profile and the stored extractions."""

from datetime import date, datetime
from typing import Any

from rapidfuzz import fuzz

from app.domain.pan import normalize_pan, pan_is_valid
from app.pipeline.routing import Check


def build_checks(
    *,
    documents: list[dict[str, Any]],
    extractions: dict[Any, dict[str, Any]],
    profile: dict[str, str],
    pan_status: str,
    today: date,
    name_agree: float,
    name_review_floor: float,
) -> list[Check]:
    by_slot = {item["slot"]: item for item in documents}
    pan_doc = by_slot.get("pan")
    ovd_doc = by_slot.get("ovd")
    pan_parsed = _usable(extractions.get(pan_doc["id"]) if pan_doc else None)
    ovd_parsed = _usable(extractions.get(ovd_doc["id"]) if ovd_doc else None)
    return [
        _image_quality(documents, pan_parsed, ovd_parsed),
        _document_type(pan_doc, ovd_doc, pan_parsed, ovd_parsed, profile),
        _required_fields(profile, pan_parsed, ovd_parsed),
        _pan_format(profile.get("pan", "")),
        _name_agreement(profile.get("full_name", ""), pan_parsed, ovd_parsed, name_agree, name_review_floor),
        _dob(profile.get("date_of_birth", ""), pan_parsed, ovd_parsed, today),
        _expiry(profile.get("ovd_type", ""), ovd_parsed, today),
        _address(profile.get("address", "")),
        _pan_bureau(pan_status),
        Check("ckyc", "skipped", "info", {"code": "ckyc_not_checked", "result": "not_checked"}),
    ]


def name_band(score: float, agree: float, floor: float) -> tuple[str, str, str]:
    if score >= agree:
        return "pass", "info", "name_agrees"
    if score >= floor:
        return "fail", "normal", "name_review"
    return "fail", "high", "name_below_floor"


def similarity(left: str, right: str) -> float:
    first = _normalize_name(left)
    second = _normalize_name(right)
    if not first or not second:
        return 0.0
    return fuzz.token_sort_ratio(first, second) / 100


def check_expiry(ovd_type: str, expiry: date | None, today: date, raw_unreadable: bool = False) -> Check:
    if raw_unreadable:
        return Check("expiry", "fail", "normal", {"code": "expiry_unreadable"})
    if ovd_type in {"passport", "driving_licence"} and expiry is None:
        return Check("expiry", "fail", "normal", {"code": "expiry_missing"})
    if expiry is not None and expiry < today:
        return Check("expiry", "fail", "high", {"code": "document_expired", "as_of": today.isoformat()})
    return Check("expiry", "pass", "info", {"code": "expiry_valid", "as_of": today.isoformat()})


def _image_quality(
    documents: list[dict[str, Any]],
    pan_parsed: dict[str, Any],
    ovd_parsed: dict[str, Any],
) -> Check:
    parsed_by_slot = {"pan": pan_parsed, "ovd": ovd_parsed}
    failures = []
    unavailable = []
    for document in documents:
        quality = document.get("quality") or {}
        parsed = parsed_by_slot.get(document["slot"]) or {}
        if quality.get("outcome") == "recapture" or parsed.get("unreadable"):
            failures.append(
                {
                    "slot": document["slot"],
                    "reason": "unreadable" if parsed.get("unreadable") else quality.get("reason", "unreadable"),
                }
            )
        elif quality.get("outcome") != "pass":
            unavailable.append(document["slot"])
    if failures:
        code = failures[0]["reason"] if len(failures) == 1 else "image_quality_failed"
        return Check("image_quality", "recapture", "normal", {"code": code, "slots": failures})
    if unavailable:
        return Check("image_quality", "unavailable", "normal", {"code": "quality_unavailable", "slots": unavailable})
    return Check("image_quality", "pass", "info", {"code": "sharp_enough"})


def _document_type(
    pan_doc: dict[str, Any] | None,
    ovd_doc: dict[str, Any] | None,
    pan_parsed: dict[str, Any],
    ovd_parsed: dict[str, Any],
    profile: dict[str, str],
) -> Check:
    problems: list[dict[str, str]] = []
    high = False
    for document, parsed in ((pan_doc, pan_parsed), (ovd_doc, ovd_parsed)):
        if document is None:
            continue
        declared = document["declared_type"]
        predicted = parsed.get("document_type") or "unknown"
        if not parsed or predicted in {"", "unknown"}:
            problems.append({"slot": document["slot"], "code": "document_type_unknown"})
            continue
        if predicted != declared:
            high = True
            problems.append({"slot": document["slot"], "code": "document_type_mismatch"})
        elif parsed.get("type_confidence") != "high":
            problems.append({"slot": document["slot"], "code": "document_type_low_confidence"})
    if ovd_doc is not None and profile.get("ovd_type") and profile["ovd_type"] != ovd_doc["declared_type"]:
        high = True
        problems.append({"slot": "ovd", "code": "document_type_mismatch"})
    if not problems:
        return Check("document_type", "pass", "info", {"code": "document_type_matches"})
    code = "document_type_mismatch" if high else problems[0]["code"]
    return Check("document_type", "fail", "high" if high else "normal", {"code": code, "items": problems})


def _required_fields(profile: dict[str, str], pan_parsed: dict[str, Any], ovd_parsed: dict[str, Any]) -> Check:
    missing = [
        name
        for name in ("full_name", "date_of_birth", "pan", "ovd_number")
        if not str(profile.get(name) or "").strip()
    ]
    low = _unchanged_low_confidence(profile, pan_parsed, ovd_parsed)
    if missing:
        return Check("required_fields", "fail", "normal", {"code": "required_fields_missing", "fields": missing})
    if low:
        return Check("required_fields", "fail", "normal", {"code": "low_confidence_unchanged", "fields": low})
    return Check("required_fields", "pass", "info", {"code": "required_fields_present"})


def _unchanged_low_confidence(
    profile: dict[str, str],
    pan_parsed: dict[str, Any],
    ovd_parsed: dict[str, Any],
) -> list[str]:
    flagged = []
    pairs = (
        ("full_name", profile.get("full_name", ""), (_field(pan_parsed, "full_name"), _field(ovd_parsed, "full_name"))),
        ("date_of_birth", profile.get("date_of_birth", ""), (_field(pan_parsed, "date_of_birth"), _field(ovd_parsed, "date_of_birth"))),
        ("pan", profile.get("pan", ""), (_field(pan_parsed, "document_number"),)),
        ("ovd_number", profile.get("ovd_number", ""), (_field(ovd_parsed, "document_number"),)),
        ("address", profile.get("address", ""), (_field(ovd_parsed, "address"),)),
    )
    for name, confirmed, sources in pairs:
        for source in sources:
            value = source["value"]
            if (
                value.strip()
                and source["confidence"] == "low"
                and value.strip().casefold() == confirmed.strip().casefold()
            ):
                flagged.append(name)
                break
    return flagged


def _pan_format(value: str) -> Check:
    if pan_is_valid(value):
        return Check("pan_format", "pass", "info", {"code": "pan_format_valid"})
    return Check("pan_format", "fail", "high", {"code": "pan_format_invalid"})


def _name_agreement(
    confirmed: str,
    pan_parsed: dict[str, Any],
    ovd_parsed: dict[str, Any],
    agree: float,
    floor: float,
) -> Check:
    extracted = [
        item["value"]
        for item in (_field(pan_parsed, "full_name"), _field(ovd_parsed, "full_name"))
        if item["value"].strip()
    ]
    if not extracted:
        return Check("name_agreement", "fail", "normal", {"code": "name_not_read"})
    score = min(similarity(confirmed, value) for value in extracted)
    outcome, severity, code = name_band(score, agree, floor)
    return Check(
        "name_agreement",
        outcome,
        severity,
        {"code": code, "score": round(score, 4)},
    )


def _dob(confirmed: str, pan_parsed: dict[str, Any], ovd_parsed: dict[str, Any], today: date) -> Check:
    parsed = _parse_date(confirmed)
    if parsed is None:
        return Check("dob_agreement", "fail", "normal", {"code": "dob_missing"})
    if parsed > today:
        return Check("dob_agreement", "fail", "normal", {"code": "dob_in_future", "as_of": today.isoformat()})
    age = _age(parsed, today)
    if age < 18 or age > 100:
        return Check(
            "dob_agreement",
            "fail",
            "high" if age < 18 else "normal",
            {"code": "age_out_of_scope", "as_of": today.isoformat()},
        )
    for source in (pan_parsed, ovd_parsed):
        kind, found = _extracted_date(source)
        if kind == "year_only":
            return Check("dob_agreement", "fail", "normal", {"code": "dob_year_only"})
        if kind == "invalid":
            return Check("dob_agreement", "fail", "normal", {"code": "dob_mismatch"})
        if kind == "full" and found != parsed:
            return Check("dob_agreement", "fail", "normal", {"code": "dob_mismatch"})
    return Check("dob_agreement", "pass", "info", {"code": "dob_agrees", "as_of": today.isoformat()})


def _expiry(ovd_type: str, ovd_parsed: dict[str, Any], today: date) -> Check:
    raw = _field(ovd_parsed, "expiry_date")["value"]
    if raw and _parse_date(raw) is None:
        return check_expiry(ovd_type, None, today, raw_unreadable=True)
    return check_expiry(ovd_type, _parse_date(raw) if raw else None, today)


def _address(value: str) -> Check:
    if len(value.strip()) < 12:
        return Check("address", "fail", "normal", {"code": "address_incomplete"})
    return Check("address", "pass", "info", {"code": "address_present"})


def _pan_bureau(status: str) -> Check:
    if status == "verified":
        return Check("pan_bureau", "pass", "info", {"code": "pan_verified"})
    if status == "mismatch":
        return Check("pan_bureau", "fail", "high", {"code": "pan_mismatch"})
    if status == "unavailable":
        return Check("pan_bureau", "unavailable", "normal", {"code": "pan_unavailable"})
    return Check("pan_bureau", "skipped", "info", {"code": "pan_not_checked"})


def _usable(record: dict[str, Any] | None) -> dict[str, Any]:
    if not record or not record.get("valid"):
        return {}
    parsed = record.get("parsed") or {}
    return parsed if isinstance(parsed, dict) else {}


def _field(parsed: dict[str, Any], name: str) -> dict[str, str]:
    fields = parsed.get("fields") if isinstance(parsed.get("fields"), dict) else {}
    raw = fields.get(name) if isinstance(fields.get(name), dict) else {}
    value = raw.get("value")
    confidence = raw.get("confidence") or "low"
    return {"value": "" if value is None else str(value), "confidence": str(confidence)}


def _extracted_date(parsed: dict[str, Any]) -> tuple[str, date | None]:
    raw = _field(parsed, "date_of_birth")["value"].strip()
    if raw:
        parsed_date = _parse_date(raw)
        if parsed_date is None:
            return "invalid", None
        return "full", parsed_date
    if _field(parsed, "year_of_birth")["value"].strip():
        return "year_only", None
    return "missing", None


def _parse_date(value: str) -> date | None:
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def _age(born: date, today: date) -> int:
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def _normalize_name(value: str) -> str:
    cleaned = "".join(character if character.isalnum() or character.isspace() else " " for character in value)
    return " ".join(cleaned.upper().split())
