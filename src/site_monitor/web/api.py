from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from pydantic import BaseModel

from site_monitor.db.connection import acquire_connection, acquire_transaction
from site_monitor.db.repositories.catalog_repo import CatalogRepository
from site_monitor.db.repositories.crawl_run_repo import CrawlRunRepository
from site_monitor.db.repositories.domain_repo import DomainRepository
from site_monitor.db.repositories.error_event_repo import ErrorEventRepository
from site_monitor.db.repositories.result_repo import ResultRepository
from site_monitor.logging import get_logger
from site_monitor.models import CrawlRun, Domain
from site_monitor.services.cataloger import Cataloger
from site_monitor.services.crawler import Crawler
from site_monitor.services.reporter import Reporter
from site_monitor.services.scheduler import MonitoringScheduler

logger = get_logger(__name__)
router = APIRouter()


# ── Request models ───────────────────────────────────────────────


class AddDomainRequest(BaseModel):
    domain: str


class OverridePriorityRequest(BaseModel):
    url: str
    tier: int


# ── Helper ───────────────────────────────────────────────────────


def _normalize_domain(domain_name: str) -> str:
    from urllib.parse import urlparse

    parsed = urlparse(
        domain_name if "://" in domain_name else f"https://{domain_name}"
    )
    return (parsed.netloc or parsed.path).strip("/").lower()


# ── Domain endpoints ─────────────────────────────────────────────


@router.get("/domains")
async def list_domains():
    async with acquire_connection() as conn:
        repo = DomainRepository(conn)
        domains = await repo.list_all()
    return [
        {
            "id": str(d.id),
            "name": d.name,
            "is_active": d.is_active,
            "last_crawl_at": str(d.last_crawl_at) if d.last_crawl_at else None,
            "registered_at": str(d.registered_at),
            "max_concurrency": d.max_concurrency,
        }
        for d in domains
    ]


@router.post("/domains")
async def add_domain(req: AddDomainRequest, background_tasks: BackgroundTasks):
    domain_name = _normalize_domain(req.domain)

    async with acquire_transaction() as conn:
        repo = DomainRepository(conn)
        existing = await repo.get_by_name(domain_name)

        if existing and existing.is_active:
            raise HTTPException(400, f"Domain '{domain_name}' already registered")

        if existing and not existing.is_active:
            existing.is_active = True
            await repo.update(existing)
            dom = existing
        else:
            dom = Domain(name=domain_name)
            dom = await repo.create(dom)

    # Run crawl in background so the API responds immediately
    background_tasks.add_task(_run_crawl, domain_name, dom.id, dom.max_concurrency)

    return {
        "id": str(dom.id),
        "name": dom.name,
        "status": "crawl_queued",
    }


async def _run_crawl(domain_name: str, domain_id: UUID, max_concurrency: int):
    """Background task: crawl, catalog, classify, schedule."""
    try:
        async with acquire_transaction() as conn:
            crawl_run_repo = CrawlRunRepository(conn)
            crawl_run = CrawlRun(domain_id=domain_id)
            crawl_run = await crawl_run_repo.create(crawl_run)

        crawler = Crawler(domain=domain_name, max_concurrency=max_concurrency)
        crawl_result = await crawler.crawl()

        async with acquire_transaction() as conn:
            cataloger = Cataloger(conn)
            await cataloger.catalog(
                crawl_result=crawl_result,
                domain_id=domain_id,
                crawl_run_id=crawl_run.id,
            )

            crawl_run_repo = CrawlRunRepository(conn)
            await crawl_run_repo.complete(crawl_run.id)

            domain_repo = DomainRepository(conn)
            dom = await domain_repo.get_by_id(domain_id)
            if dom:
                dom.last_crawl_at = crawl_run.started_at
                await domain_repo.update(dom)

            scheduler = MonitoringScheduler()
            await scheduler.generate_schedule(domain_id, conn)

        logger.info("background_crawl_completed", domain=domain_name)
    except Exception:
        logger.exception("background_crawl_failed", domain=domain_name)


@router.delete("/domains/{domain_name}")
async def remove_domain(domain_name: str):
    domain_name = _normalize_domain(domain_name)
    async with acquire_connection() as conn:
        repo = DomainRepository(conn)
        dom = await repo.get_by_name(domain_name)
        if not dom:
            raise HTTPException(404, f"Domain '{domain_name}' not found")
        await repo.deactivate(dom.id)
    return {"id": str(dom.id), "name": dom.name, "removed": True}


