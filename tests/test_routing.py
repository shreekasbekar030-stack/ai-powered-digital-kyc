"""Routing, name bands, PAN format, and expiry. These tests do not call Groq or Postgres."""

from datetime import date

from app.domain.extraction import extraction_document
from app.pipeline.checks import build_checks, check_expiry, name_band, similarity
from app.pipeline.routing import Check, phase3_route


def _profile(**overrides: str) -> dict[str, str]:
    profile = {
        "full_name": "Asha R Iyer",
        "date_of_birth": "1994-03-02",
        "gender": "female",
        "pan": "ABCDE1234F",
        "ovd_type": "driving_licence",
        "ovd_number": "MH0120190012345",
        "address": "12 Sample Street, Pune, Maharashtra 411001",
    }
    profile.update(overrides)
    return profile


def _documents(expiry: str = "2099-01-01", year_only: str = "") -> tuple[list[dict], dict]:
    pan = extraction_document(
        "pan",
        full_name="Asha R Iyer",
        date_of_birth="1994-03-02",
        document_number="ABCDE1234F",
    )
    ovd_fields = {
        "full_name": "Asha R Iyer",
        "date_of_birth": "1994-03-02",
        "document_number": "MH0120190012345",
        "address": "12 Sample Street, Pune, Maharashtra 411001",
        "expiry_date": expiry,
    }
    if year_only:
        ovd_fields["date_of_birth"] = ""
        ovd_fields["year_of_birth"] = year_only
    ovd = extraction_document("driving_licence", **ovd_fields)
    documents = [
        {"id": "pan", "slot": "pan", "declared_type": "pan", "quality": {"outcome": "pass"}},
        {"id": "ovd", "slot": "ovd", "declared_type": "driving_licence", "quality": {"outcome": "pass"}},
    ]
    extractions = {
        "pan": {"valid": True, "parsed": pan},
        "ovd": {"valid": True, "parsed": ovd},
    }
    return documents, extractions


def _one(checks: list[Check], name: str) -> Check:
    return next(item for item in checks if item.name == name)


def test_name_bands() -> None:
    assert name_band(0.95, 0.92, 0.80) == ("pass", "info", "name_agrees")
    assert name_band(0.85, 0.92, 0.80) == ("fail", "normal", "name_review")
    assert name_band(0.50, 0.92, 0.80) == ("fail", "high", "name_below_floor")
    assert name_band(0.92, 0.92, 0.80)[0] == "pass"
    assert name_band(0.80, 0.92, 0.80)[1] == "normal"


def test_reordered_name_agrees() -> None:
    assert similarity("Asha R. Iyer", "IYER ASHA R") >= 0.92


def test_pan_format_and_letter_o_is_not_rewritten() -> None:
    documents, extractions = _documents()
    valid = build_checks(
        documents=documents,
        extractions=extractions,
        profile=_profile(),
        pan_status="skipped",
        today=date(2026, 11, 25),
        name_agree=0.92,
        name_review_floor=0.80,
    )
    assert _one(valid, "pan_format").outcome == "pass"

    invalid = build_checks(
        documents=documents,
        extractions=extractions,
        profile=_profile(pan="ABCDE12345"),
        pan_status="skipped",
        today=date(2026, 11, 25),
        name_agree=0.92,
        name_review_floor=0.80,
    )
    pan = _one(invalid, "pan_format")
    assert pan.outcome == "fail"
    assert pan.severity == "high"
    assert pan.payload["code"] == "pan_format_invalid"

    letter_o = build_checks(
        documents=documents,
        extractions=extractions,
        profile=_profile(pan="ABCDEO123F"),
        pan_status="skipped",
        today=date(2026, 11, 25),
        name_agree=0.92,
        name_review_floor=0.80,
    )
    assert _one(letter_o, "pan_format").outcome == "fail"


def test_expiry_uses_a_frozen_date() -> None:
    today = date(2026, 11, 25)
    expired = check_expiry("driving_licence", date(2026, 11, 24), today)
    assert expired.severity == "high"
    assert expired.payload["code"] == "document_expired"
    current = check_expiry("passport", date(2026, 11, 25), today)
    assert current.outcome == "pass"


def test_year_only_date_of_birth_fails_agreement() -> None:
    documents, extractions = _documents(year_only="1994")
    checks = build_checks(
        documents=documents,
        extractions=extractions,
        profile=_profile(),
        pan_status="verified",
        today=date(2026, 11, 25),
        name_agree=0.92,
        name_review_floor=0.80,
    )
    assert _one(checks, "dob_agreement").payload["code"] == "dob_year_only"


def test_missing_biometrics_review_and_recapture_wins() -> None:
    passing = [
        Check("image_quality", "pass", "info", {"code": "sharp_enough"}),
        Check("pan_format", "pass", "info", {"code": "pan_format_valid"}),
    ]
    reviewed = phase3_route(passing)
    assert reviewed.status == "in_review"
    assert {item.payload["code"] for item in reviewed.reasons} >= {"liveness_missing", "face_match_missing"}

    recapture = phase3_route(
        [
            Check("image_quality", "recapture", "normal", {"code": "blurry", "slots": [{"slot": "ovd"}]}),
            Check("pan_format", "fail", "high", {"code": "pan_format_invalid"}),
        ]
    )
    assert recapture.status == "recapture_required"
    assert recapture.action == "route_recapture"
    assert [item.name for item in recapture.reasons] == ["image_quality"]


def test_phase3_does_not_approve_even_if_biometrics_pass() -> None:
    checks = [
        Check("image_quality", "pass", "info", {"code": "sharp_enough"}),
        Check("liveness", "pass", "info", {"code": "live"}),
        Check("face_match", "pass", "info", {"code": "matched"}),
    ]
    routed = phase3_route(checks)
    assert routed.status == "in_review"
    assert routed.action == "route_review"
    assert routed.status != "approved"


def test_unavailable_quality_is_review_not_a_pass() -> None:
    documents, extractions = _documents()
    documents[0]["quality"] = {"outcome": "unavailable", "reason": "quality_unavailable"}
    checks = build_checks(
        documents=documents,
        extractions=extractions,
        profile=_profile(),
        pan_status="verified",
        today=date(2026, 11, 25),
        name_agree=0.92,
        name_review_floor=0.80,
    )
    quality = _one(checks, "image_quality")
    assert quality.outcome == "unavailable"
    assert phase3_route(checks).status == "in_review"
