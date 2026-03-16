from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID


@dataclass
class MonitoringSchedule:
    url_id: UUID
    next_check_at: datetime = field(default_factory=datetime.now)
    retry_count: int = 0
    last_error: str | None = None
