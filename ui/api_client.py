"""Server-side client for the applicant page. The browser does not hold the service key."""

import os
from pathlib import Path
from typing import Any

import httpx

PUBLIC_API_BASE_URL = "https://ai-powered-digital-kyc-production.up.railway.app"


def default_api_base() -> str:
    """Use API_BASE_URL when it is set. Community Cloud has no local API."""
    configured = os.environ.get("API_BASE_URL", "").strip()
    if configured:
        return configured
    if Path("/mount/src").is_dir():
        return PUBLIC_API_BASE_URL
    return "http://127.0.0.1:8000"


API_BASE_URL = default_api_base()


class ApiError(Exception):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


class ApiClient:
    def __init__(self, base_url: str = API_BASE_URL) -> None:
        self.base_url = base_url.rstrip("/")

    def create_application(self) -> dict[str, Any]:
        return self._json("POST", "/api/applications", json={"product": "savings"})

    def accept_consent(self, application_id: str, token: str) -> dict[str, Any]:
        return self._json(
            "POST",
            f"/api/applications/{application_id}/consent",
            token=token,
            json={"consent_version": "consent.v1", "accepted": True},
        )

    def get_application(self, application_id: str, token: str) -> dict[str, Any]:
        return self._json("GET", f"/api/applications/{application_id}", token=token)

    def upload_document(
        self,
        application_id: str,
        token: str,
        slot: str,
        declared_type: str,
        filename: str,
        data: bytes,
        mime: str,
    ) -> dict[str, Any]:
        return self._json(
            "POST",
            f"/api/applications/{application_id}/documents",
            token=token,
            data={"slot": slot, "declared_type": declared_type},
            files={"file": (filename, data, mime)},
        )

    def get_extractions(self, application_id: str, token: str) -> dict[str, Any]:
        return self._json("GET", f"/api/applications/{application_id}/extractions", token=token)

    def confirm(self, application_id: str, token: str, profile: dict[str, Any]) -> dict[str, Any]:
        return self._json(
            "PUT",
            f"/api/applications/{application_id}/confirmation",
            token=token,
            json=profile,
        )

    def submit(self, application_id: str, token: str) -> dict[str, Any]:
        return self._json("POST", f"/api/applications/{application_id}/submit", token=token)

    def review_counts(self, key: str) -> dict[str, Any]:
        return self._json("GET", "/api/review/counts", reviewer_key=key)

    def review_queue(self, key: str) -> dict[str, Any]:
        return self._json("GET", "/api/review/queue", reviewer_key=key)

    def review_case(self, application_id: str, key: str) -> dict[str, Any]:
        return self._json("GET", f"/api/review/applications/{application_id}", reviewer_key=key)

    def review_action(
        self,
        application_id: str,
        key: str,
        action: str,
        note: str,
        slots: list[str] | None = None,
    ) -> dict[str, Any]:
        return self._json(
            "POST",
            f"/api/review/applications/{application_id}/actions",
            reviewer_key=key,
            json={"action": action, "note": note, "slots": slots or []},
        )

    def review_document(self, application_id: str, document_id: str, key: str) -> bytes:
        response = self._request(
            "GET",
            f"/api/review/applications/{application_id}/documents/{document_id}/content",
            reviewer_key=key,
        )
        return response.content

    def ask_copilot(self, application_id: str, key: str, question: str) -> dict[str, Any]:
        return self._json(
            "POST",
            "/api/review/copilot",
            reviewer_key=key,
            json={"application_id": application_id, "question": question},
        )

    def delete_application(self, application_id: str, key: str) -> None:
        self._request("DELETE", f"/api/applications/{application_id}", reviewer_key=key)

    def _json(
        self,
        method: str,
        path: str,
        token: str | None = None,
        reviewer_key: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        response = self._request(method, path, token=token, reviewer_key=reviewer_key, **kwargs)
        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    def _request(
        self,
        method: str,
        path: str,
        token: str | None = None,
        reviewer_key: str | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if reviewer_key:
            headers["X-Reviewer-Key"] = reviewer_key
        try:
            response = httpx.request(method, f"{self.base_url}{path}", headers=headers, timeout=45, **kwargs)
        except httpx.HTTPError as exc:
            raise ApiError("The API is unavailable.") from exc
        if response.status_code >= 400:
            message = "The request could not be completed."
            try:
                message = response.json()["error"]["message"]
            except (ValueError, KeyError, TypeError):
                pass
            raise ApiError(message)
        return response
