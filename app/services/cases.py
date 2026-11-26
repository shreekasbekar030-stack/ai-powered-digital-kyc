"""Create a case, store documents, confirm fields, and submit for routing."""

import uuid
from datetime import datetime
from typing import Any

from psycopg.errors import UniqueViolation
from psycopg.types.json import Json

from app.adapters.face_matcher import default_face_matcher
from app.adapters.groq_extractor import GroqExtractor
from app.adapters.postgres import Database
from app.adapters.stubs import AccountOpeningStub, CkycStub, FixturePanVerifier
from app.adapters.two_frame_liveness import TwoFrameLiveness
from app.domain.errors import BadRequest, InvalidState, NotFound, Unavailable, Unprocessable
from app.domain.extraction import SCHEMA_VERSION
from app.domain.files import assert_slot_and_type, sha256_hex, sniff_image
from app.domain.profile import profile_diff, validate_profile
from app.domain.states import assert_upload_allowed, next_status
from app.domain.tokens import (
    access_token_matches,
    hash_access_token,
    new_access_token,
    new_reference_code,
)
from app.pipeline.quality import QualityAssessment, assess_image, collection_status
from app.pipeline.routing import Check, blocking_reasons, reason_payload
from app.ports.biometrics import FaceMatcher, Liveness
from app.ports.clock import Clock
from app.ports.extractor import DocumentExtractor, ExtractionResult, ExtractionTimeout
from app.ports.object_store import ObjectStore
from app.settings import Settings, get_settings

CONSENT_VERSION = "consent.v1"


