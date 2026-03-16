from __future__ import annotations

import asyncio
import json
import sys
from uuid import UUID

import click

from site_monitor.config import settings
from site_monitor.logging import setup_logging


def _run(coro):
    """Run an async function synchronously."""
    return asyncio.run(coro)


def _output(data: dict | list) -> None:
    """Print JSON output to stdout."""
    click.echo(json.dumps(data, default=str, indent=2))


def _error(message: str, code: str = "ERROR") -> None:
    """Print error JSON to stderr and exit."""
    click.echo(json.dumps({"error": message, "code": code}), err=True)
    sys.exit(1)


def _normalize_domain(domain_name: str) -> str:
    """Strip scheme, paths, and trailing slashes from domain input."""
    from urllib.parse import urlparse

    parsed = urlparse(domain_name if "://" in domain_name else f"https://{domain_name}")
    return (parsed.netloc or parsed.path).strip("/").lower()


@click.group()
def main() -> None:
    """Site Monitor System (SMS) — website availability monitoring."""
    setup_logging()


# ── Domain commands ──────────────────────────────────────────────


@main.group()
def domain() -> None:
    """Manage monitored domains."""


@domain.command("add")
@click.argument("domain_name")
def domain_add(domain_name: str) -> None:
    """Register a domain and run an initial crawl."""
    _run(_domain_add(domain_name))


async def _domain_add(domain_name: str) -> None:
    from site_monitor.db.connection import acquire_transaction, close_pool
    from site_monitor.db.repositories.crawl_run_repo import CrawlRunRepository
    from site_monitor.db.repositories.domain_repo import DomainRepository
    from site_monitor.models import CrawlRun, Domain
    from site_monitor.services.cataloger import Cataloger
    from site_monitor.services.crawler import Crawler

    domain_name = _normalize_domain(domain_name)

    try:
        async with acquire_transaction() as conn:
            domain_repo = DomainRepository(conn)

            # Check if domain already exists
            existing = await domain_repo.get_by_name(domain_name)
            if existing and existing.is_active:
                _error(f"Domain '{domain_name}' is already registered", "DUPLICATE")
            if existing and not existing.is_active:
                # Re-activate previously removed domain
                existing.is_active = True
                await domain_repo.update(existing)
                dom = existing
            else:
                # Create domain
                dom = Domain(name=domain_name)
                dom = await domain_repo.create(dom)

            # Create crawl run
            crawl_run_repo = CrawlRunRepository(conn)
            crawl_run = CrawlRun(domain_id=dom.id)
            crawl_run = await crawl_run_repo.create(crawl_run)

        # Run crawl outside transaction (long-running)
        crawler = Crawler(domain=domain_name, max_concurrency=dom.max_concurrency)
        crawl_result = await crawler.crawl()

        # Catalog results in a new transaction
        async with acquire_transaction() as conn:
            cataloger = Cataloger(conn)
            summary = await cataloger.catalog(
                crawl_result=crawl_result,
                domain_id=dom.id,
                crawl_run_id=crawl_run.id,
            )

            crawl_run_repo = CrawlRunRepository(conn)
            await crawl_run_repo.complete(crawl_run.id)

            domain_repo = DomainRepository(conn)
            dom.last_crawl_at = crawl_run.started_at
            await domain_repo.update(dom)

            # Generate monitoring schedule for discovered URLs
            from site_monitor.services.scheduler import MonitoringScheduler
            scheduler = MonitoringScheduler()
            scheduled = await scheduler.generate_schedule(dom.id, conn)

        _output({
            "domain_id": str(dom.id),
            "name": dom.name,
            "status": "crawl_completed",
            "urls_discovered": summary.urls_discovered,
            "urls_new": summary.urls_new,
            "urls_scheduled": scheduled,
            "errors": summary.errors_count,
        })
    finally:
        await close_pool()


@domain.command("list")
def domain_list() -> None:
    """List all registered domains."""
    _run(_domain_list())


async def _domain_list() -> None:
    from site_monitor.db.connection import acquire_connection, close_pool
    from site_monitor.db.repositories.domain_repo import DomainRepository

    try:
        async with acquire_connection() as conn:
            repo = DomainRepository(conn)
            domains = await repo.list_all()

        _output([
            {
                "domain_id": str(d.id),
                "name": d.name,
                "is_active": d.is_active,
                "last_crawl_at": str(d.last_crawl_at) if d.last_crawl_at else None,
                "registered_at": str(d.registered_at),
            }
            for d in domains
        ])
    finally:
        await close_pool()


