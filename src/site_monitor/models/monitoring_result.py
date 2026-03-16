from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID


@dataclass
class MonitoringResult:
    url_id: UUID
    id: int | None = None
    checked_at: datetime = field(default_factory=datetime.now)
    status_code: int | None = None
    response_time_ms: int | None = None
    error_details: str | None = None
    check_type: str = "HEAD"
    retry_count: int = 0
