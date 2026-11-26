"""Submit one case. The write is the only place a route becomes a status."""

import uuid
from datetime import datetime
from typing import Any

from psycopg.types.json import Json

from app.domain.errors import InvalidState, Unprocessable
from app.domain.states import next_status
from app.pipeline.biometrics import assess_biometrics
from app.pipeline.checks import build_checks
from app.pipeline.prompt import PROMPT_VERSION
from app.pipeline.routing import Check, Route, blocking_reasons, reason_payload, route_case


def submit_case(cases: Any, application_id: uuid.UUID) -> dict[str, Any]:
    now = cases.clock.now()
    with cases.database.transaction() as connection:
        row = cases._lock_application(connection, application_id, lock=True)
        if row["status"] == "approved":
            raise InvalidState("This application is already approved.", {"status": "approved"})
        if row["status"] in {"in_review", "processing"}:
            return _view(connection, cases, row)
        if row["status"] not in {"collecting", "verification_unavailable"}:
            if row["status"] == "recapture_required":
                raise InvalidState("Replace the image that failed the quality check before submitting.")
            raise InvalidState("Submit is only available while the application is collecting documents.")
        documents = _documents(connection, application_id)
        if row["status"] == "collecting":
            pending = _unreplaced_recapture_slots(connection, application_id, documents)
            if pending:
                raise InvalidState(
                    "Replace the requested document before submitting.",
                    {"slots": pending},
                )
        profile = _object(row["confirmed_profile"])
        missing = _missing(documents, profile)
        if missing:
            raise Unprocessable(
                "A PAN, an identity document, a straight selfie, a second frame, and confirmed fields are required.",
                {"missing": missing},
            )
        extractions = _extractions(connection, application_id, [item["id"] for item in documents])
        cases.ckyc.lookup(profile["pan"])
        try:
            images = _images(cases, documents)
            biometric = assess_biometrics(
                documents=documents,
                extractions=extractions,
                images=images,
                liveness=cases.liveness,
                matcher=cases.face_matcher,
            )
            checks = build_checks(
                documents=documents,
                extractions=extractions,
                profile=profile,
                pan_status=cases.pan_verifier.verify(profile["pan"]),
                today=now.date(),
                name_agree=cases.settings.name_agree,
                name_review_floor=cases.settings.name_review_floor,
            )
            checks.extend(biometric)
            route = route_case(checks)
        except Exception as exc:
            if isinstance(exc, (InvalidState, Unprocessable)):
                raise
            _write_failure(cases, connection, row, now)
            return _view(connection, cases, {**row, "status": "verification_unavailable"})
        _write_success(cases, connection, row, route, now)
        return _view(connection, cases, {**row, "status": route.status})


def _missing(documents: list[dict[str, Any]], profile: dict[str, Any] | None) -> list[str]:
    slots = {item["slot"] for item in documents}
    missing = []
    if "pan" not in slots:
        missing.append("pan")
    if "ovd" not in slots:
        missing.append("ovd")
    if "selfie" not in slots:
        missing.append("selfie")
    if "liveness_secondary" not in slots:
        missing.append("liveness_secondary")
    if not profile:
        missing.append("confirmed_profile")
    return missing


def _write_success(cases: Any, connection: Any, row: dict[str, Any], route: Route, now: datetime) -> None:
    processing = next_status(row["status"], "submit")
    final = next_status(processing, route.action)
    ready = final == "approved"
    run_id = uuid.uuid4()
    snapshot = _snapshot(cases)
    connection.execute(
        """
        INSERT INTO verification_runs (
            id, application_id, status, threshold_snapshot, started_at, finished_at
        )
        VALUES (%s, %s, 'completed', %s, %s, %s)
        """,
        (run_id, row["id"], Json(snapshot), now, now),
    )
    _insert_checks(connection, row["id"], run_id, route.checks, now)
    connection.execute(
        """
        UPDATE applications
        SET status = %s, updated_at = %s, ready_for_account_opening = %s
        WHERE id = %s
        """,
        (final, now, ready, row["id"]),
    )
    if ready:
        cases.accounts.mark_ready(row["id"])
        cases._audit(
            connection,
            row["id"],
            "account_opening_marked",
            {"ready_for_account_opening": True},
            now,
            run_id,
        )
    connection.execute(
        """
        INSERT INTO decisions (
            id, application_id, run_id, actor_type, action, note, override, created_at
        )
        VALUES (%s, %s, %s, 'system', %s, %s, false, %s)
        """,
        (uuid.uuid4(), row["id"], run_id, route.action, "System route", now),
    )
    cases._audit(connection, row["id"], "run_started", {"run_id": str(run_id)}, now, run_id)
    cases._audit(
        connection,
        row["id"],
        "routed",
        {"action": route.action, "status": final},
        now,
        run_id,
    )
    cases._audit(
        connection,
        row["id"],
        "status_changed",
        {"from": row["status"], "to": final},
        now,
        run_id,
    )
    cases._audit(connection, row["id"], "run_finished", {"run_id": str(run_id), "run_status": "completed"}, now, run_id)


