"""FastAPI entrypoint for the Vercel project rooted at this folder.

The API itself lives in the repository root. This app serves the pages here
and forwards /api calls to that deployment.
"""

from __future__ import annotations

import os
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

UPSTREAM = os.environ.get("KYC_API_ORIGIN", "https://ai-powered-digital-kyc.vercel.app").rstrip("/")
_DROP_HEADERS = {"host", "content-length", "connection", "transfer-encoding"}

app = FastAPI(title="AI-Powered Digital KYC Verification System")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def proxy_api(path: str, request: Request) -> Response:
    url = f"{UPSTREAM}/api/{path}"
    if request.url.query:
        url = f"{url}?{request.url.query}"
    headers = {key: value for key, value in request.headers.items() if key.lower() not in _DROP_HEADERS}
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            upstream = await client.request(request.method, url, headers=headers, content=await request.body())
    except httpx.HTTPError:
        return JSONResponse(
            status_code=502,
            content={"error": {"code": "upstream_unavailable", "message": "The API is unavailable."}},
        )
    response_headers = {
        key: value for key, value in upstream.headers.items() if key.lower() not in _DROP_HEADERS
    }
    return Response(content=upstream.content, status_code=upstream.status_code, headers=response_headers)


app.mount("/", StaticFiles(directory=Path(__file__).resolve().parent, html=True), name="frontend")
