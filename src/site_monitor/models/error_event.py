from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4


@dataclass
class ErrorEvent:
    """Tracks an error session for a URL.

    An error event is opened when a URL exceeds the failure threshold
    and closed when the URL recovers. If the same URL fails again after
    recovery within the same day, a new event is created with an
    incremented occurrence_today count.
    """

    url_id: UUID
    domain_id: UUID
    url: str
    id: UUID = field(default_factory=uuid4)
    started_at: datetime = field(default_factory=datetime.now)
    resolved_at: datetime | None = None
    status: str = "open"  # open, resolved
    last_status_code: int | None = None
    last_error_details: str | None = None
    consecutive_failures: int = 0
    occurrence_today: int = 1  # nth time this URL errored today
    alerted_at: datetime | None = None
    created_at: datetime = field(default_factory=datetime.now)