@router.get("/domains/{domain_name}/status")
async def domain_status(domain_name: str):
    domain_name = _normalize_domain(domain_name)
    async with acquire_connection() as conn:
        domain_repo = DomainRepository(conn)
        dom = await domain_repo.get_by_name(domain_name)
        if not dom:
            raise HTTPException(404, f"Domain '{domain_name}' not found")

        catalog_repo = CatalogRepository(conn)
        url_count = await catalog_repo.count_by_domain(dom.id)
        type_counts = await catalog_repo.count_by_type(dom.id)
        type_tier_counts = await catalog_repo.count_by_type_and_tier(dom.id)
        tier_summary = await catalog_repo.count_by_tier(dom.id)

        result_repo = ResultRepository(conn)
        rates = await result_repo.get_success_rate_by_domain(dom.id)
        tier_rates = await result_repo.get_success_rate_by_tier(dom.id)

        crawl_repo = CrawlRunRepository(conn)
        last_crawl = await crawl_repo.get_latest_by_domain(dom.id)
        crawl_stats = await crawl_repo.get_stats_by_domain(dom.id)

    return {
        "domain": dom.name,
        "id": str(dom.id),
        "is_active": dom.is_active,
        "last_crawl_at": str(dom.last_crawl_at) if dom.last_crawl_at else None,
        "url_count": url_count,
        "urls_by_type": type_counts,
        "urls_by_type_and_tier": type_tier_counts,
        "tier_summary": tier_summary,
        "success_rate": rates.get("success_rate", 0.0),
        "failure_rate": rates.get("failure_rate", 0.0),
        "total_checks": rates.get("total", 0),
        "by_tier": tier_rates,
        "crawl_stats": crawl_stats,
        "last_crawl": {
            "id": str(last_crawl.id),
            "status": last_crawl.status,
            "urls_discovered": last_crawl.urls_discovered,
            "urls_new": last_crawl.urls_new,
            "errors": last_crawl.errors_count,
            "started_at": str(last_crawl.started_at),
            "completed_at": str(last_crawl.completed_at) if last_crawl.completed_at else None,
        } if last_crawl else None,
    }


# ── Catalog endpoints ────────────────────────────────────────────


@router.get("/domains/{domain_name}/catalog")
async def catalog_list(
    domain_name: str,
    url_type: str | None = Query(None),
    tier: int | None = Query(None),
):
    domain_name = _normalize_domain(domain_name)
    async with acquire_connection() as conn:
        domain_repo = DomainRepository(conn)
        dom = await domain_repo.get_by_name(domain_name)
        if not dom:
            raise HTTPException(404, f"Domain '{domain_name}' not found")

        catalog_repo = CatalogRepository(conn)
        urls = await catalog_repo.get_by_domain(
            dom.id, url_type=url_type, priority_level=tier
        )

        # Join with monitoring_schedule for next_check_at
        url_ids = [u.id for u in urls]
        schedule_map = {}
        if url_ids:
            rows = await conn.fetch(
                "SELECT url_id, next_check_at FROM monitoring_schedule WHERE url_id = ANY($1)",
                url_ids,
            )
            schedule_map = {r["url_id"]: r["next_check_at"] for r in rows}

    return [
        {
            "id": str(u.id),
            "url": u.url,
            "url_type": u.url_type,
            "status_code": u.status_code,
            "priority_level": u.priority_level,
            "monitor_frequency": u.monitor_frequency,
            "crawl_depth": u.crawl_depth,
            "source_page": u.source_page,
            "last_checked": str(u.last_checked) if u.last_checked else None,
            "next_check_at": str(schedule_map[u.id]) if u.id in schedule_map else None,
            "discovered_at": str(u.discovered_at),
        }
        for u in urls
    ]


@router.post("/domains/{domain_name}/catalog/override")
async def catalog_override(domain_name: str, req: OverridePriorityRequest):
    from site_monitor.services.classifier import DEFAULT_TIER_FREQUENCIES

    if req.tier not in (1, 2, 3, 4):
        raise HTTPException(400, "Tier must be between 1 and 4")

    frequency = DEFAULT_TIER_FREQUENCIES[req.tier]

    async with acquire_transaction() as conn:
        row = await conn.fetchrow(
            "SELECT * FROM cataloged_urls WHERE url = $1", req.url
        )
        if not row:
            raise HTTPException(404, f"URL not found in catalog")

        catalog_repo = CatalogRepository(conn)
        await catalog_repo.update_priority(
            url_id=row["id"],
            priority_level=req.tier,
            monitor_frequency=frequency,
            is_override=True,
        )

    return {
        "url": req.url,
        "old_tier": row["priority_level"],
        "new_tier": req.tier,
        "new_frequency": frequency,
    }


