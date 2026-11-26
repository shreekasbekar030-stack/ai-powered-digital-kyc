"""UTC clock used outside tests."""

from datetime import datetime, timezone

from app.ports.clock import Clock


class SystemClock(Clock):
    def now(self) -> datetime:
        return datetime.now(timezone.utc)