@domain.command("status")
@click.argument("domain_name")
def domain_status(domain_name: str) -> None:
    """Show domain details and monitoring health."""
    _run(_domain_status(domain_name))


async def _domain_status(domain_name: str) -> None:
    domain_name = _normalize_domain(domain_name)
    from site_monitor.db.connection import acquire_connection, close_pool
    from site_monitor.db.repositories.catalog_repo import CatalogRepository
    from site_monitor.db.repositories.domain_repo import DomainRepository

    try:
        async with acquire_connection() as conn:
            domain_repo = DomainRepository(conn)
            dom = await domain_repo.get_by_name(domain_name)
            if not dom:
                _error(f"Domain '{domain_name}' not found", "NOT_FOUND")

            catalog_repo = CatalogRepository(conn)
            url_count = await catalog_repo.count_by_domain(dom.id)
            type_counts = await catalog_repo.count_by_type(dom.id)

        _output({
            "domain": dom.name,
            "is_active": dom.is_active,
            "last_crawl_at": str(dom.last_crawl_at) if dom.last_crawl_at else None,
            "url_count": url_count,
            "urls_by_type": type_counts,
            "max_concurrency": dom.max_concurrency,
            "crawl_interval_sec": dom.crawl_interval_sec,
        })
    finally:
        await close_pool()


@domain.command("remove")
@click.argument("domain_name")
def domain_remove(domain_name: str) -> None:
    """Remove a domain from monitoring."""
    _run(_domain_remove(domain_name))


async def _domain_remove(domain_name: str) -> None:
    domain_name = _normalize_domain(domain_name)
    from site_monitor.db.connection import acquire_connection, close_pool
    from site_monitor.db.repositories.domain_repo import DomainRepository

    try:
        async with acquire_connection() as conn:
            repo = DomainRepository(conn)
            dom = await repo.get_by_name(domain_name)
            if not dom:
                _error(f"Domain '{domain_name}' not found", "NOT_FOUND")

            await repo.deactivate(dom.id)

        _output({
            "domain_id": str(dom.id),
            "name": dom.name,
            "removed": True,
        })
    finally:
        await close_pool()


# ── Crawl commands ───────────────────────────────────────────────


@main.group()
def crawl() -> None:
    """Manage domain crawls."""


@crawl.command("start")
@click.argument("domain_name")
def crawl_start(domain_name: str) -> None:
    """Manually trigger a crawl for a domain."""
    _run(_crawl_start(domain_name))


async def _crawl_start(domain_name: str) -> None:
    from site_monitor.db.connection import acquire_connection, acquire_transaction, close_pool
    from site_monitor.db.repositories.crawl_run_repo import CrawlRunRepository
    from site_monitor.db.repositories.domain_repo import DomainRepository
    from site_monitor.models import CrawlRun
    from site_monitor.services.cataloger import Cataloger
    from site_monitor.services.crawler import Crawler

    try:
        async with acquire_connection() as conn:
            domain_repo = DomainRepository(conn)
            dom = await domain_repo.get_by_name(domain_name)
            if not dom:
                _error(f"Domain '{domain_name}' not found", "NOT_FOUND")

        async with acquire_transaction() as conn:
            crawl_run_repo = CrawlRunRepository(conn)
            crawl_run = CrawlRun(domain_id=dom.id)
            crawl_run = await crawl_run_repo.create(crawl_run)

        crawler = Crawler(domain=domain_name, max_concurrency=dom.max_concurrency)
        crawl_result = await crawler.crawl()

        async with acquire_transaction() as conn:
            cataloger = Cataloger(conn)
            summary = await cataloger.catalog(
                crawl_result=crawl_result,
                domain_id=dom.id,
                crawl_run_id=crawl_run.id,
            )

            crawl_run_repo = CrawlRunRepository(conn)
            await crawl_run_repo.complete(crawl_run.id)

            domain_repo = DomainRepository(conn)
            dom.last_crawl_at = crawl_run.started_at
            await domain_repo.update(dom)

            from site_monitor.services.scheduler import MonitoringScheduler
            scheduler = MonitoringScheduler()
            scheduled = await scheduler.generate_schedule(dom.id, conn)

        _output({
            "crawl_id": str(crawl_run.id),
            "domain": domain_name,
            "status": "completed",
            "urls_discovered": summary.urls_discovered,
            "urls_new": summary.urls_new,
            "urls_scheduled": scheduled,
            "urls_known": summary.urls_known,
            "errors": summary.errors_count,
        })
    finally:
        await close_pool()


