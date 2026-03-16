from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

import asyncpg
import httpx

from site_monitor.config import settings
from site_monitor.db.repositories.error_event_repo import ErrorEventRepository
from site_monitor.logging import get_logger
from site_monitor.models import ErrorEvent

logger = get_logger(__name__)


class Alerter:
    """Manages error event lifecycle and sends webhook alerts.

    Rules:
    - An alert fires when consecutive failures reach the threshold.
    - Only one alert per URL per error session (until resolved).
    - If a URL recovers then fails again the same day, a new event
      is created with occurrence_today incremented and a warning.
    """

    def __init__(self, conn: asyncpg.Connection) -> None:
        self._conn = conn
        self._event_repo = ErrorEventRepository(conn)

    async def record_failure(
        self,
        url_id: UUID,
        domain_id: UUID,
        url: str,
        status_code: int | None,
        error_details: str | None,
    ) -> None:
        """Record a monitoring failure. Opens or updates an error event."""
        existing = await self._event_repo.get_open_by_url(url_id)

        if existing:
            # Update existing open event
            new_count = existing.consecutive_failures + 1
            await self._event_repo.update_failure(
                event_id=existing.id,
                consecutive_failures=new_count,
                last_status_code=status_code,
                last_error_details=error_details,
            )

            # Alert at threshold if not already alerted
            if (
                new_count >= settings.alert_failure_threshold
                and existing.alerted_at is None
            ):
                await self._send_alert(existing, new_count)
                await self._event_repo.mark_alerted(existing.id)

        else:
            # Create new error event
            today_count = await self._event_repo.count_today_by_url(url_id)
            occurrence = today_count + 1

            event = ErrorEvent(
                url_id=url_id,
                domain_id=domain_id,
                url=url,
                last_status_code=status_code,
                last_error_details=error_details,
                consecutive_failures=1,
                occurrence_today=occurrence,
            )
            event = await self._event_repo.create(event)

            # If already at threshold (threshold=1), alert immediately
            if 1 >= settings.alert_failure_threshold:
                await self._send_alert(event, 1)
                await self._event_repo.mark_alerted(event.id)

    async def record_success(self, url_id: UUID) -> None:
        """Record a monitoring success. Resolves any open error event."""
        existing = await self._event_repo.get_open_by_url(url_id)
        if not existing:
            return

        await self._event_repo.resolve(existing.id)

        if existing.alerted_at is not None and settings.alert_recovery:
            await self._send_recovery(existing)

        logger.info(
            "error_event_resolved",
            url=existing.url,
            duration_seconds=(
                datetime.now(timezone.utc) - existing.started_at
            ).total_seconds(),
            consecutive_failures=existing.consecutive_failures,
        )

    async def _send_alert(self, event: ErrorEvent, failures: int) -> None:
        """Send a failure alert webhook."""
        if not settings.alert_webhook_url:
            logger.warning("alert_skipped_no_webhook", url=event.url)
            return

        is_repeat = event.occurrence_today > 1
        payload = {
            "type": "failure",
            "url": event.url,
            "domain_id": str(event.domain_id),
            "status_code": event.last_status_code,
            "error": event.last_error_details,
            "consecutive_failures": failures,
            "started_at": str(event.started_at),
            "threshold": settings.alert_failure_threshold,
        }

        if is_repeat:
            payload["warning"] = (
                f"This URL has errored {event.occurrence_today} "
                f"time(s) today"
            )
            payload["occurrence_today"] = event.occurrence_today

        await self._post_webhook(payload)
        logger.info(
            "alert_sent",
            url=event.url,
            failures=failures,
            occurrence_today=event.occurrence_today,
        )

    async def _send_recovery(self, event: ErrorEvent) -> None:
        """Send a recovery alert webhook."""
        if not settings.alert_webhook_url:
            return

        payload = {
            "type": "recovery",
            "url": event.url,
            "domain_id": str(event.domain_id),
            "previous_status_code": event.last_status_code,
            "error_duration_seconds": (
                datetime.now(timezone.utc) - event.started_at
            ).total_seconds(),
            "consecutive_failures_before_recovery": event.consecutive_failures,
            "resolved_at": str(datetime.now(timezone.utc)),
        }

        await self._post_webhook(payload)
        logger.info("recovery_alert_sent", url=event.url)

    async def _post_webhook(self, payload: dict) -> None:
        """POST JSON payload to the configured webhook URL."""
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    settings.alert_webhook_url,
                    json=payload,
                )
                if response.status_code >= 400:
                    logger.error(
                        "webhook_delivery_failed",
                        status=response.status_code,
                        url=settings.alert_webhook_url,
                    )
        except Exception as exc:
            logger.error("webhook_delivery_error", error=str(exc))
