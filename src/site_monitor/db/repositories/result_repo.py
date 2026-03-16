from __future__ import annotations

from datetime import datetime
from uuid import UUID

import asyncpg

from site_monitor.models import MonitoringResult


class ResultRepository:
    def __init__(self, conn: asyncpg.Connection) -> None:
        self._conn = conn

    async def batch_insert(self, results: list[MonitoringResult]) -> None:
        """Insert monitoring results using COPY for optimal append performance."""
        if not results:
            return

        records = [
            (
                r.url_id,
                r.checked_at,
                r.status_code,
                r.response_time_ms,
                r.error_details,
                r.check_type,
                r.retry_count,
            )
            for r in results
        ]

        await self._conn.copy_records_to_table(
            "monitoring_results",
            records=records,
            columns=[
                "url_id", "checked_at", "status_code",
                "response_time_ms", "error_details", "check_type", "retry_count",
            ],
        )

    async def insert_one(self, result: MonitoringResult) -> None:
        await self._conn.execute(
            """
            INSERT INTO monitoring_results
                (url_id, checked_at, status_code, response_time_ms,
                 error_details, check_type, retry_count)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            """,
            result.url_id,
            result.checked_at,
            result.status_code,
            result.response_time_ms,
            result.error_details,
            result.check_type,
            result.retry_count,
        )

    async def get_by_url(
        self,
        url_id: UUID,
        limit: int = 50,
        since: datetime | None = None,
    ) -> list[MonitoringResult]:
        query = "SELECT * FROM monitoring_results WHERE url_id = $1"
        params: list = [url_id]
        idx = 2

        if since:
            query += f" AND checked_at >= ${idx}"
            params.append(since)
            idx += 1

        query += " ORDER BY checked_at DESC"
        query += f" LIMIT ${idx}"
        params.append(limit)

        rows = await self._conn.fetch(query, *params)
        return [self._row_to_result(r) for r in rows]

    async def get_success_rate_by_domain(self, domain_id: UUID) -> dict:
        row = await self._conn.fetchrow(
            """
            SELECT
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE mr.status_code BETWEEN 200 AND 399) AS success,
                COUNT(*) FILTER (
                    WHERE mr.status_code >= 400 OR mr.status_code IS NULL
                ) AS failure
            FROM monitoring_results mr
            JOIN cataloged_urls cu ON mr.url_id = cu.id
            WHERE cu.domain_id = $1
            """,
            domain_id,
        )
        if not row or row["total"] == 0:
            return {"total": 0, "success_rate": 0.0, "failure_rate": 0.0}
        total = row["total"]
        return {
            "total": total,
            "success_rate": round(row["success"] / total * 100, 2),
            "failure_rate": round(row["failure"] / total * 100, 2),
        }

    async def get_success_rate_by_tier(
        self, domain_id: UUID
    ) -> list[dict]:
        rows = await self._conn.fetch(
            """
            SELECT
                cu.priority_level,
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE mr.status_code BETWEEN 200 AND 399) AS success,
                COUNT(*) FILTER (
                    WHERE mr.status_code >= 400 OR mr.status_code IS NULL
                ) AS failure
            FROM monitoring_results mr
            JOIN cataloged_urls cu ON mr.url_id = cu.id
            WHERE cu.domain_id = $1
            GROUP BY cu.priority_level
            ORDER BY cu.priority_level
            """,
            domain_id,
        )
        return [
            {
                "tier": r["priority_level"],
                "total": r["total"],
                "success_rate": round(r["success"] / r["total"] * 100, 2)
                if r["total"] > 0
                else 0.0,
                "failure_rate": round(r["failure"] / r["total"] * 100, 2)
                if r["total"] > 0
                else 0.0,
            }
            for r in rows
        ]

    @staticmethod
    def _row_to_result(row: asyncpg.Record) -> MonitoringResult:
        return MonitoringResult(
            id=row["id"],
            url_id=row["url_id"],
            checked_at=row["checked_at"],
            status_code=row["status_code"],
            response_time_ms=row["response_time_ms"],
            error_details=row["error_details"],
            check_type=row["check_type"],
            retry_count=row["retry_count"],
        )
