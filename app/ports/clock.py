"""Time source. Tests can replace it. Production uses UTC."""

from datetime import datetime
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime:
        """Timezone-aware UTC timestamp."""