def _write_failure(cases: Any, connection: Any, row: dict[str, Any], now: datetime) -> None:
    processing = next_status(row["status"], "submit")
    final = next_status(processing, "run_failed")
    run_id = uuid.uuid4()
    connection.execute(
        """
        INSERT INTO verification_runs (
            id, application_id, status, threshold_snapshot, started_at, finished_at
        )
        VALUES (%s, %s, 'failed', %s, %s, %s)
        """,
        (run_id, row["id"], Json(_snapshot(cases)), now, now),
    )
    connection.execute(
        """
        UPDATE applications
        SET status = %s, updated_at = %s, ready_for_account_opening = false
        WHERE id = %s
        """,
        (final, now, row["id"]),
    )
    cases._audit(connection, row["id"], "run_started", {"run_id": str(run_id)}, now, run_id)
    cases._audit(connection, row["id"], "status_changed", {"from": row["status"], "to": final}, now, run_id)
    cases._audit(connection, row["id"], "run_finished", {"run_id": str(run_id), "run_status": "failed"}, now, run_id)


def _insert_checks(
    connection: Any,
    application_id: uuid.UUID,
    run_id: uuid.UUID,
    checks: tuple[Check, ...],
    now: datetime,
) -> None:
    for item in checks:
        connection.execute(
            """
            INSERT INTO checks (id, run_id, application_id, name, outcome, severity, payload, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (uuid.uuid4(), run_id, application_id, item.name, item.outcome, item.severity, Json(item.payload), now),
        )


def _documents(connection: Any, application_id: uuid.UUID) -> list[dict[str, Any]]:
    return list(
        connection.execute(
            """
            SELECT id, slot, declared_type, quality, storage_key, sha256
            FROM documents
            WHERE application_id = %s AND is_current
            ORDER BY created_at
            """,
            (application_id,),
        ).fetchall()
    )


def _unreplaced_recapture_slots(
    connection: Any,
    application_id: uuid.UUID,
    documents: list[dict[str, Any]],
) -> list[str]:
    """A reviewer recapture stays open until each named slot has a new document."""
    event = connection.execute(
        """
        SELECT payload
        FROM audit_events
        WHERE application_id = %s AND event_type = 'reviewer_action'
        ORDER BY created_at DESC, ctid DESC
        LIMIT 1
        """,
        (application_id,),
    ).fetchone()
    if event is None:
        return []
    payload = _object(event["payload"]) or {}
    if payload.get("action") != "request_recapture":
        return []
    recorded = payload.get("document_ids") if isinstance(payload.get("document_ids"), dict) else {}
    current = {item["slot"]: str(item["id"]) for item in documents}
    pending = []
    for slot in payload.get("slots") or []:
        if not isinstance(slot, str):
            continue
        if current.get(slot) == recorded.get(slot) or slot not in current:
            pending.append(slot)
    return pending


def _images(cases: Any, documents: list[dict[str, Any]]) -> dict[str, bytes]:
    found: dict[str, bytes] = {}
    for item in documents:
        try:
            found[item["slot"]] = cases.store.get(item["storage_key"])
        except FileNotFoundError:
            found[item["slot"]] = b""
    return found


def _extractions(connection: Any, application_id: uuid.UUID, document_ids: list[Any]) -> dict[Any, dict[str, Any]]:
    if not document_ids:
        return {}
    rows = connection.execute(
        """
        SELECT DISTINCT ON (document_id) document_id, parsed, valid
        FROM extractions
        WHERE application_id = %s AND document_id = ANY(%s)
        ORDER BY document_id, created_at DESC
        """,
        (application_id, document_ids),
    ).fetchall()
    return {row["document_id"]: {"parsed": _object(row["parsed"]) or {}, "valid": row["valid"]} for row in rows}


def _view(connection: Any, cases: Any, row: dict[str, Any]) -> dict[str, Any]:
    decision = cases._latest_decision(connection, row["id"])
    return {
        "id": str(row["id"]),
        "reference_code": row["reference_code"],
        "status": row["status"],
        "run_id": decision["latest_run_id"],
        "latest_route": decision["latest_route"],
        "reasons": decision["reasons"],
        "checks": decision["checks"],
    }


def _snapshot(cases: Any) -> dict[str, Any]:
    settings = cases.settings
    return {
        "name_agree": settings.name_agree,
        "name_review_floor": settings.name_review_floor,
        "face_strong": settings.face_strong,
        "face_weak": settings.face_weak,
        "min_image_edge": settings.min_image_edge,
        "blur_min_variance": settings.blur_min_variance,
        "prompt_version": PROMPT_VERSION,
        "vision_model": settings.vision_model,
        "auto_approve": True,
    }


def _object(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, str):
        import json

        loaded = json.loads(value)
        return loaded if isinstance(loaded, dict) else None
    return value if isinstance(value, dict) else None
