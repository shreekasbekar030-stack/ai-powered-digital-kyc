"""Reviewer decisions. The router still cannot decline a case."""

import uuid
from typing import Any

from app.domain.errors import InvalidState, Unprocessable
from app.domain.states import next_status
from app.pipeline.routing import Check, reason_payload

SLOTS = ("pan", "ovd", "selfie", "liveness_secondary")
_DECISION_ACTION = {"approve": "approve", "decline": "decline", "recapture": "request_recapture"}
_PASSED = {"pass", "skipped"}


def apply_action(
    cases: Any,
    application_id: uuid.UUID,
    action: str,
    note: str,
    slots: list[str],
) -> dict[str, Any]:
    if action not in _DECISION_ACTION:
        raise Unprocessable("Choose approve, decline, or recapture.")
    cleaned_note = note.strip()
    cleaned_slots = _slots(action, slots)
    now = cases.clock.now()
    with cases.database.transaction() as connection:
        row = cases._lock_application(connection, application_id, lock=True)
        run_id, checks = _latest_run(connection, application_id)
        _require_note(action, cleaned_note, checks)
        try:
            final = next_status(row["status"], action)
        except InvalidState:
            raise InvalidState(f"Cannot {action} while the application is {row['status']}.") from None
        override = action == "approve" and any(item.outcome not in _PASSED for item in checks)
        decision_action = _DECISION_ACTION[action]
        connection.execute(
            """
            INSERT INTO decisions (
                id, application_id, run_id, actor_type, action, note, override, created_at
            )
            VALUES (%s, %s, %s, 'reviewer', %s, %s, %s, %s)
            """,
            (
                uuid.uuid4(),
                application_id,
                run_id,
                decision_action,
                cleaned_note or None,
                override,
                now,
            ),
        )
        ready = final == "approved"
        connection.execute(
            """
            UPDATE applications
            SET status = %s, updated_at = %s, ready_for_account_opening = %s
            WHERE id = %s
            """,
            (final, now, ready, application_id),
        )
        document_ids = _current_ids(connection, application_id) if action == "recapture" else {}
        cases._audit(
            connection,
            application_id,
            "reviewer_action",
            {
                "action": decision_action,
                "override": override,
                "note_present": bool(cleaned_note),
                "slots": cleaned_slots,
                "document_ids": document_ids,
            },
            now,
            run_id,
        )
        cases._audit(
            connection,
            application_id,
            "status_changed",
            {"from": row["status"], "to": final},
            now,
            run_id,
        )
        if ready:
            cases.accounts.mark_ready(application_id)
            cases._audit(
                connection,
                application_id,
                "account_opening_marked",
                {"ready_for_account_opening": True},
                now,
                run_id,
            )
    return {
        "id": str(application_id),
        "reference_code": row["reference_code"],
        "status": final,
        "action": action,
        "override": override,
        "ready_for_account_opening": ready,
    }


def queue(cases: Any) -> dict[str, Any]:
    with cases.database.transaction() as connection:
        rows = connection.execute(
            """
            SELECT a.id, a.reference_code, a.updated_at, c.payload
            FROM applications a
            LEFT JOIN LATERAL (
                SELECT id
                FROM verification_runs
                WHERE application_id = a.id
                ORDER BY started_at DESC
                LIMIT 1
            ) r ON true
            LEFT JOIN checks c ON c.run_id = r.id AND c.severity = 'high'
            WHERE a.status = 'in_review'
            ORDER BY a.updated_at ASC, a.id
            """
        ).fetchall()
    grouped: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for item in rows:
        key = str(item["id"])
        if key not in grouped:
            grouped[key] = {
                "id": key,
                "reference_code": item["reference_code"],
                "waiting_since": item["updated_at"].isoformat(),
                "high_severity_codes": [],
            }
            order.append(key)
        code = _code(item["payload"])
        if code and code not in grouped[key]["high_severity_codes"]:
            grouped[key]["high_severity_codes"].append(code)
    return {"cases": [grouped[key] for key in order]}