# ── Force recheck endpoints ───────────────────────────────────────

# In-memory progress tracker for active rechecks
_recheck_jobs: dict[str, dict] = {}


class ForceRecheckRequest(BaseModel):
    url_ids: list[str] | None = None  # specific URL IDs
    url_type: str | None = None       # all of a type
    tier: int | None = None           # all of a tier
    all: bool = False                 # every URL


@router.post("/domains/{domain_name}/recheck")
async def force_recheck(
    domain_name: str,
    req: ForceRecheckRequest,
    background_tasks: BackgroundTasks,
):
    """Force immediate HEAD checks on selected URLs."""
    import uuid as _uuid

    domain_name = _normalize_domain(domain_name)

    async with acquire_connection() as conn:
        domain_repo = DomainRepository(conn)
        dom = await domain_repo.get_by_name(domain_name)
        if not dom:
            raise HTTPException(404, f"Domain '{domain_name}' not found")

        # Build the list of URLs to recheck
        if req.url_ids:
            placeholders = ", ".join(f"${i+2}" for i in range(len(req.url_ids)))
            rows = await conn.fetch(
                f"""
                SELECT id, url, monitor_frequency
                FROM cataloged_urls
                WHERE domain_id = $1 AND id::text IN ({placeholders})
                """,
                dom.id,
                *req.url_ids,
            )
        elif req.all:
            rows = await conn.fetch(
                "SELECT id, url, monitor_frequency FROM cataloged_urls WHERE domain_id = $1",
                dom.id,
            )
        else:
            query = "SELECT id, url, monitor_frequency FROM cataloged_urls WHERE domain_id = $1"
            params: list = [dom.id]
            idx = 2
            if req.url_type:
                query += f" AND url_type = ${idx}"
                params.append(req.url_type)
                idx += 1
            if req.tier is not None:
                query += f" AND priority_level = ${idx}"
                params.append(req.tier)
            rows = await conn.fetch(query, *params)

    if not rows:
        raise HTTPException(404, "No URLs matched the recheck criteria")

    url_list = [
        {"id": str(r["id"]), "url": r["url"], "frequency": r["monitor_frequency"]}
        for r in rows
    ]

    job_id = str(_uuid.uuid4())[:8]
    _recheck_jobs[job_id] = {
        "total": len(url_list),
        "completed": 0,
        "succeeded": 0,
        "failed": 0,
        "current_url": "",
        "status": "running",
    }

    background_tasks.add_task(_run_recheck, dom.id, url_list, job_id)

    return {
        "domain": domain_name,
        "urls_queued": len(url_list),
        "job_id": job_id,
        "status": "recheck_queued",
    }


@router.get("/recheck/{job_id}")
async def recheck_progress(job_id: str):
    """Poll recheck progress."""
    job = _recheck_jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Recheck job not found")
    return job


async def _run_recheck(domain_id: UUID, url_list: list[dict], job_id: str):
    """Background task: run HEAD checks on the given URLs."""
    from site_monitor.services.monitor import Monitor

    job = _recheck_jobs[job_id]

    try:
        for item in url_list:
            job["current_url"] = item["url"]
            try:
                async with acquire_transaction() as conn:
                    monitor = Monitor(conn)
                    result = await monitor.check_url(
                        url_id=UUID(item["id"]),
                        url=item["url"],
                        monitor_frequency=item["frequency"],
                        domain_id=domain_id,
                    )
                if result.error_details:
                    job["failed"] += 1
                else:
                    job["succeeded"] += 1
            except Exception:
                job["failed"] += 1
                logger.exception("recheck_url_failed", url=item["url"])
            job["completed"] += 1

        job["status"] = "completed"
        job["current_url"] = ""
        logger.info(
            "force_recheck_completed",
            domain_id=str(domain_id),
            urls_checked=len(url_list),
            succeeded=job["succeeded"],
            failed=job["failed"],
        )
    except Exception:
        job["status"] = "failed"
        logger.exception("force_recheck_failed")

    # Clean up after 5 minutes
    import asyncio
    await asyncio.sleep(300)
    _recheck_jobs.pop(job_id, None)


# ── Crawl endpoints ──────────────────────────────────────────────


