"""HTTP entrypoint for the KYC prototype."""

import logging
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.adapters.face_matcher import default_face_matcher
from app.adapters.groq_extractor import GroqExtractor
from app.adapters.two_frame_liveness import TwoFrameLiveness
from app.adapters.local_store import LocalObjectStore
from app.adapters.supabase_store import SupabaseObjectStore
from app.adapters.postgres import Database
from app.adapters.stubs import AccountOpeningStub, CkycStub, FixturePanVerifier
from app.adapters.system_clock import SystemClock
from app.api.applications import router as applications_router
from app.api.review import router as review_router
from app.domain.errors import AppError
from app.observability import application_id_var
from app.ports.biometrics import FaceMatcher, Liveness
from app.ports.clock import Clock
from app.ports.extractor import DocumentExtractor
from app.ports.object_store import ObjectStore
from app.services.cases import CaseService
from app.settings import get_settings

logger = logging.getLogger("kyc")


class _LogContext(logging.Filter):
    """Give every record the fields the formatter expects."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = getattr(record, "request_id", "-")
        record.application_id = getattr(record, "application_id", None)
        record.event = getattr(record, "event", "log")
        record.latency_ms = getattr(record, "latency_ms", None)
        return True


_STATUS_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "invalid_state",
    422: "validation_error",
    500: "internal_error",
    503: "unavailable",
}


def configure_logging() -> None:
    """Log request_id, application_id, event, and latency. Never log secrets."""
    if any(getattr(handler, "name", None) == "kyc" for handler in logger.handlers):
        return
    handler = logging.StreamHandler()
    handler.name = "kyc"
    handler.addFilter(_LogContext())
    handler.setFormatter(
        logging.Formatter(
            "request_id=%(request_id)s application_id=%(application_id)s "
            "event=%(event)s latency_ms=%(latency_ms)s %(message)s"
        )
    )
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    logger.propagate = False


def _log(
    request_id: str,
    event: str,
    message: str,
    latency_ms: float | None = None,
    application_id: str | None = None,
) -> None:
    logger.info(
        message,
        extra={
            "request_id": request_id,
            "application_id": application_id,
            "event": event,
            "latency_ms": None if latency_ms is None else round(latency_ms, 1),
        },
    )


def error_body(code: str, message: str, details: dict | None = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details or {}}}


class RequestContextMiddleware:
    """Stamp every response with request_id and log the application id for this request."""

    def __init__(self, app: Callable) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = str(uuid.uuid4())
        application_token = application_id_var.set(None)
        started = time.perf_counter()

        async def send_with_request_id(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"request_id", request_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception:
            latency_ms = (time.perf_counter() - started) * 1000
            _log(request_id, "http_request", "unhandled error", latency_ms, application_id_var.get())
            response = JSONResponse(
                status_code=500,
                content=error_body("internal_error", "The request could not be completed."),
            )
            await response(scope, receive, send_with_request_id)
        else:
            latency_ms = (time.perf_counter() - started) * 1000
            _log(
                request_id,
                "http_request",
                f"{scope.get('method', '')} {scope.get('path', '')}",
                latency_ms,
                application_id_var.get(),
            )
        finally:
            application_id_var.reset(application_token)


def build_store(settings: object) -> ObjectStore:
    """Local files, or Supabase Storage when OBJECT_STORE=supabase. The schema stays the same."""
    if getattr(settings, "object_store", "local") == "supabase":
        return SupabaseObjectStore(
            getattr(settings, "supabase_url", ""),
            getattr(settings, "supabase_service_role_key", ""),
        )
    return LocalObjectStore(getattr(settings, "local_store_dir", "") or "./.local-data")


def create_app(
    store: ObjectStore | None = None,
    clock: Clock | None = None,
    extractor: DocumentExtractor | None = None,
    pan_verifier: FixturePanVerifier | None = None,
    ckyc: CkycStub | None = None,
    accounts: AccountOpeningStub | None = None,
    face_matcher: FaceMatcher | None = None,
    liveness: Liveness | None = None,
) -> FastAPI:
    """Build the API. Health does not open a database connection."""
    configure_logging()
    settings = get_settings()
    app = FastAPI(title="AI-Powered Digital KYC Verification System")
    app.state.cases = CaseService(
        Database(settings.database_url),
        store if store is not None else build_store(settings),
        clock or SystemClock(),
        extractor if extractor is not None else GroqExtractor(settings),
        settings,
        pan_verifier if pan_verifier is not None else FixturePanVerifier(),
        ckyc if ckyc is not None else CkycStub(),
        accounts if accounts is not None else AccountOpeningStub(),
        face_matcher if face_matcher is not None else default_face_matcher(settings),
        liveness if liveness is not None else TwoFrameLiveness(settings.liveness_delta),
    )
    app.include_router(applications_router)
    app.include_router(review_router)
    app.add_middleware(RequestContextMiddleware)

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        del request
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(exc.code, exc.message, exc.details),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _STATUS_CODES.get(exc.status_code, "error")
        message = exc.detail if isinstance(exc.detail, str) else "The request could not be completed."
        return JSONResponse(status_code=exc.status_code, content=error_body(code, message))

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        safe_errors = []
        for item in exc.errors():
            safe_errors.append(
                {
                    "type": str(item.get("type", "")),
                    "loc": item.get("loc", ()),
                    "msg": str(item.get("msg", "")),
                }
            )
        return JSONResponse(
            status_code=422,
            content=error_body(
                "validation_error",
                "The request body or query is not valid.",
                {"errors": safe_errors},
            ),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        _log("-", "unhandled_exception", exc.__class__.__name__)
        return JSONResponse(
            status_code=500,
            content=error_body("internal_error", "The request could not be completed."),
        )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    frontend = Path(__file__).resolve().parents[1] / "frontend"
    if frontend.is_dir():
        app.mount("/app", StaticFiles(directory=frontend, html=True), name="frontend")

    return app


app = create_app()
