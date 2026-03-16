from __future__ import annotations

from uuid import UUID

import asyncpg

from site_monitor.models import Domain


class DomainRepository:
    def __init__(self, conn: asyncpg.Connection) -> None:
        self._conn = conn

    async def create(self, domain: Domain) -> Domain:
        row = await self._conn.fetchrow(
            """
            INSERT INTO domains (id, name, crawl_interval_sec, max_concurrency)
            VALUES ($1, $2, $3, $4)
            RETURNING *
            """,
            domain.id,
            domain.name,
            domain.crawl_interval_sec,
            domain.max_concurrency,
        )
        return self._row_to_domain(row)

    async def get_by_name(self, name: str) -> Domain | None:
        row = await self._conn.fetchrow(
            "SELECT * FROM domains WHERE name = $1", name
        )
        return self._row_to_domain(row) if row else None

    async def get_by_id(self, domain_id: UUID) -> Domain | None:
        row = await self._conn.fetchrow(
            "SELECT * FROM domains WHERE id = $1", domain_id
        )
        return self._row_to_domain(row) if row else None

    async def list_all(self) -> list[Domain]:
        rows = await self._conn.fetch("SELECT * FROM domains ORDER BY name")
        return [self._row_to_domain(r) for r in rows]

    async def list_active(self) -> list[Domain]:
        rows = await self._conn.fetch(
            "SELECT * FROM domains WHERE is_active = TRUE ORDER BY name"
        )
        return [self._row_to_domain(r) for r in rows]

    async def update(self, domain: Domain) -> Domain:
        row = await self._conn.fetchrow(
            """
            UPDATE domains
            SET crawl_interval_sec = $2,
                last_crawl_at = $3,
                is_active = $4,
                max_concurrency = $5,
                updated_at = NOW()
            WHERE id = $1
            RETURNING *
            """,
            domain.id,
            domain.crawl_interval_sec,
            domain.last_crawl_at,
            domain.is_active,
            domain.max_concurrency,
        )
        return self._row_to_domain(row)

    async def deactivate(self, domain_id: UUID) -> Domain | None:
        row = await self._conn.fetchrow(
            """
            UPDATE domains SET is_active = FALSE, updated_at = NOW()
            WHERE id = $1
            RETURNING *
            """,
            domain_id,
        )
        return self._row_to_domain(row) if row else None

    @staticmethod
    def _row_to_domain(row: asyncpg.Record) -> Domain:
        return Domain(
            id=row["id"],
            name=row["name"],
            registered_at=row["registered_at"],
            crawl_interval_sec=row["crawl_interval_sec"],
            last_crawl_at=row["last_crawl_at"],
            is_active=row["is_active"],
            max_concurrency=row["max_concurrency"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
