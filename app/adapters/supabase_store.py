"""Supabase Storage adapter. The service role stays on the API host."""

import httpx


class SupabaseObjectStore:
    """Private bucket `kyc-documents`. Missing credentials fail on the first write."""

    def __init__(
        self,
        base_url: str,
        service_role_key: str,
        bucket: str = "kyc-documents",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = (base_url or "").rstrip("/")
        self.service_role_key = service_role_key or ""
        self.bucket = bucket
        self._transport = transport

    def put(self, key: str, data: bytes, mime: str) -> None:
        response = self._request(
            "POST",
            key,
            content=data,
            headers={"Content-Type": mime or "application/octet-stream", "x-upsert": "true"},
        )
        if response.status_code >= 400:
            raise OSError("The document could not be stored.")

    def get(self, key: str) -> bytes:
        response = self._request("GET", key)
        if response.status_code == 404:
            raise FileNotFoundError(key)
        if response.status_code >= 400:
            raise OSError("The document could not be read.")
        return response.content

    def delete(self, key: str) -> None:
        response = self._request("DELETE", key)
        if response.status_code in {200, 204, 404}:
            return
        raise OSError("The document could not be removed.")

    def _request(self, method: str, key: str, **kwargs: object) -> httpx.Response:
        if not self.base_url or not self.service_role_key:
            raise OSError("Supabase storage is not configured.")
        url = f"{self.base_url}/storage/v1/object/{self.bucket}/{key}"
        headers = {
            "Authorization": f"Bearer {self.service_role_key}",
            "apikey": self.service_role_key,
        }
        extra = kwargs.pop("headers", {})
        if isinstance(extra, dict):
            headers.update(extra)
        with httpx.Client(transport=self._transport, timeout=20) as client:
            return client.request(method, url, headers=headers, **kwargs)