@crawl.command("status")
@click.argument("crawl_id")
def crawl_status(crawl_id: str) -> None:
    """Show crawl status by ID."""
    _run(_crawl_status(crawl_id))


async def _crawl_status(crawl_id: str) -> None:
    from site_monitor.db.connection import acquire_connection, close_pool
    from site_monitor.db.repositories.crawl_run_repo import CrawlRunRepository

    try:
        uid = UUID(crawl_id)
    except ValueError:
        _error("Invalid crawl ID format", "INVALID_INPUT")

    try:
        async with acquire_connection() as conn:
            repo = CrawlRunRepository(conn)
            run = await repo.get_by_id(uid)
            if not run:
                _error("Crawl run not found", "NOT_FOUND")

        _output({
            "crawl_id": str(run.id),
            "domain_id": str(run.domain_id),
            "status": run.status,
            "started_at": str(run.started_at),
            "completed_at": str(run.completed_at) if run.completed_at else None,
            "urls_discovered": run.urls_discovered,
            "urls_new": run.urls_new,
            "urls_known": run.urls_known,
            "errors": run.errors_count,
        })
    finally:
        await close_pool()


# ── Catalog commands ─────────────────────────────────────────────


@main.group()
def catalog() -> None:
    """Query the URL catalog."""


@catalog.command("list")
@click.argument("domain_name")
@click.option("--type", "url_type", default=None, help="Filter by URL type")
@click.option("--tier", "tier", default=None, type=int, help="Filter by priority tier (1-4)")
def catalog_list(domain_name: str, url_type: str | None, tier: int | None) -> None:
    """List cataloged URLs for a domain."""
    _run(_catalog_list(domain_name, url_type, tier))


async def _catalog_list(
    domain_name: str, url_type: str | None, tier: int | None
) -> None:
    from site_monitor.db.connection import acquire_connection, close_pool
    from site_monitor.db.repositories.catalog_repo import CatalogRepository
    from site_monitor.db.repositories.domain_repo import DomainRepository

    try:
        async with acquire_connection() as conn:
            domain_repo = DomainRepository(conn)
            dom = await domain_repo.get_by_name(domain_name)
            if not dom:
                _error(f"Domain '{domain_name}' not found", "NOT_FOUND")

            catalog_repo = CatalogRepository(conn)
            urls = await catalog_repo.get_by_domain(
                dom.id, url_type=url_type, priority_level=tier
            )

        _output([
            {
                "url": u.url,
                "url_type": u.url_type,
                "priority_level": u.priority_level,
                "monitor_frequency": u.monitor_frequency,
                "crawl_depth": u.crawl_depth,
                "status_code": u.status_code,
                "source_page": u.source_page,
                "discovered_at": str(u.discovered_at),
            }
            for u in urls
        ])
    finally:
        await close_pool()


@catalog.command("override")
@click.argument("url")
@click.option("--tier", required=True, type=int, help="Priority tier (1-4)")
def catalog_override(url: str, tier: int) -> None:
    """Override the priority tier for a specific URL."""
    if tier not in (1, 2, 3, 4):
        _error("Tier must be between 1 and 4", "INVALID_INPUT")
    _run(_catalog_override(url, tier))


async def _catalog_override(url: str, tier: int) -> None:
    from site_monitor.db.connection import acquire_transaction, close_pool
    from site_monitor.db.repositories.catalog_repo import CatalogRepository
    from site_monitor.services.classifier import DEFAULT_TIER_FREQUENCIES

    frequency = DEFAULT_TIER_FREQUENCIES[tier]

    try:
        async with acquire_transaction() as conn:
            catalog_repo = CatalogRepository(conn)
            # Find the URL across all domains
            row = await conn.fetchrow(
                "SELECT * FROM cataloged_urls WHERE url = $1", url
            )
            if not row:
                _error(f"URL '{url}' not found in catalog", "NOT_FOUND")

            old_tier = row["priority_level"]
            updated = await catalog_repo.update_priority(
                url_id=row["id"],
                priority_level=tier,
                monitor_frequency=frequency,
                is_override=True,
            )

        _output({
            "url": url,
            "old_tier": old_tier,
            "new_tier": tier,
            "new_frequency": frequency,
        })
    finally:
        await close_pool()


