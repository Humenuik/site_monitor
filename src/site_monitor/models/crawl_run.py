from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4


@dataclass
class CrawlRun:
    domain_id: UUID
    id: UUID = field(default_factory=uuid4)
    started_at: datetime = field(default_factory=datetime.now)
    completed_at: datetime | None = None
    urls_discovered: int = 0
    urls_new: int = 0
    urls_known: int = 0
    errors_count: int = 0
    status: str = "running"
