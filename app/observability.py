"""Request-scoped values for logs. Tokens are never stored here."""

from contextvars import ContextVar

application_id_var: ContextVar[str | None] = ContextVar("application_id", default=None)