@router.post("/domains/{domain_name}/crawl")
async def trigger_crawl(domain_name: str, background_tasks: BackgroundTasks):
    domain_name = _normalize_domain(domain_name)
    async with acquire_connection() as conn:
        domain_repo = DomainRepository(conn)
        dom = await domain_repo.get_by_name(domain_name)
        if not dom:
            raise HTTPException(404, f"Domain '{domain_name}' not found")

    background_tasks.add_task(_run_crawl, domain_name, dom.id, dom.max_concurrency)
    return {"domain": domain_name, "status": "crawl_queued"}


# ── Monitoring endpoints ─────────────────────────────────────────


@router.get("/domains/{domain_name}/monitor")
async def monitor_status(domain_name: str):
    domain_name = _normalize_domain(domain_name)
    async with acquire_connection() as conn:
        domain_repo = DomainRepository(conn)
        dom = await domain_repo.get_by_name(domain_name)
        if not dom:
            raise HTTPException(404, f"Domain '{domain_name}' not found")

        result_repo = ResultRepository(conn)
        rates = await result_repo.get_success_rate_by_domain(dom.id)
        tier_rates = await result_repo.get_success_rate_by_tier(dom.id)

        url_count = await conn.fetchval(
            "SELECT COUNT(*) FROM cataloged_urls WHERE domain_id = $1",
            dom.id,
        )

    return {
        "domain": dom.name,
        "urls_monitored": url_count,
        "success_rate": rates.get("success_rate", 0.0),
        "failure_rate": rates.get("failure_rate", 0.0),
        "total_checks": rates.get("total", 0),
        "by_tier": tier_rates,
    }


@router.get("/domains/{domain_name}/results")
async def monitor_results(
    domain_name: str,
    url: str | None = Query(None),
    limit: int = Query(50),
):
    domain_name = _normalize_domain(domain_name)
    async with acquire_connection() as conn:
        if url:
            row = await conn.fetchrow(
                "SELECT id FROM cataloged_urls WHERE url = $1", url
            )
            if not row:
                raise HTTPException(404, "URL not found")
            result_repo = ResultRepository(conn)
            results = await result_repo.get_by_url(row["id"], limit=limit)
        else:
            # Latest results across the domain
            domain_repo = DomainRepository(conn)
            dom = await domain_repo.get_by_name(domain_name)
            if not dom:
                raise HTTPException(404, f"Domain '{domain_name}' not found")
            results_rows = await conn.fetch(
                """
                SELECT mr.* FROM monitoring_results mr
                JOIN cataloged_urls cu ON mr.url_id = cu.id
                WHERE cu.domain_id = $1
                ORDER BY mr.checked_at DESC
                LIMIT $2
                """,
                dom.id, limit,
            )
            result_repo = ResultRepository(conn)
            results = [result_repo._row_to_result(r) for r in results_rows]

    return [
        {
            "url_id": str(r.url_id),
            "checked_at": str(r.checked_at),
            "status_code": r.status_code,
            "response_time_ms": r.response_time_ms,
            "error_details": r.error_details,
            "check_type": r.check_type,
            "retry_count": r.retry_count,
        }
        for r in results
    ]


# ── Error/Alert endpoints ────────────────────────────────────────


@router.get("/errors")
async def list_errors(domain_name: str | None = Query(None)):
    async with acquire_connection() as conn:
        error_repo = ErrorEventRepository(conn)
        domain_id = None
        if domain_name:
            domain_repo = DomainRepository(conn)
            dom = await domain_repo.get_by_name(_normalize_domain(domain_name))
            if dom:
                domain_id = dom.id

        open_errors = await error_repo.get_all_open(domain_id)
        resolved_today = await error_repo.get_resolved_today(domain_id)
        high_error = await error_repo.get_high_error_urls(domain_id, min_events=3)

    return {
        "open": [
            {
                "id": str(e.id),
                "url": e.url,
                "domain_id": str(e.domain_id),
                "status_code": e.last_status_code,
                "error": e.last_error_details,
                "consecutive_failures": e.consecutive_failures,
                "occurrence_today": e.occurrence_today,
                "since": str(e.started_at),
            }
            for e in open_errors
        ],
        "resolved_today": [
            {
                "id": str(e.id),
                "url": e.url,
                "status_code": e.last_status_code,
                "resolved_at": str(e.resolved_at),
                "total_failures": e.consecutive_failures,
            }
            for e in resolved_today
        ],
        "high_error_urls": high_error,
    }


# ── Report endpoint ──────────────────────────────────────────────


@router.get("/report")
async def daily_report():
    async with acquire_connection() as conn:
        reporter = Reporter(conn)
        return await reporter.generate_daily_report()
