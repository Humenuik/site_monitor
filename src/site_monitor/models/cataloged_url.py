from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID, uuid4


@dataclass
class CatalogedURL:
    domain_id: UUID
    url: str
    url_type: str
    id: UUID = field(default_factory=uuid4)
    status_code: int | None = None
    content_type: str | None = None
    discovered_at: datetime = field(default_factory=datetime.now)
    last_checked: datetime | None = None
    priority_level: int = 3
    monitor_frequency: int = 86_400
    crawl_depth: int = 0
    source_page: str | None = None
    is_override: bool = False
    last_discovered_at: datetime = field(default_factory=datetime.now)
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
