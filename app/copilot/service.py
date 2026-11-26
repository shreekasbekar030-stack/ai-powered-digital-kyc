"""Ask the policy notes about one case. This object cannot decide the case."""

import uuid
from typing import Any

from app.copilot.graph import live_complete, run_graph
from app.settings import Settings


class Copilot:
    """Retrieve a note and record the question. It has no approve, decline, or recapture method."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def ask(self, cases: Any, application_id: uuid.UUID, question: str) -> dict[str, Any]:
        now = cases.clock.now()
        with cases.database.transaction() as connection:
            cases._lock_application(connection, application_id, lock=False)
            result = run_graph(
                question,
                self.settings,
                connection,
                complete=lambda text, chunks, attempt: live_complete(text, chunks, attempt, self.settings),
            )
            cases._audit(
                connection,
                application_id,
                "copilot_asked",
                {
                    "covered": bool(result.citations),
                    "citations": list(result.citations),
                },
                now,
            )
        return {"answer": result.answer, "citations": list(result.citations)}
