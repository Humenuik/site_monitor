from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from uuid import UUID

import asyncpg

from site_monitor.models import ErrorEvent


class ErrorEventRepository:
    def __init__(self, conn: asyncpg.Connection) -> None:
        self._conn = conn

    async def get_open_by_url(self, url_id: UUID) -> ErrorEvent | None:
        """Get the currently open error event for a URL, if any."""
        row = await self._conn.fetchrow(
            "SELECT * FROM error_events WHERE url_id = $1 AND status = 'open'",
            url_id,
        )
        return self._row_to_event(row) if row else None

    async def create(self, event: ErrorEvent) -> ErrorEvent:
        row = await self._conn.fetchrow(
            """
            INSERT INTO error_events (
                id, url_id, domain_id, url, status,
                last_status_code, last_error_details,
                consecutive_failures, occurrence_today
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            RETURNING *
            """,
            event.id, event.url_id, event.domain_id, event.url,
            event.status, event.last_status_code, event.last_error_details,
            event.consecutive_failures, event.occurrence_today,
        )
        return self._row_to_event(row)

    async def update_failure(
        self,
        event_id: UUID,
        consecutive_failures: int,
        last_status_code: int | None,
        last_error_details: str | None,
    ) -> None:
        """Increment failure count on an existing open event."""
        await self._conn.execute(
            """
            UPDATE error_events
            SET consecutive_failures = $2,
                last_status_code = $3,
                last_error_details = $4
            WHERE id = $1
            """,
            event_id, consecutive_failures,
            last_status_code, last_error_details,
        )

    async def mark_alerted(self, event_id: UUID) -> None:
        await self._conn.execute(
            "UPDATE error_events SET alerted_at = NOW() WHERE id = $1",
            event_id,
        )

    async def resolve(self, event_id: UUID) -> None:
        await self._conn.execute(
            """
            UPDATE error_events
            SET status = 'resolved', resolved_at = NOW()
            WHERE id = $1
            """,
            event_id,
        )

    async def count_today_by_url(self, url_id: UUID) -> int:
        """Count how many error events this URL has had today (open + resolved)."""
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        return await self._conn.fetchval(
            """
            SELECT COUNT(*) FROM error_events
            WHERE url_id = $1 AND started_at >= $2
            """,
            url_id, today_start,
        )

    async def get_all_open(self, domain_id: UUID | None = None) -> list[ErrorEvent]:
        """Get all currently open error events, optionally filtered by domain."""
        if domain_id:
            rows = await self._conn.fetch(
                """
                SELECT * FROM error_events
                WHERE status = 'open' AND domain_id = $1
                ORDER BY started_at DESC
                """,
                domain_id,
            )
        else:
            rows = await self._conn.fetch(
                "SELECT * FROM error_events WHERE status = 'open' ORDER BY started_at DESC"
            )
        return [self._row_to_event(r) for r in rows]

    async def get_resolved_today(
        self, domain_id: UUID | None = None
    ) -> list[ErrorEvent]:
        """Get error events that were resolved today."""
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        if domain_id:
            rows = await self._conn.fetch(
                """
                SELECT * FROM error_events
                WHERE status = 'resolved'
                  AND resolved_at >= $1
                  AND domain_id = $2
                ORDER BY resolved_at DESC
                """,
                today_start, domain_id,
            )
        else:
            rows = await self._conn.fetch(
                """
                SELECT * FROM error_events
                WHERE status = 'resolved' AND resolved_at >= $1
                ORDER BY resolved_at DESC
                """,
                today_start,
            )
        return [self._row_to_event(r) for r in rows]

    async def get_high_error_urls(
        self, domain_id: UUID | None = None, min_events: int = 3
    ) -> list[dict]:
        """Get URLs with the most error events historically."""
        query = """
            SELECT url_id, url, domain_id,
                   COUNT(*) AS total_events,
                   COUNT(*) FILTER (WHERE status = 'open') AS open_events,
                   MIN(started_at) AS first_error,
                   MAX(started_at) AS last_error
            FROM error_events
        """
        params: list = []
        if domain_id:
            query += " WHERE domain_id = $1"
            params.append(domain_id)
        query += """
            GROUP BY url_id, url, domain_id
            HAVING COUNT(*) >= ${}
            ORDER BY total_events DESC
        """.format(len(params) + 1)
        params.append(min_events)

        rows = await self._conn.fetch(query, *params)
        return [
            {
                "url_id": str(r["url_id"]),
                "url": r["url"],
                "domain_id": str(r["domain_id"]),
                "total_events": r["total_events"],
                "open_events": r["open_events"],
                "first_error": str(r["first_error"]),
                "last_error": str(r["last_error"]),
            }
            for r in rows
        ]

    @staticmethod
    def _row_to_event(row: asyncpg.Record) -> ErrorEvent:
        return ErrorEvent(
            id=row["id"],
            url_id=row["url_id"],
            domain_id=row["domain_id"],
            url=row["url"],
            started_at=row["started_at"],
            resolved_at=row["resolved_at"],
            status=row["status"],
            last_status_code=row["last_status_code"],
            last_error_details=row["last_error_details"],
            consecutive_failures=row["consecutive_failures"],
            occurrence_today=row["occurrence_today"],
            alerted_at=row["alerted_at"],
            created_at=row["created_at"],
        )
