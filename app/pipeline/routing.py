"""Pure routing. Approval requires every gate, including liveness and a strong face match."""

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Check:
    name: str
    outcome: str
    severity: str
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Route:
    status: str
    action: str
    reasons: tuple[Check, ...]
    checks: tuple[Check, ...]


REQUIRED_GATES = (
    "image_quality",
    "document_type",
    "required_fields",
    "pan_format",
    "name_agreement",
    "dob_agreement",
    "expiry",
    "address",
    "liveness",
    "face_match",
)


def decide(checks: list[Check], *, allow_auto_approve: bool = True) -> Route:
    """Recapture wins. Every required gate must pass before a case can be approved."""
    stored = tuple(checks)
    recapture = tuple(item for item in checks if item.outcome == "recapture")
    if recapture:
        return Route("recapture_required", "route_recapture", recapture, stored)
    present = {item.name for item in checks}
    blocking = [item for item in checks if item.outcome in {"fail", "unavailable"}]
    for name in REQUIRED_GATES:
        if name not in present:
            blocking.append(Check(name, "fail", "normal", {"code": f"{name}_missing"}))
    if not blocking and allow_auto_approve:
        return Route("approved", "route_approve", (), stored)
    if not blocking:
        blocking = [Check("auto_approve", "fail", "normal", {"code": "auto_approve_disabled"})]
    return Route("in_review", "route_review", tuple(blocking), stored)


def route_case(checks: list[Check]) -> Route:
    """Route a finished run. A strong face match and passing liveness can approve."""
    return decide(checks, allow_auto_approve=True)


def phase3_route(checks: list[Check]) -> Route:
    """Earlier name for the router. Approval now depends on the full gate list."""
    return route_case(checks)


def blocking_reasons(checks: list[Check]) -> list[Check]:
    recapture = [item for item in checks if item.outcome == "recapture"]
    if recapture:
        return recapture
    return [item for item in checks if item.outcome in {"fail", "unavailable"}]


def reason_payload(item: Check) -> dict[str, Any]:
    payload = dict(item.payload)
    code = str(payload.pop("code", item.name))
    return {
        "check": item.name,
        "outcome": item.outcome,
        "severity": item.severity,
        "code": code,
        "detail": payload,
    }
