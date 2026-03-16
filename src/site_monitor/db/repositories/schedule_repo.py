from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

import asyncpg

from site_monitor.models import MonitoringSchedule


class ScheduleRepository:
    def __init__(self, conn: asyncpg.Connection) -> None:
        self._conn = conn

    async def create_or_update(self, schedule: MonitoringSchedule) -> None:
        await self._conn.execute(
            """
            INSERT INTO monitoring_schedule (url_id, next_check_at, retry_count, last_error)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (url_id) DO UPDATE
                SET next_check_at = $2, retry_count = $3, last_error = $4
            """,
            schedule.url_id,
            schedule.next_check_at,
            schedule.retry_count,
            schedule.last_error,
        )

    async def get_due_checks(self, batch_size: int = 100) -> list[MonitoringSchedule]:
        rows = await self._conn.fetch(
            """
            SELECT * FROM monitoring_schedule
            WHERE next_check_at <= NOW()
            ORDER BY next_check_at ASC
            LIMIT $1
            """,
            batch_size,
        )
        return [self._row_to_schedule(r) for r in rows]

    async def update_next_check(
        self,
        url_id: UUID,
        next_check_at: datetime,
        retry_count: int = 0,
        last_error: str | None = None,
    ) -> None:
        await self._conn.execute(
            """
            UPDATE monitoring_schedule
            SET next_check_at = $2, retry_count = $3, last_error = $4
            WHERE url_id = $1
            """,
            url_id,
            next_check_at,
            retry_count,
            last_error,
        )

    async def reset_retry(self, url_id: UUID, next_check_at: datetime) -> None:
        await self._conn.execute(
            """
            UPDATE monitoring_schedule
            SET retry_count = 0, last_error = NULL, next_check_at = $2
            WHERE url_id = $1
            """,
            url_id,
            next_check_at,
        )

    async def delete_by_url(self, url_id: UUID) -> None:
        await self._conn.execute(
            "DELETE FROM monitoring_schedule WHERE url_id = $1", url_id
        )

    @staticmethod
    def _row_to_schedule(row: asyncpg.Record) -> MonitoringSchedule:
        return MonitoringSchedule(
            url_id=row["url_id"],
            next_check_at=row["next_check_at"],
            retry_count=row["retry_count"],
            last_error=row["last_error"],
        )
