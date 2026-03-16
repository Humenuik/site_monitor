from __future__ import annotations

import asyncio
import random
from datetime import datetime, timedelta, timezone
from uuid import UUID

import asyncpg
from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from site_monitor.config import settings
from site_monitor.db.connection import acquire_connection, get_pool
from site_monitor.db.repositories.catalog_repo import CatalogRepository
from site_monitor.db.repositories.crawl_run_repo import CrawlRunRepository
from site_monitor.db.repositories.domain_repo import DomainRepository
from site_monitor.db.repositories.schedule_repo import ScheduleRepository
from site_monitor.logging import get_logger
from site_monitor.models import CrawlRun, MonitoringSchedule
from site_monitor.services.monitor import Monitor

logger = get_logger(__name__)


class MonitoringScheduler:
    """Generates and manages monitoring schedules for cataloged URLs."""

    def __init__(self) -> None:
        self._ap_scheduler: AsyncIOScheduler | None = None
        self._running = False

    async def generate_schedule(
        self, domain_id: UUID, conn: asyncpg.Connection
    ) -> int:
        """Generate monitoring schedule entries for all classified URLs in a domain.

        Returns the number of schedule entries created/updated.
        """
        catalog_repo = CatalogRepository(conn)
        schedule_repo = ScheduleRepository(conn)

        urls = await catalog_repo.get_by_domain(domain_id)
        now = datetime.now(timezone.utc)
        count = 0

        for url in urls:
            # Stagger initial checks randomly within the URL's frequency window
            offset_seconds = random.randint(0, url.monitor_frequency)
            next_check = now + timedelta(seconds=offset_seconds)

            schedule = MonitoringSchedule(
                url_id=url.id,
                next_check_at=next_check,
            )
            await schedule_repo.create_or_update(schedule)
            count += 1

        return count

    async def start(self) -> None:
        """Start the monitoring loop using APScheduler."""
        if self._running:
            return

        # Use PostgreSQL job store so schedules survive restarts
        jobstore_url = settings.database_url.replace(
            "postgresql://", "postgresql+psycopg://", 1
        )
        jobstores = {
            "default": SQLAlchemyJobStore(
                url=jobstore_url,
                tablename="apscheduler_jobs",
            ),
        }

        self._ap_scheduler = AsyncIOScheduler(jobstores=jobstores)

        # replace_existing=True ensures jobs update cleanly on restart
        # instead of raising "job already exists" errors
        self._ap_scheduler.add_job(
            self._monitoring_tick,
            "interval",
            seconds=settings.scheduler_poll_interval,
            id="monitoring_tick",
            jitter=5,
            replace_existing=True,
        )
        # Check for domains needing re-crawl every hour
        self._ap_scheduler.add_job(
            self._recurring_crawl_tick,
            "interval",
            seconds=3600,
            id="recurring_crawl",
            jitter=60,
            replace_existing=True,
        )
        # Daily report at configured hour (default 00:00 UTC)
        self._ap_scheduler.add_job(
            self._daily_report_tick,
            "cron",
            hour=settings.daily_report_hour,
            minute=0,
            id="daily_report",
            replace_existing=True,
        )
        self._ap_scheduler.start()
        self._running = True
        logger.info("monitoring_scheduler_started", jobstore="postgresql")

    async def stop(self) -> None:
        """Stop the monitoring loop."""
        if self._ap_scheduler and self._running:
            self._ap_scheduler.shutdown(wait=True)
            self._running = False
            logger.info("monitoring_scheduler_stopped")

    async def _monitoring_tick(self) -> None:
        """Single tick of the monitoring loop: fetch due checks and dispatch."""
        from site_monitor.db.connection import acquire_transaction

        async with acquire_connection() as conn:
            schedule_repo = ScheduleRepository(conn)
            due_checks = await schedule_repo.get_due_checks(
                batch_size=settings.scheduler_batch_size
            )

            if not due_checks:
                return

            # Get domain concurrency limits
            domain_repo = DomainRepository(conn)
            domains = {d.id: d for d in await domain_repo.list_active()}

        # Each check gets its own transaction so results commit immediately
        semaphores: dict[UUID, asyncio.Semaphore] = {}

        async def check_with_limit(schedule: MonitoringSchedule) -> None:
            async with acquire_connection() as read_conn:
                url_row = await read_conn.fetchrow(
                    "SELECT domain_id, url, monitor_frequency FROM cataloged_urls WHERE id = $1",
                    schedule.url_id,
                )
            if not url_row:
                return

            domain_id = url_row["domain_id"]
            if domain_id not in semaphores:
                domain = domains.get(domain_id)
                max_conc = domain.max_concurrency if domain else settings.default_concurrency
                semaphores[domain_id] = asyncio.Semaphore(max_conc)

            async with semaphores[domain_id]:
                async with acquire_transaction() as tx_conn:
                    monitor = Monitor(tx_conn)
                    await monitor.check_url(
                        url_id=schedule.url_id,
                        url=url_row["url"],
                        monitor_frequency=url_row["monitor_frequency"],
                        domain_id=domain_id,
                        retry_count=schedule.retry_count,
                    )

        tasks = [
            asyncio.create_task(check_with_limit(s))
            for s in due_checks
        ]
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _recurring_crawl_tick(self) -> None:
        """Check for domains due for re-crawl and trigger crawls."""
        from site_monitor.services.cataloger import Cataloger
        from site_monitor.services.crawler import Crawler

        async with acquire_connection() as conn:
            domain_repo = DomainRepository(conn)
            domains = await domain_repo.list_active()
            now = datetime.now(timezone.utc)

            for domain in domains:
                if domain.last_crawl_at is None:
                    continue

                elapsed = (now - domain.last_crawl_at).total_seconds()
                if elapsed < domain.crawl_interval_sec:
                    continue

                logger.info(
                    "recurring_crawl_triggered",
                    domain=domain.name,
                    last_crawl_at=str(domain.last_crawl_at),
                )

                try:
                    # Create crawl run
                    crawl_run_repo = CrawlRunRepository(conn)
                    crawl_run = CrawlRun(domain_id=domain.id)
                    crawl_run = await crawl_run_repo.create(crawl_run)

                    # Run crawl
                    crawler = Crawler(
                        domain=domain.name,
                        max_concurrency=domain.max_concurrency,
                    )
                    crawl_result = await crawler.crawl()

                    # Catalog results (includes classification)
                    cataloger = Cataloger(conn)
                    summary = await cataloger.catalog(
                        crawl_result=crawl_result,
                        domain_id=domain.id,
                        crawl_run_id=crawl_run.id,
                    )

                    await crawl_run_repo.complete(crawl_run.id)

                    # Update domain last_crawl_at
                    domain.last_crawl_at = now
                    await domain_repo.update(domain)

                    # Generate schedules for any new URLs
                    await self.generate_schedule(domain.id, conn)

                    logger.info(
                        "recurring_crawl_completed",
                        domain=domain.name,
                        urls_new=summary.urls_new,
                        urls_known=summary.urls_known,
                    )

                except Exception:
                    logger.exception(
                        "recurring_crawl_failed", domain=domain.name
                    )

    async def _daily_report_tick(self) -> None:
        """Generate and send the daily monitoring report."""
        from site_monitor.services.reporter import Reporter

        try:
            async with acquire_connection() as conn:
                reporter = Reporter(conn)
                await reporter.send_daily_report()
        except Exception:
            logger.exception("daily_report_failed")
