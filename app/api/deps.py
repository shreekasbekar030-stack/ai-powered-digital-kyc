"""Applicant and reviewer credentials. A token for one role cannot use the other."""

import hmac
import uuid
from typing import Annotated, Any

from fastapi import Depends, Header, Request

from app.domain.errors import Forbidden, Unauthorized
from app.observability import application_id_var
from app.services.cases import CaseService


def get_cases(request: Request) -> CaseService:
    return request.app.state.cases


def require_applicant(
    application_id: uuid.UUID,
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
    cases: CaseService = Depends(get_cases),
) -> dict[str, Any]:
    del request
    token = _bearer_token(authorization)
    record = cases.authenticate(token)
    if record is None:
        raise Unauthorized("The access token is not valid.")
    if record["id"] != application_id:
        raise Forbidden("This token does not grant access to that application.")
    application_id_var.set(str(record["id"]))
    return record


def require_reviewer(
    authorization: Annotated[str | None, Header()] = None,
    x_reviewer_key: Annotated[str | None, Header()] = None,
    cases: CaseService = Depends(get_cases),
) -> None:
    """Accept only the configured reviewer key. An applicant bearer token is the wrong role."""
    expected = (cases.settings.reviewer_api_key or "").strip()
    provided = (x_reviewer_key or "").strip()
    if expected and provided and _same_secret(expected, provided):
        return
    if authorization and authorization.lower().startswith("bearer "):
        raise Forbidden("A reviewer key is required for this route.")
    raise Unauthorized("A reviewer key is required.")


def _same_secret(expected: str, provided: str) -> bool:
    if len(expected) != len(provided):
        return False
    return hmac.compare_digest(expected, provided)


def _bearer_token(authorization: str | None) -> str:
    if not authorization:
        raise Unauthorized("A bearer token is required.")
    scheme, separator, token = authorization.partition(" ")
    if separator != " " or scheme.lower() != "bearer" or not token.strip():
        raise Unauthorized("A bearer token is required.")
    return token.strip()
