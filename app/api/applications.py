"""Applicant routes for the case shell."""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel

from app.api.deps import get_cases, require_applicant
from app.domain.errors import BadRequest, Unprocessable
from app.domain.files import MAX_BYTES
from app.observability import application_id_var
from app.services.cases import CaseService

router = APIRouter(prefix="/api")


class CreateApplication(BaseModel):
    product: str


class ConsentRequest(BaseModel):
    consent_version: str
    accepted: bool


class ConfirmationRequest(BaseModel):
    full_name: str
    date_of_birth: str
    gender: str = ""
    pan: str
    ovd_type: str
    ovd_number: str
    address: str = ""


@router.post("/applications", status_code=201)
def create_application(body: CreateApplication, cases: CaseService = Depends(get_cases)) -> dict[str, str]:
    if body.product != "savings":
        raise Unprocessable("The only product in this prototype is a savings account.")
    created = cases.create(body.product)
    application_id_var.set(created["id"])
    return created


@router.post("/applications/{application_id}/consent")
def accept_consent(
    application_id: uuid.UUID,
    body: ConsentRequest,
    _applicant: dict[str, Any] = Depends(require_applicant),
    cases: CaseService = Depends(get_cases),
) -> dict[str, Any]:
    return cases.accept_consent(application_id, body.consent_version, body.accepted)


@router.get("/applications/{application_id}")
def read_application(
    application_id: uuid.UUID,
    _applicant: dict[str, Any] = Depends(require_applicant),
    cases: CaseService = Depends(get_cases),
) -> dict[str, Any]:
    return cases.get_application(application_id)


@router.post("/applications/{application_id}/documents", status_code=201)
async def upload_document(
    application_id: uuid.UUID,
    request: Request,
    _applicant: dict[str, Any] = Depends(require_applicant),
    cases: CaseService = Depends(get_cases),
) -> dict[str, Any]:
    form = await request.form()
    slots = form.getlist("slot")
    declared_types = form.getlist("declared_type")
    files = form.getlist("file")
    if len(files) != 1 or len(slots) != 1 or len(declared_types) != 1:
        raise BadRequest("Upload one file with one slot and one document type.")
    slot = slots[0]
    declared_type = declared_types[0]
    if not isinstance(slot, str) or not isinstance(declared_type, str):
        raise BadRequest("The document slot and type are required.")
    data = await _read_limited(files[0])
    return cases.upload(application_id, slot, declared_type, data)


@router.get("/applications/{application_id}/extractions")
def read_extractions(
    application_id: uuid.UUID,
    _applicant: dict[str, Any] = Depends(require_applicant),
    cases: CaseService = Depends(get_cases),
) -> dict[str, Any]:
    return cases.list_extractions(application_id)


@router.put("/applications/{application_id}/confirmation")
def confirm_fields(
    application_id: uuid.UUID,
    body: ConfirmationRequest,
    _applicant: dict[str, Any] = Depends(require_applicant),
    cases: CaseService = Depends(get_cases),
) -> dict[str, Any]:
    return cases.confirm(application_id, body.model_dump())


@router.post("/applications/{application_id}/biometrics")
async def upload_biometrics(
    application_id: uuid.UUID,
    request: Request,
    _applicant: dict[str, Any] = Depends(require_applicant),
    cases: CaseService = Depends(get_cases),
) -> dict[str, Any]:
    form = await request.form()
    selfie = form.get("selfie")
    secondary = form.get("liveness_secondary")
    if not hasattr(selfie, "read") or not hasattr(secondary, "read"):
        raise BadRequest("Upload a straight selfie and a second frame.")
    return {
        "selfie": cases.upload(application_id, "selfie", "selfie", await _read_limited(selfie)),
        "liveness_secondary": cases.upload(
            application_id,
            "liveness_secondary",
            "liveness_secondary",
            await _read_limited(secondary),
        ),
    }


@router.post("/applications/{application_id}/submit")
def submit_application(
    application_id: uuid.UUID,
    _applicant: dict[str, Any] = Depends(require_applicant),
    cases: CaseService = Depends(get_cases),
) -> dict[str, Any]:
    return cases.submit(application_id)


@router.get("/applications/{application_id}/documents/{document_id}/content")
def read_document_content(
    application_id: uuid.UUID,
    document_id: uuid.UUID,
    _applicant: dict[str, Any] = Depends(require_applicant),
    cases: CaseService = Depends(get_cases),
) -> Response:
    data, mime = cases.read_current_document(application_id, document_id)
    return Response(content=data, media_type=mime)


async def _read_limited(upload: Any) -> bytes:
    chunks: list[bytes] = []
    remaining = MAX_BYTES + 1
    while remaining > 0:
        chunk = await upload.read(1024 * 1024)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)
