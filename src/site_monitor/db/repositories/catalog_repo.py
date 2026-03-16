from __future__ import annotations

from uuid import UUID

import asyncpg

from site_monitor.models import CatalogedURL


class CatalogRepository:
    def __init__(self, conn: asyncpg.Connection) -> None:
        self._conn = conn

    async def bulk_upsert(
        self, urls: list[CatalogedURL]
    ) -> tuple[int, int]:
        """Upsert URLs using staging table pattern. Returns (new_count, known_count)."""
        if not urls:
            return 0, 0

        await self._conn.execute(
            """
            CREATE TEMP TABLE _staging_urls (
                id UUID,
                domain_id UUID,
                url TEXT,
                url_type VARCHAR(20),
                status_code SMALLINT,
                content_type VARCHAR(255),
                crawl_depth SMALLINT,
                source_page TEXT
            ) ON COMMIT DROP
            """
        )

        records = [
            (
                u.id,
                u.domain_id,
                u.url,
                u.url_type,
                u.status_code,
                u.content_type,
                u.crawl_depth,
                u.source_page,
            )
            for u in urls
        ]

        await self._conn.copy_records_to_table(
            "_staging_urls",
            records=records,
            columns=[
                "id", "domain_id", "url", "url_type",
                "status_code", "content_type", "crawl_depth", "source_page",
            ],
        )

        # Use a CTE (WITH ... INSERT) which PostgreSQL supports
        rows = await self._conn.fetch(
            """
            WITH upserted AS (
                INSERT INTO cataloged_urls (
                    id, domain_id, url, url_type, status_code,
                    content_type, crawl_depth, source_page
                )
                SELECT id, domain_id, url, url_type, status_code,
                       content_type, crawl_depth, source_page
                FROM _staging_urls
                ON CONFLICT (domain_id, url) DO UPDATE
                    SET last_discovered_at = NOW(),
                        status_code = COALESCE(
                            EXCLUDED.status_code, cataloged_urls.status_code
                        ),
                        updated_at = NOW()
                RETURNING (xmax = 0) AS is_new
            )
            SELECT
                COALESCE(SUM(CASE WHEN is_new THEN 1 ELSE 0 END), 0) AS new_count,
                COALESCE(SUM(CASE WHEN NOT is_new THEN 1 ELSE 0 END), 0) AS known_count
            FROM upserted
            """
        )

        row = rows[0] if rows else None
        new_count = row["new_count"] if row else 0
        known_count = row["known_count"] if row else 0
        return new_count, known_count

    async def get_by_domain(
        self,
        domain_id: UUID,
        url_type: str | None = None,
        priority_level: int | None = None,
    ) -> list[CatalogedURL]:
        query = "SELECT * FROM cataloged_urls WHERE domain_id = $1"
        params: list = [domain_id]
        idx = 2

        if url_type:
            query += f" AND url_type = ${idx}"
            params.append(url_type)
            idx += 1

        if priority_level is not None:
            query += f" AND priority_level = ${idx}"
            params.append(priority_level)

        query += " ORDER BY crawl_depth, url"
        rows = await self._conn.fetch(query, *params)
        return [self._row_to_url(r) for r in rows]

    async def get_by_url(self, domain_id: UUID, url: str) -> CatalogedURL | None:
        row = await self._conn.fetchrow(
            "SELECT * FROM cataloged_urls WHERE domain_id = $1 AND url = $2",
            domain_id, url,
        )
        return self._row_to_url(row) if row else None

    async def count_by_domain(self, domain_id: UUID) -> int:
        return await self._conn.fetchval(
            "SELECT COUNT(*) FROM cataloged_urls WHERE domain_id = $1",
            domain_id,
        )

    async def count_by_type(self, domain_id: UUID) -> dict[str, int]:
        rows = await self._conn.fetch(
            """
            SELECT url_type, COUNT(*) AS cnt
            FROM cataloged_urls WHERE domain_id = $1
            GROUP BY url_type ORDER BY url_type
            """,
            domain_id,
        )
        return {r["url_type"]: r["cnt"] for r in rows}

    async def count_by_tier(self, domain_id: UUID) -> list[dict]:
        """Count URLs per tier with min/max/avg monitor frequency."""
        rows = await self._conn.fetch(
            """
            SELECT
                priority_level,
                COUNT(*) AS url_count,
                MIN(monitor_frequency) AS min_freq,
                MAX(monitor_frequency) AS max_freq,
                AVG(monitor_frequency)::INTEGER AS avg_freq
            FROM cataloged_urls WHERE domain_id = $1
            GROUP BY priority_level
            ORDER BY priority_level
            """,
            domain_id,
        )
        return [
            {
                "tier": r["priority_level"],
                "url_count": r["url_count"],
                "min_frequency": r["min_freq"],
                "max_frequency": r["max_freq"],
                "avg_frequency": r["avg_freq"],
            }
            for r in rows
        ]

    async def count_by_type_and_tier(self, domain_id: UUID) -> list[dict]:
        rows = await self._conn.fetch(
            """
            SELECT url_type, priority_level, COUNT(*) AS cnt
            FROM cataloged_urls WHERE domain_id = $1
            GROUP BY url_type, priority_level
            ORDER BY priority_level, url_type
            """,
            domain_id,
        )
        return [
            {
                "url_type": r["url_type"],
                "priority_level": r["priority_level"],
                "count": r["cnt"],
            }
            for r in rows
        ]

    async def update_priority(
        self,
        url_id: UUID,
        priority_level: int,
        monitor_frequency: int,
        is_override: bool = False,
    ) -> CatalogedURL | None:
        row = await self._conn.fetchrow(
            """
            UPDATE cataloged_urls
            SET priority_level = $2,
                monitor_frequency = $3,
                is_override = $4,
                updated_at = NOW()
            WHERE id = $1
            RETURNING *
            """,
            url_id, priority_level, monitor_frequency, is_override,
        )
        return self._row_to_url(row) if row else None

    async def get_unclassified(self, domain_id: UUID) -> list[CatalogedURL]:
        """Get URLs with default priority that haven't been manually overridden."""
        rows = await self._conn.fetch(
            """
            SELECT * FROM cataloged_urls
            WHERE domain_id = $1 AND is_override = FALSE
            ORDER BY crawl_depth, url
            """,
            domain_id,
        )
        return [self._row_to_url(r) for r in rows]

    async def batch_update_priority(
        self, updates: list[tuple[UUID, int, int]]
    ) -> None:
        """Batch update priorities. Each tuple: (url_id, priority_level, monitor_frequency)."""
        await self._conn.executemany(
            """
            UPDATE cataloged_urls
            SET priority_level = $2, monitor_frequency = $3, updated_at = NOW()
            WHERE id = $1 AND is_override = FALSE
            """,
            updates,
        )

    @staticmethod
    def _row_to_url(row: asyncpg.Record) -> CatalogedURL:
        return CatalogedURL(
            id=row["id"],
            domain_id=row["domain_id"],
            url=row["url"],
            url_type=row["url_type"],
            status_code=row["status_code"],
            content_type=row["content_type"],
            discovered_at=row["discovered_at"],
            last_checked=row["last_checked"],
            priority_level=row["priority_level"],
            monitor_frequency=row["monitor_frequency"],
            crawl_depth=row["crawl_depth"],
            source_page=row["source_page"],
            is_override=row["is_override"],
            last_discovered_at=row["last_discovered_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
