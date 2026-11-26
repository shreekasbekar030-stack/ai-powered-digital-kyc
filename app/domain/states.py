"""Legal application status transitions from architecture section 8."""

from app.domain.errors import InvalidState

STATUSES = (
    "draft",
    "collecting",
    "processing",
    "approved",
    "in_review",
    "recapture_required",
    "verification_unavailable",
    "declined",
)

# (current status, event) -> next status
_TRANSITIONS: dict[tuple[str, str], str] = {
    ("draft", "consent"): "collecting",
    ("collecting", "upload"): "collecting",
    ("collecting", "submit"): "processing",
    ("collecting", "quality_fail"): "recapture_required",
    ("recapture_required", "slot_replaced"): "collecting",
    ("processing", "route_approve"): "approved",
    ("processing", "route_review"): "in_review",
    ("processing", "route_recapture"): "recapture_required",
    ("processing", "run_failed"): "verification_unavailable",
    ("verification_unavailable", "submit"): "processing",
    ("in_review", "approve"): "approved",
    ("in_review", "decline"): "declined",
    ("in_review", "recapture"): "recapture_required",
    ("verification_unavailable", "decline"): "declined",
}


def next_status(current: str, event: str) -> str:
    """Return the next status, or raise when the event is illegal."""
    try:
        return _TRANSITIONS[(current, event)]
    except KeyError as exc:
        raise InvalidState(f"Cannot {event} while the application is {current}.") from exc


def assert_upload_allowed(current: str) -> None:
    """A document can be stored while collecting, or while replacing a failed image."""
    if current == "draft":
        raise InvalidState("Consent is required before upload.")
    if current not in {"collecting", "recapture_required"}:
        raise InvalidState("This application cannot accept documents.")
