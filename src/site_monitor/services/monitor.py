from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from uuid import UUID

import asyncpg
import httpx

from site_monitor.config import settings
from site_monitor.db.repositories.result_repo import ResultRepository
from site_monitor.db.repositories.schedule_repo import ScheduleRepository
from site_monitor.logging import get_logger
from site_monitor.models import MonitoringResult
from site_monitor.services.alerter import Alerter

logger = get_logger(__name__)


class Monitor:
    """Executes HEAD requests and records monitoring results."""

    def __init__(self, conn: asyncpg.Connection) -> None:
        self._conn = conn
        self._result_repo = ResultRepository(conn)
        self._schedule_repo = ScheduleRepository(conn)
        self._alerter = Alerter(conn)

    async def check_url(
        self,
        url_id: UUID,
        url: str,
        monitor_frequency: int,
        domain_id: UUID | None = None,
        retry_count: int = 0,
    ) -> MonitoringResult:
        """Execute a HEAD request and record the result."""
        now = datetime.now(timezone.utc)
        status_code: int | None = None
        response_time_ms: int | None = None
        error_details: str | None = None

        try:
            async with httpx.AsyncClient(
                follow_redirects=True,
                max_redirects=5,
                timeout=httpx.Timeout(float(settings.head_request_timeout), connect=5.0),
                headers={"User-Agent": settings.user_agent},
                http2=True,
            ) as client:
                start = time.monotonic()
                response = await client.head(url)
                elapsed = time.monotonic() - start

                status_code = response.status_code
                response_time_ms = int(elapsed * 1000)

        except httpx.TimeoutException:
            error_details = "Request timed out"
        except httpx.ConnectError as exc:
            error_details = f"Connection error: {exc}"
        except httpx.HTTPError as exc:
            error_details = f"HTTP error: {exc}"
        except Exception as exc:
            error_details = f"Unexpected error: {exc}"

        # Record result
        result = MonitoringResult(
            url_id=url_id,
            checked_at=now,
            status_code=status_code,
            response_time_ms=response_time_ms,
            error_details=error_details,
            check_type="HEAD",
            retry_count=retry_count,
        )
        await self._result_repo.insert_one(result)

        # Update cataloged_url.last_checked and status_code
        await self._conn.execute(
            """
            UPDATE cataloged_urls
            SET last_checked = $2, status_code = $3, updated_at = NOW()
            WHERE id = $1
            """,
            url_id,
            now,
            status_code,
        )

        # Classify the result for scheduling
        retryable_codes = {408, 429, 500, 502, 503, 504}
        is_retryable = (
            error_details is not None  # connection/timeout errors
            or (status_code is not None and status_code in retryable_codes)
        )
        is_permanent_error = (
            status_code is not None
            and status_code >= 400
            and status_code not in retryable_codes
        )

        if is_retryable and retry_count < settings.max_retries:
            # Transient failure — exponential backoff and retry
            backoff_seconds = 2 ** (retry_count + 1)
            next_check = now + timedelta(seconds=backoff_seconds)
            await self._schedule_repo.update_next_check(
                url_id=url_id,
                next_check_at=next_check,
                retry_count=retry_count + 1,
                last_error=error_details or f"HTTP {status_code}",
            )
            logger.warning(
                "monitor_check_retry",
                url=url, status_code=status_code,
                retry=retry_count + 1, backoff=backoff_seconds,
            )

        elif is_retryable and retry_count >= settings.max_retries:
            # Retries exhausted — log critical, resume normal schedule
            # (keeps checking at normal frequency so we detect recovery)
            next_check = now + timedelta(seconds=monitor_frequency)
            await self._schedule_repo.update_next_check(
                url_id=url_id,
                next_check_at=next_check,
                retry_count=0,
                last_error=f"RETRIES_EXHAUSTED: {error_details or f'HTTP {status_code}'}",
            )
            logger.error(
                "monitor_retries_exhausted",
                url=url, status_code=status_code,
                error=error_details,
            )

        elif is_permanent_error:
            # Permanent error (401, 403, 404, 410) — no retry,
            # resume normal schedule to detect if it comes back
            next_check = now + timedelta(seconds=monitor_frequency)
            await self._schedule_repo.update_next_check(
                url_id=url_id,
                next_check_at=next_check,
                retry_count=0,
                last_error=f"HTTP {status_code}",
            )
            logger.warning(
                "monitor_permanent_error",
                url=url, status_code=status_code,
            )

        else:
            # Success — reset retry state, schedule next normal check
            next_check = now + timedelta(seconds=monitor_frequency)
            await self._schedule_repo.reset_retry(url_id, next_check)

        # Alert lifecycle
        is_any_failure = is_retryable or is_permanent_error
        if is_any_failure and domain_id:
            await self._alerter.record_failure(
                url_id=url_id,
                domain_id=domain_id,
                url=url,
                status_code=status_code,
                error_details=error_details,
            )
        elif not is_any_failure:
            await self._alerter.record_success(url_id)

        return result
