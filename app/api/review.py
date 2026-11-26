"""Reviewer queue, evidence, and decisions."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.api.deps import get_cases, require_reviewer
from app.copilot.service import Copilot
from app.domain.errors import Unprocessable
from app.domain.states import STATUSES
from app.observability import application_id_var
from app.services.cases import CaseService
from app.services.review import apply_action, case_detail, queue

router = APIRouter(prefix="/api")


class ReviewAction(BaseModel):
    action: str
    note: str = ""
    slots: list[str] = Field(default_factory=list)


class CopilotQuestion(BaseModel):
    application_id: uuid.UUID
    question: str = Field(max_length=500)


@router.get("/review/queue")
def read_queue(
    _reviewer: None = Depends(require_reviewer),
    cases: CaseService = Depends(get_cases),
) -> dict[str, Any]:
    return queue(cases)


@router.get("/review/counts")
def read_counts(
    _reviewer: None = Depends(require_reviewer),
    cases: CaseService = Depends(get_cases),
) -> dict[str, Any]:
    """Status totals and the share of completed runs the router approved. SQL only."""
    with cases.database.transaction() as connection:
        status_rows = connection.execute(
            "SELECT status, count(*) AS n FROM applications GROUP BY status"
        ).fetchall()
        share_row = connection.execute(
            """
            SELECT
                count(*) AS completed,
                count(*) FILTER (WHERE d.action = 'route_approve') AS route_approved
            FROM verification_runs r
            JOIN decisions d ON d.run_id = r.id AND d.actor_type = 'system'
            WHERE r.status = 'completed'
            """
        ).fetchone()
        median_row = connection.execute(
            """
            SELECT percentile_cont(0.5) WITHIN GROUP (
                ORDER BY EXTRACT(EPOCH FROM (finished_at - started_at))
            ) AS median_seconds
            FROM verification_runs
            WHERE status = 'completed' AND finished_at IS NOT NULL AND started_at IS NOT NULL
            """
        ).fetchone()
        override_row = connection.execute(
            """
            SELECT
                count(*) FILTER (WHERE action = 'approve') AS approvals,
                count(*) FILTER (WHERE action = 'approve' AND override) AS overrides
            FROM decisions
            WHERE actor_type = 'reviewer'
            """
        ).fetchone()
        recapture_rows = connection.execute(
            """
            SELECT extracted.slot, count(*) AS n
            FROM checks
            CROSS JOIN LATERAL (
                SELECT CASE
                    WHEN jsonb_typeof(element) = 'object' THEN element ->> 'slot'
                    ELSE element #>> '{}'
                END AS slot
                FROM jsonb_array_elements(
                    CASE
                        WHEN jsonb_typeof(payload -> 'slots') = 'array' THEN payload -> 'slots'
                        ELSE '[]'::jsonb
                    END
                ) AS element
            ) AS extracted
            WHERE outcome = 'recapture' AND extracted.slot IS NOT NULL AND extracted.slot <> ''
            GROUP BY extracted.slot
            """
        ).fetchall()
    by_status = {status: 0 for status in STATUSES}
    for item in status_rows:
        by_status[item["status"]] = int(item["n"])
    completed = int(share_row["completed"]) if share_row else 0
    approved = int(share_row["route_approved"]) if share_row else 0
    share = 0.0 if completed == 0 else approved / completed
    approvals = int(override_row["approvals"]) if override_row else 0
    overrides = int(override_row["overrides"]) if override_row else 0
    median = None if median_row is None or median_row["median_seconds"] is None else float(median_row["median_seconds"])
    return {
        "by_status": by_status,
        "route_approve_share": share,
        "median_run_seconds": median,
        "override_share": 0.0 if approvals == 0 else overrides / approvals,
        "recapture_by_slot": {item["slot"]: int(item["n"]) for item in recapture_rows},
    }


@router.get("/review/applications/{application_id}")
def read_case(
    application_id: uuid.UUID,
    _reviewer: None = Depends(require_reviewer),
    cases: CaseService = Depends(get_cases),
) -> dict[str, Any]:
    application_id_var.set(str(application_id))
    return case_detail(cases, application_id)


@router.post("/review/applications/{application_id}/actions")
def decide_case(
    application_id: uuid.UUID,
    body: ReviewAction,
    _reviewer: None = Depends(require_reviewer),
    cases: CaseService = Depends(get_cases),
) -> dict[str, Any]:
    application_id_var.set(str(application_id))
    return apply_action(cases, application_id, body.action, body.note, body.slots)


@router.get("/review/applications/{application_id}/documents/{document_id}/content")
def read_document(
    application_id: uuid.UUID,
    document_id: uuid.UUID,
    _reviewer: None = Depends(require_reviewer),
    cases: CaseService = Depends(get_cases),
) -> Response:
    application_id_var.set(str(application_id))
    data, mime = cases.read_current_document(application_id, document_id)
    return Response(content=data, media_type=mime)


@router.post("/review/copilot")
def ask_copilot(
    body: CopilotQuestion,
    _reviewer: None = Depends(require_reviewer),
    cases: CaseService = Depends(get_cases),
) -> dict[str, Any]:
    question = body.question.strip()
    if not question:
        raise Unprocessable("Enter a question.")
    application_id_var.set(str(body.application_id))
    return Copilot(cases.settings).ask(cases, body.application_id, question)


@router.delete("/applications/{application_id}", status_code=204)
def delete_application(
    application_id: uuid.UUID,
    _reviewer: None = Depends(require_reviewer),
    cases: CaseService = Depends(get_cases),
) -> Response:
    application_id_var.set(str(application_id))
    cases.delete_application(application_id)
    return Response(status_code=204)
