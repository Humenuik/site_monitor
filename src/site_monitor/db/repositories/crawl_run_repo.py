from __future__ import annotations

from datetime import datetime
from uuid import UUID

import asyncpg

from site_monitor.models import CrawlRun


class CrawlRunRepository:
    def __init__(self, conn: asyncpg.Connection) -> None:
        self._conn = conn

    async def create(self, crawl_run: CrawlRun) -> CrawlRun:
        row = await self._conn.fetchrow(
            """
            INSERT INTO crawl_runs (id, domain_id, status)
            VALUES ($1, $2, $3)
            RETURNING *
            """,
            crawl_run.id,
            crawl_run.domain_id,
            crawl_run.status,
        )
        return self._row_to_crawl_run(row)

    async def update_stats(
        self,
        crawl_id: UUID,
        urls_discovered: int,
        urls_new: int,
        urls_known: int,
        errors_count: int,
    ) -> CrawlRun:
        row = await self._conn.fetchrow(
            """
            UPDATE crawl_runs
            SET urls_discovered = $2,
                urls_new = $3,
                urls_known = $4,
                errors_count = $5
            WHERE id = $1
            RETURNING *
            """,
            crawl_id,
            urls_discovered,
            urls_new,
            urls_known,
            errors_count,
        )
        return self._row_to_crawl_run(row)

    async def complete(self, crawl_id: UUID) -> CrawlRun:
        row = await self._conn.fetchrow(
            """
            UPDATE crawl_runs
            SET status = 'completed', completed_at = NOW()
            WHERE id = $1
            RETURNING *
            """,
            crawl_id,
        )
        return self._row_to_crawl_run(row)

    async def fail(self, crawl_id: UUID) -> CrawlRun:
        row = await self._conn.fetchrow(
            """
            UPDATE crawl_runs
            SET status = 'failed', completed_at = NOW()
            WHERE id = $1
            RETURNING *
            """,
            crawl_id,
        )
        return self._row_to_crawl_run(row)

    async def get_latest_by_domain(self, domain_id: UUID) -> CrawlRun | None:
        row = await self._conn.fetchrow(
            """
            SELECT * FROM crawl_runs
            WHERE domain_id = $1
            ORDER BY started_at DESC
            LIMIT 1
            """,
            domain_id,
        )
        return self._row_to_crawl_run(row) if row else None

    async def get_by_id(self, crawl_id: UUID) -> CrawlRun | None:
        row = await self._conn.fetchrow(
            "SELECT * FROM crawl_runs WHERE id = $1", crawl_id
        )
        return self._row_to_crawl_run(row) if row else None

    async def get_stats_by_domain(self, domain_id: UUID) -> dict:
        row = await self._conn.fetchrow(
            """
            SELECT
                COUNT(*) AS total_crawls,
                MAX(completed_at - started_at) AS last_duration,
                SUM(urls_discovered) AS total_discovered,
                SUM(urls_new) AS total_new,
                SUM(urls_known) AS total_known,
                SUM(errors_count) AS total_errors
            FROM crawl_runs
            WHERE domain_id = $1 AND status = 'completed'
            """,
            domain_id,
        )
        if not row:
            return {}
        return {
            "total_crawls": row["total_crawls"],
            "last_duration": str(row["last_duration"]) if row["last_duration"] else None,
            "total_discovered": row["total_discovered"] or 0,
            "total_new": row["total_new"] or 0,
            "total_known": row["total_known"] or 0,
            "total_errors": row["total_errors"] or 0,
        }

    @staticmethod
    def _row_to_crawl_run(row: asyncpg.Record) -> CrawlRun:
        return CrawlRun(
            id=row["id"],
            domain_id=row["domain_id"],
            started_at=row["started_at"],
            completed_at=row["completed_at"],
            urls_discovered=row["urls_discovered"],
            urls_new=row["urls_new"],
            urls_known=row["urls_known"],
            errors_count=row["errors_count"],
            status=row["status"],
        )