# ── Monitor commands ──────────────────────────────────────────────


@main.group()
def monitor() -> None:
    """Monitor health and results."""


@monitor.command("status")
@click.argument("domain_name")
def monitor_status(domain_name: str) -> None:
    """Show monitoring health metrics for a domain."""
    _run(_monitor_status(domain_name))


async def _monitor_status(domain_name: str) -> None:
    from site_monitor.db.connection import acquire_connection, close_pool
    from site_monitor.db.repositories.domain_repo import DomainRepository
    from site_monitor.db.repositories.result_repo import ResultRepository

    try:
        async with acquire_connection() as conn:
            domain_repo = DomainRepository(conn)
            dom = await domain_repo.get_by_name(domain_name)
            if not dom:
                _error(f"Domain '{domain_name}' not found", "NOT_FOUND")

            result_repo = ResultRepository(conn)
            rates = await result_repo.get_success_rate_by_domain(dom.id)
            tier_rates = await result_repo.get_success_rate_by_tier(dom.id)

            url_count = await conn.fetchval(
                "SELECT COUNT(*) FROM cataloged_urls WHERE domain_id = $1",
                dom.id,
            )

        _output({
            "domain": dom.name,
            "urls_monitored": url_count,
            "success_rate": rates.get("success_rate", 0.0),
            "failure_rate": rates.get("failure_rate", 0.0),
            "total_checks": rates.get("total", 0),
            "by_tier": tier_rates,
        })
    finally:
        await close_pool()


@monitor.command("results")
@click.argument("url")
@click.option("--limit", "limit", default=50, type=int, help="Max results")
@click.option("--since", "since", default=None, help="ISO timestamp filter")
def monitor_results(url: str, limit: int, since: str | None) -> None:
    """Show monitoring history for a URL."""
    _run(_monitor_results(url, limit, since))


async def _monitor_results(url: str, limit: int, since_str: str | None) -> None:
    from datetime import datetime as dt

    from site_monitor.db.connection import acquire_connection, close_pool
    from site_monitor.db.repositories.result_repo import ResultRepository

    since = dt.fromisoformat(since_str) if since_str else None

    try:
        async with acquire_connection() as conn:
            row = await conn.fetchrow(
                "SELECT id FROM cataloged_urls WHERE url = $1", url
            )
            if not row:
                _error(f"URL '{url}' not found in catalog", "NOT_FOUND")

            result_repo = ResultRepository(conn)
            results = await result_repo.get_by_url(row["id"], limit=limit, since=since)

        _output([
            {
                "checked_at": str(r.checked_at),
                "status_code": r.status_code,
                "response_time_ms": r.response_time_ms,
                "error_details": r.error_details,
                "check_type": r.check_type,
                "retry_count": r.retry_count,
            }
            for r in results
        ])
    finally:
        await close_pool()


# ── Service commands ─────────────────────────────────────────────


@main.group()
def service() -> None:
    """Control the monitoring service."""


@service.command("start")
def service_start() -> None:
    """Start the background monitoring service."""
    _run(_service_start())


async def _service_start() -> None:
    import os
    import signal

    from site_monitor.db.connection import close_pool
    from site_monitor.services.scheduler import MonitoringScheduler

    scheduler = MonitoringScheduler()
    stop_event = asyncio.Event()

    def _handle_signal(*_):
        stop_event.set()

    # Register signal handlers for graceful shutdown
    try:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, _handle_signal)
    except (NotImplementedError, AttributeError):
        # Windows doesn't support add_signal_handler for all signals
        pass

    try:
        await scheduler.start()
        _output({"status": "started", "pid": os.getpid()})

        # Run until stopped
        await stop_event.wait()

        await scheduler.stop()
        _output({"status": "stopped"})
    finally:
        await close_pool()


@service.command("stop")
def service_stop() -> None:
    """Stop the background monitoring service (sends SIGTERM)."""
    _output({"status": "stop_requested", "note": "Send SIGTERM to the running service process"})


# ── Web UI ───────────────────────────────────────────────────────


@main.command("web")
@click.option("--host", default="0.0.0.0", help="Bind host")
@click.option("--port", default=8080, type=int, help="Bind port")
def web_start(host: str, port: int) -> None:
    """Start the web dashboard."""
    import uvicorn

    from site_monitor.web.app import app

    click.echo(f"Starting web UI at http://{host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level=settings.log_level.lower())


if __name__ == "__main__":
    main()