class CaseService:
    def __init__(
        self,
        database: Database,
        store: ObjectStore,
        clock: Clock,
        extractor: DocumentExtractor | None = None,
        settings: Settings | None = None,
        pan_verifier: FixturePanVerifier | None = None,
        ckyc: CkycStub | None = None,
        accounts: AccountOpeningStub | None = None,
        face_matcher: FaceMatcher | None = None,
        liveness: Liveness | None = None,
    ) -> None:
        self.database = database
        self.store = store
        self.clock = clock
        self.settings = settings or get_settings()
        self.extractor = extractor if extractor is not None else GroqExtractor(self.settings)
        self.pan_verifier = pan_verifier if pan_verifier is not None else FixturePanVerifier()
        self.ckyc = ckyc if ckyc is not None else CkycStub()
        self.accounts = accounts if accounts is not None else AccountOpeningStub()
        self.face_matcher = face_matcher if face_matcher is not None else default_face_matcher(self.settings)
        self.liveness = liveness if liveness is not None else TwoFrameLiveness(self.settings.liveness_delta)

    def create(self, product: str) -> dict[str, str]:
        token = new_access_token()
        token_hash = hash_access_token(token)
        now = self.clock.now()
        for _attempt in range(2):
            reference = new_reference_code()
            application_id = uuid.uuid4()
            try:
                with self.database.transaction() as connection:
                    connection.execute(
                        """
                        INSERT INTO applications (
                            id, reference_code, access_token_hash, product, status,
                            consent_text_version, consent_accepted_at, confirmed_profile,
                            ready_for_account_opening, created_at, updated_at
                        )
                        VALUES (%s, %s, %s, %s, 'draft', NULL, NULL, NULL, false, %s, %s)
                        """,
                        (application_id, reference, token_hash, product, now, now),
                    )
                    self._audit(
                        connection,
                        application_id,
                        "application_created",
                        {"product": product, "reference": reference},
                        now,
                    )
                return {
                    "id": str(application_id),
                    "reference_code": reference,
                    "access_token": token,
                    "status": "draft",
                }
            except UniqueViolation:
                continue
        raise Unavailable("The application could not be created.")

    def authenticate(self, token: str) -> dict[str, Any] | None:
        presented_hash = hash_access_token(token)
        with self.database.transaction() as connection:
            row = connection.execute(
                """
                SELECT id, reference_code, access_token_hash, product, status,
                       consent_text_version, consent_accepted_at, confirmed_profile,
                       ready_for_account_opening, created_at, updated_at
                FROM applications
                WHERE access_token_hash = %s
                """,
                (presented_hash,),
            ).fetchone()
        stored = None if row is None else row["access_token_hash"]
        if not access_token_matches(stored, token):
            return None
        return row

    def accept_consent(self, application_id: uuid.UUID, version: str, accepted: bool) -> dict[str, Any]:
        if accepted is not True:
            raise Unprocessable("Consent must be accepted before the application can continue.")
        if version != CONSENT_VERSION:
            raise Unprocessable("The consent version is not valid.")
        return self._accept_consent_locked(application_id, version)

    def upload(
        self,
        application_id: uuid.UUID,
        slot: str,
        declared_type: str,
        data: bytes,
    ) -> dict[str, Any]:
        assert_slot_and_type(slot, declared_type)
        mime = sniff_image(data)
        assessed = assess_image(
            data,
            mime,
            min_edge=self.settings.min_image_edge,
            min_variance=self.settings.blur_min_variance,
        )
        assessed = _stored_image(assessed, data, mime)
        digest = sha256_hex(assessed.data)
        document_id = uuid.uuid4()
        key = f"applications/{application_id}/{slot}/{document_id}"
        try:
            self.store.put(key, assessed.data, assessed.mime)
        except OSError as exc:
            raise Unavailable("The document could not be stored.") from exc

        try:
            stored = self._insert_document(
                application_id,
                document_id,
                slot,
                declared_type,
                key,
                digest,
                assessed.mime,
                len(assessed.data),
                assessed.as_dict(),
            )
        except Exception:
            self.store.delete(key)
            raise
        if assessed.outcome == "recapture" or slot in {"selfie", "liveness_secondary"}:
            return stored
        parsed, quality = self._extract_document(
            application_id,
            document_id,
            declared_type,
            assessed.data,
            assessed.mime,
        )
        stored["parsed_fields"] = parsed
        stored["quality"] = quality
        return stored

    def get_application(self, application_id: uuid.UUID) -> dict[str, Any]:
        with self.database.transaction() as connection:
            row = self._lock_application(connection, application_id, lock=False)
            documents = self._current_documents(connection, application_id)
            decision = self._latest_decision(connection, application_id)
            reviewer = _latest_reviewer_context(connection, application_id, row["status"])
        return _public_application(row, documents, decision, reviewer)

    def list_extractions(self, application_id: uuid.UUID) -> dict[str, Any]:
        with self.database.transaction() as connection:
            self._lock_application(connection, application_id, lock=False)
            rows = connection.execute(
                """
                SELECT d.id, d.slot, d.declared_type, e.parsed, e.valid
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
        return {
            "documents": [
                {
                    "document_id": str(item["id"]),
                    "slot": item["slot"],
                    "declared_type": item["declared_type"],
                    "valid": bool(item["valid"]) if item["valid"] is not None else False,
                    "parsed": item["parsed"],
                }
                for item in rows
            ]
        }

    def confirm(self, application_id: uuid.UUID, payload: dict[str, Any]) -> dict[str, Any]:
        profile = validate_profile(payload)
        now = self.clock.now()
        with self.database.transaction() as connection:
            row = self._lock_application(connection, application_id, lock=True)
            if row["status"] not in {"collecting", "recapture_required"}:
                raise InvalidState("Fields can be confirmed while documents are still being collected.")
            sources = self._parsed_sources(connection, application_id)
            diff = profile_diff(sources, profile)
            stored = {**profile, "confirmed_at": _iso(now)}
            connection.execute(
                """
                UPDATE applications
                SET confirmed_profile = %s, updated_at = %s
                WHERE id = %s
                """,
                (Json(stored), now, application_id),
            )
            self._audit(connection, application_id, "fields_confirmed", {"diff": diff}, now)
        return {"confirmed_profile": stored, "diff": diff}

    def submit(self, application_id: uuid.UUID) -> dict[str, Any]:
        from app.services.submission import submit_case

        return submit_case(self, application_id)

    def delete_application(self, application_id: uuid.UUID) -> None:
        """Remove the case, its rows, and the stored images. Demo data only."""
        with self.database.transaction() as connection:
            self._lock_application(connection, application_id, lock=True)
            keys = connection.execute(
                "SELECT storage_key FROM documents WHERE application_id = %s",
                (application_id,),
            ).fetchall()
            connection.execute("DELETE FROM applications WHERE id = %s", (application_id,))
        for item in keys:
            try:
                self.store.delete(item["storage_key"])
            except FileNotFoundError:
                continue

    def read_current_document(self, application_id: uuid.UUID, document_id: uuid.UUID) -> tuple[bytes, str]:
        with self.database.transaction() as connection:
            row = connection.execute(
                """
                SELECT storage_key, mime
                FROM documents
                WHERE id = %s AND application_id = %s AND is_current
                """,
                (document_id, application_id),
            ).fetchone()
        if row is None:
            raise NotFound("The document was not found.")
        try:
            data = self.store.get(row["storage_key"])
        except FileNotFoundError as exc:
            raise NotFound("The document was not found.") from exc
        return data, row["mime"]

    def _accept_consent_locked(self, application_id: uuid.UUID, version: str) -> dict[str, Any]:
        now = self.clock.now()
        with self.database.transaction() as connection:
            row = self._lock_application(connection, application_id, lock=True)
            if row["status"] == "collecting" and row["consent_text_version"] == version:
                return {
                    "id": str(application_id),
                    "status": "collecting",
                    "consent_text_version": version,
                    "consent_accepted_at": _iso(row["consent_accepted_at"]),
                }
            if row["status"] != "draft":
                raise InvalidState("Consent cannot be changed after this application has moved on.")
            next_state = next_status(row["status"], "consent")
            connection.execute(
                """
                UPDATE applications
                SET status = %s,
                    consent_text_version = %s,
                    consent_accepted_at = %s,
                    updated_at = %s
                WHERE id = %s
                """,
                (next_state, version, now, now, application_id),
            )
            self._audit(
                connection,
                application_id,
                "consent_accepted",
                {"consent_version": version, "timestamp": _iso(now)},
                now,
            )
            self._audit(
                connection,
                application_id,
                "status_changed",
                {"from": row["status"], "to": next_state},
                now,
            )
        return {
            "id": str(application_id),
            "status": next_state,
            "consent_text_version": version,
            "consent_accepted_at": _iso(now),
        }

    def _insert_document(
        self,
        application_id: uuid.UUID,
        document_id: uuid.UUID,
        slot: str,
        declared_type: str,
        key: str,
        digest: str,
        mime: str,
        byte_size: int,
        quality: dict[str, Any],
    ) -> dict[str, Any]:
        now = self.clock.now()
        for attempt in range(2):
            try:
                with self.database.transaction() as connection:
                    row = self._lock_application(connection, application_id, lock=True)
                    assert_upload_allowed(row["status"])
                    if row["status"] == "collecting":
                        next_status(row["status"], "upload")
                    connection.execute(
                        """
                        UPDATE documents
                        SET is_current = false
                        WHERE application_id = %s AND slot = %s AND is_current
                        """,
                        (application_id, slot),
                    )
                    connection.execute(
                        """
                        INSERT INTO documents (
                            id, application_id, slot, declared_type, storage_key, sha256,
                            mime, byte_size, quality, is_current, created_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, true, %s)
                        """,
                        (
                            document_id,
                            application_id,
                            slot,
                            declared_type,
                            key,
                            digest,
                            mime,
                            byte_size,
                            Json(quality),
                            now,
                        ),
                    )
                    self._audit(
                        connection,
                        application_id,
                        "file_stored",
                        {
                            "slot": slot,
                            "document_id": str(document_id),
                            "sha256": digest,
                            "mime": mime,
                            "byte_size": byte_size,
                        },
                        now,
                    )
                    self._audit(
                        connection,
                        application_id,
                        "quality_assessed",
                        {
                            "slot": slot,
                            "document_id": str(document_id),
                            "outcome": quality["outcome"],
                            "reason": quality["reason"],
                            "long_edge": quality["long_edge"],
                            "blur_variance": quality["blur_variance"],
                        },
                        now,
                    )
                    self._apply_collection_status(connection, application_id, row["status"], now)
                return {
                    "document_id": str(document_id),
                    "slot": slot,
                    "declared_type": declared_type,
                    "sha256": digest,
                    "mime": mime,
                    "byte_size": byte_size,
                    "quality": quality,
                    "parsed_fields": None,
                }
            except UniqueViolation:
                if attempt == 0:
                    continue
                raise Unavailable("The document could not be stored.") from None
        raise Unavailable("The document could not be stored.")

    def _lock_application(self, connection: Any, application_id: uuid.UUID, lock: bool) -> dict[str, Any]:
        query = """
            SELECT id, reference_code, product, status, consent_text_version,
                   consent_accepted_at, confirmed_profile, ready_for_account_opening,
                   created_at, updated_at
            FROM applications
            WHERE id = %s
        """
        if lock:
            query += " FOR UPDATE"
        row = connection.execute(query, (application_id,)).fetchone()
        if row is None:
            raise NotFound("The application was not found.")
        return row

    def _current_documents(self, connection: Any, application_id: uuid.UUID) -> list[dict[str, Any]]:
        return list(
            connection.execute(
                """
                SELECT id, slot, declared_type, mime, byte_size, quality
                FROM documents
                WHERE application_id = %s AND is_current
                ORDER BY created_at
                """,
                (application_id,),
            ).fetchall()
        )

    def _latest_decision(self, connection: Any, application_id: uuid.UUID) -> dict[str, Any]:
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
            return {"latest_run_id": None, "latest_route": None, "reasons": [], "checks": []}
        decision = connection.execute(
            """
            SELECT action
            FROM decisions
            WHERE run_id = %s AND actor_type = 'system'
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (run["id"],),
        ).fetchone()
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
        return {
            "latest_run_id": str(run["id"]),
            "latest_route": None if decision is None else decision["action"],
            "reasons": [reason_payload(item) for item in blocking_reasons(checks)],
            "checks": [reason_payload(item) for item in checks],
        }

    def _audit(
        self,
        connection: Any,
        application_id: uuid.UUID,
        event_type: str,
        payload: dict[str, Any],
        created_at: datetime,
        run_id: uuid.UUID | None = None,
    ) -> None:
        connection.execute(
            """
            INSERT INTO audit_events (id, application_id, run_id, event_type, payload, created_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (uuid.uuid4(), application_id, run_id, event_type, Json(payload), created_at),
        )

    def _apply_collection_status(
        self,
        connection: Any,
        application_id: uuid.UUID,
        current: str,
        now: datetime,
    ) -> None:
        rows = connection.execute(
            """
            SELECT quality
            FROM documents
            WHERE application_id = %s AND is_current
            """,
            (application_id,),
        ).fetchall()
        outcomes = [_quality_outcome(item["quality"]) for item in rows]
        updated = collection_status(current, outcomes)
        if updated == current:
            return
        connection.execute(
            "UPDATE applications SET status = %s, updated_at = %s WHERE id = %s",
            (updated, now, application_id),
        )
        self._audit(
            connection,
            application_id,
            "status_changed",
            {"from": current, "to": updated},
            now,
        )

    def _extract_document(
        self,
        application_id: uuid.UUID,
        document_id: uuid.UUID,
        declared_type: str,
        data: bytes,
        mime: str,
    ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        try:
            result = self.extractor.extract(data, declared_type, mime)
        except ExtractionTimeout:
            self._save_extraction(application_id, document_id, _failed_extraction(self.settings.vision_model))
            raise Unavailable("The document could not be read in time.") from None
        self._save_extraction(application_id, document_id, result)
        if result.parsed.get("unreadable"):
            return result.parsed, self._mark_unreadable(application_id, document_id)
        return result.parsed, self._quality_of(application_id, document_id)

    def _save_extraction(
        self,
        application_id: uuid.UUID,
        document_id: uuid.UUID,
        result: ExtractionResult,
    ) -> None:
        now = self.clock.now()
        with self.database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO extractions (
                    id, application_id, document_id, schema_version, prompt_version,
                    model_name, raw_response, parsed, valid, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    uuid.uuid4(),
                    application_id,
                    document_id,
                    SCHEMA_VERSION,
                    result.prompt_version,
                    result.model_name,
                    Json(result.raw_response),
                    Json(result.parsed),
                    result.valid,
                    now,
                ),
            )

    def _mark_unreadable(self, application_id: uuid.UUID, document_id: uuid.UUID) -> dict[str, Any]:
        now = self.clock.now()
        with self.database.transaction() as connection:
            row = self._lock_application(connection, application_id, lock=True)
            current = connection.execute(
                "SELECT quality FROM documents WHERE id = %s",
                (document_id,),
            ).fetchone()
            quality = dict(current["quality"] or {}) if current else {}
            quality.update({"outcome": "recapture", "severity": "normal", "reason": "unreadable"})
            connection.execute(
                "UPDATE documents SET quality = %s WHERE id = %s",
                (Json(quality), document_id),
            )
            self._apply_collection_status(connection, application_id, row["status"], now)
        return quality

    def _quality_of(self, application_id: uuid.UUID, document_id: uuid.UUID) -> dict[str, Any]:
        with self.database.transaction() as connection:
            row = connection.execute(
                "SELECT quality FROM documents WHERE id = %s AND application_id = %s",
                (document_id, application_id),
            ).fetchone()
        if row is None or row["quality"] is None:
            return {}
        return row["quality"]

    def _parsed_sources(self, connection: Any, application_id: uuid.UUID) -> dict[str, Any]:
        rows = connection.execute(
            """
            SELECT d.slot, e.parsed, e.valid
            FROM documents d
            LEFT JOIN LATERAL (
                SELECT parsed, valid
                FROM extractions
                WHERE document_id = d.id
                ORDER BY created_at DESC
                LIMIT 1
            ) e ON true
            WHERE d.application_id = %s AND d.is_current AND d.slot IN ('pan', 'ovd')
            """,
            (application_id,),
        ).fetchall()
        sources: dict[str, Any] = {}
        for item in rows:
            if item["valid"] and isinstance(item["parsed"], dict):
                sources[item["slot"]] = item["parsed"]
        return sources


def _iso(value: datetime) -> str:
    return value.isoformat()


def _latest_reviewer_context(connection: Any, application_id: uuid.UUID, status: str) -> dict[str, Any]:
    """Applicant-visible note and slots. Approve notes stay on the reviewer record."""
    if status not in {"declined", "recapture_required"}:
        return {"reviewer_note": None, "recapture_slots": []}
    decision = connection.execute(
        """
        SELECT action, note
        FROM decisions
        WHERE application_id = %s AND actor_type = 'reviewer'
        ORDER BY created_at DESC, ctid DESC
        LIMIT 1
        """,
        (application_id,),
    ).fetchone()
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
    payload = event["payload"] if event and isinstance(event["payload"], dict) else {}
    slots = payload.get("slots") if isinstance(payload.get("slots"), list) else []
    note = None
    if decision and decision["action"] in {"decline", "request_recapture"}:
        note = decision["note"]
    return {
        "reviewer_note": note,
        "recapture_slots": [slot for slot in slots if isinstance(slot, str)] if status == "recapture_required" else [],
    }


def _public_application(
    row: dict[str, Any],
    documents: list[dict[str, Any]],
    decision: dict[str, Any],
    reviewer: dict[str, Any] | None = None,
) -> dict[str, Any]:
    context = reviewer or {"reviewer_note": None, "recapture_slots": []}
    return {
        "id": str(row["id"]),
        "reference_code": row["reference_code"],
        "product": row["product"],
        "status": row["status"],
        "ready_for_account_opening": bool(row["ready_for_account_opening"]),
        "confirmed_profile": row["confirmed_profile"],
        "current_documents": [
            {
                "document_id": str(item["id"]),
                "slot": item["slot"],
                "declared_type": item["declared_type"],
                "mime": item["mime"],
                "byte_size": item["byte_size"],
                "quality": item["quality"],
            }
            for item in documents
        ],
        "latest_run_id": decision["latest_run_id"],
        "latest_route": decision["latest_route"],
        "reasons": decision["reasons"],
        "checks": decision["checks"],
        "reviewer_note": context["reviewer_note"],
        "recapture_slots": context["recapture_slots"],
    }


def _stored_image(assessed: QualityAssessment, original: bytes, mime: str) -> QualityAssessment:
    try:
        stored_mime = sniff_image(assessed.data)
    except BadRequest:
        return QualityAssessment(
            assessed.outcome,
            assessed.severity,
            assessed.reason,
            assessed.long_edge,
            assessed.blur_variance,
            original,
            mime,
        )
    if stored_mime == assessed.mime and assessed.data is original:
        return assessed
    return QualityAssessment(
        assessed.outcome,
        assessed.severity,
        assessed.reason,
        assessed.long_edge,
        assessed.blur_variance,
        assessed.data,
        stored_mime,
    )


def _quality_outcome(quality: dict[str, Any] | None) -> str:
    if not quality:
        return "unavailable"
    outcome = quality.get("outcome")
    return outcome if isinstance(outcome, str) else "unavailable"


def _failed_extraction(model_name: str) -> ExtractionResult:
    from app.domain.extraction import empty_extraction
    from app.pipeline.prompt import PROMPT_VERSION

    return ExtractionResult(
        False,
        empty_extraction(),
        {"text": ""},
        model_name or "qwen/qwen3.8-27b",
        PROMPT_VERSION,
    )