def case_detail(cases: Any, application_id: uuid.UUID) -> dict[str, Any]:
    with cases.database.transaction() as connection:
        row = cases._lock_application(connection, application_id, lock=False)
        documents = connection.execute(
            """
            SELECT d.id, d.slot, d.declared_type, d.mime, e.parsed, e.valid
            FROM documents d
            LEFT JOIN LATERAL (
                SELECT parsed, valid
                FROM extractions
                WHERE document_id = d.id
                ORDER BY created_at DESC
                LIMIT 1
            ) e ON true
            WHERE d.application_id = %s AND d.is_current
            ORDER BY d.created_at
            """,
            (application_id,),
        ).fetchall()
        _run_id, checks = _latest_run(connection, application_id)
        decisions = connection.execute(
            """
            SELECT actor_type, action, note, override, created_at
            FROM decisions
            WHERE application_id = %s
            ORDER BY created_at ASC, ctid ASC
            """,
            (application_id,),
        ).fetchall()
        events = connection.execute(
            """
            SELECT event_type, payload, created_at
            FROM audit_events
            WHERE application_id = %s
            ORDER BY created_at ASC, ctid ASC
            """,
            (application_id,),
        ).fetchall()
    ranked = sorted(checks, key=lambda item: {"high": 0, "normal": 1, "info": 2}.get(item.severity, 3))
    return {
        "id": str(row["id"]),
        "reference_code": row["reference_code"],
        "status": row["status"],
        "ready_for_account_opening": bool(row["ready_for_account_opening"]),
        "confirmed_profile": row["confirmed_profile"],
        "documents": [
            {
                "document_id": str(item["id"]),
                "slot": item["slot"],
                "declared_type": item["declared_type"],
                "mime": item["mime"],
                "content_url": (
                    f"/api/review/applications/{application_id}/documents/{item['id']}/content"
                ),
                "extraction": item["parsed"] if item["valid"] else None,
            }
            for item in documents
        ],
        "checks": [reason_payload(item) for item in ranked],
        "decisions": [
            {
                "actor_type": item["actor_type"],
                "action": item["action"],
                "note": item["note"],
                "override": item["override"],
                "created_at": item["created_at"].isoformat(),
            }
            for item in decisions
        ],
        "timeline": [_timeline_item(item) for item in events],
    }


def _slots(action: str, slots: list[str]) -> list[str]:
    if action != "recapture":
        return []
    unique = []
    for slot in slots:
        if slot not in unique:
            unique.append(slot)
    if not unique:
        raise Unprocessable("Choose at least one document to replace.", {"slots": "required"})
    unknown = [slot for slot in unique if slot not in SLOTS]
    if unknown:
        raise Unprocessable("The document slot is not valid.", {"slots": unknown})
    return unique


def _require_note(action: str, note: str, checks: list[Check]) -> None:
    high = any(item.severity == "high" for item in checks)
    if action == "approve" and high and not note:
        raise Unprocessable(
            "A note is required to approve a high-severity case.",
            {"note": "required"},
        )
    if action in {"decline", "recapture"} and not note:
        raise Unprocessable("A note is required for this decision.", {"note": "required"})


def _latest_run(connection: Any, application_id: uuid.UUID) -> tuple[uuid.UUID | None, list[Check]]:
    run = connection.execute(
        """
        SELECT id
        FROM verification_runs
        WHERE application_id = %s
        ORDER BY started_at DESC
        LIMIT 1
        """,
        (application_id,),
    ).fetchone()
    if run is None:
        return None, []
    rows = connection.execute(
        """
        SELECT name, outcome, severity, payload
        FROM checks
        WHERE run_id = %s
        ORDER BY created_at, name
        """,
        (run["id"],),
    ).fetchall()
    checks = [
        Check(item["name"], item["outcome"], item["severity"], item["payload"] or {})
        for item in rows
    ]
    return run["id"], checks


def _current_ids(connection: Any, application_id: uuid.UUID) -> dict[str, str]:
    rows = connection.execute(
        """
        SELECT id, slot
        FROM documents
        WHERE application_id = %s AND is_current
        """,
        (application_id,),
    ).fetchall()
    return {item["slot"]: str(item["id"]) for item in rows}


def _timeline_item(item: dict[str, Any]) -> dict[str, Any]:
    payload = item["payload"] if isinstance(item["payload"], dict) else {}
    actor = "reviewer" if item["event_type"] == "reviewer_action" else "system"
    return {
        "event_type": item["event_type"],
        "actor_type": actor,
        "payload": payload,
        "created_at": item["created_at"].isoformat(),
    }


def _code(payload: Any) -> str | None:
    if not isinstance(payload, dict):
        return None
    code = payload.get("code")
    return code if isinstance(code, str) and code else None
