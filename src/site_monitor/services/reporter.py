from __future__ import annotations

from datetime import datetime, timezone

import asyncpg
import httpx

from site_monitor.config import settings
from site_monitor.db.repositories.catalog_repo import CatalogRepository
from site_monitor.db.repositories.domain_repo import DomainRepository
from site_monitor.db.repositories.error_event_repo import ErrorEventRepository
from site_monitor.db.repositories.result_repo import ResultRepository
from site_monitor.logging import get_logger

logger = get_logger(__name__)


class Reporter:
    """Generates daily monitoring reports and sends via webhook."""

    def __init__(self, conn: asyncpg.Connection) -> None:
        self._conn = conn
        self._domain_repo = DomainRepository(conn)
        self._catalog_repo = CatalogRepository(conn)
        self._error_repo = ErrorEventRepository(conn)
        self._result_repo = ResultRepository(conn)

    async def generate_daily_report(self) -> dict:
        """Generate the daily report covering all domains.

        Includes:
        - All currently open errors
        - Errors resolved today
        - All monitored URLs summary
        - High error rate URLs (historical)
        """
        now = datetime.now(timezone.utc)
        domains = await self._domain_repo.list_active()

        domain_reports = []
        total_urls = 0
        total_open_errors = 0
        total_resolved_today = 0

        for domain in domains:
            url_count = await self._catalog_repo.count_by_domain(domain.id)
            type_counts = await self._catalog_repo.count_by_type(domain.id)
            open_errors = await self._error_repo.get_all_open(domain.id)
            resolved_today = await self._error_repo.get_resolved_today(domain.id)
            rates = await self._result_repo.get_success_rate_by_domain(domain.id)

            total_urls += url_count
            total_open_errors += len(open_errors)
            total_resolved_today += len(resolved_today)

            domain_reports.append({
                "domain": domain.name,
                "urls_monitored": url_count,
                "urls_by_type": type_counts,
                "success_rate": rates.get("success_rate", 0.0),
                "failure_rate": rates.get("failure_rate", 0.0),
                "total_checks": rates.get("total", 0),
                "open_errors": [
                    {
                        "url": e.url,
                        "status_code": e.last_status_code,
                        "error": e.last_error_details,
                        "consecutive_failures": e.consecutive_failures,
                        "since": str(e.started_at),
                        "occurrence_today": e.occurrence_today,
                    }
                    for e in open_errors
                ],
                "resolved_today": [
                    {
                        "url": e.url,
                        "status_code": e.last_status_code,
                        "resolved_at": str(e.resolved_at),
                        "duration_seconds": (
                            e.resolved_at - e.started_at
                        ).total_seconds() if e.resolved_at else None,
                        "total_failures": e.consecutive_failures,
                    }
                    for e in resolved_today
                ],
            })

        # High error rate URLs across all domains
        high_error_urls = await self._error_repo.get_high_error_urls(
            min_events=3
        )

        report = {
            "type": "daily_report",
            "generated_at": str(now),
            "summary": {
                "total_domains": len(domains),
                "total_urls_monitored": total_urls,
                "total_open_errors": total_open_errors,
                "total_resolved_today": total_resolved_today,
            },
            "domains": domain_reports,
            "high_error_rate_urls": high_error_urls,
        }

        return report

    async def send_daily_report(self) -> None:
        """Generate and send the daily report via webhook."""
        report = await self.generate_daily_report()

        logger.info(
            "daily_report_generated",
            domains=report["summary"]["total_domains"],
            urls=report["summary"]["total_urls_monitored"],
            open_errors=report["summary"]["total_open_errors"],
            resolved_today=report["summary"]["total_resolved_today"],
        )

        if not settings.alert_webhook_url:
            logger.warning("daily_report_skipped_no_webhook")
            return

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    settings.alert_webhook_url,
                    json=report,
                )
                if response.status_code >= 400:
                    logger.error(
                        "daily_report_delivery_failed",
                        status=response.status_code,
                    )
                else:
                    logger.info("daily_report_sent")
        except Exception as exc:
            logger.error("daily_report_delivery_error", error=str(exc))
