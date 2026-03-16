from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4


@dataclass
class Domain:
    name: str
    id: UUID = field(default_factory=uuid4)
    registered_at: datetime = field(default_factory=datetime.now)
    crawl_interval_sec: int = 604_800
    last_crawl_at: datetime | None = None
    is_active: bool = True
    max_concurrency: int = 10
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
