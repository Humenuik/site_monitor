from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

import asyncpg

from site_monitor.db.repositories.catalog_repo import CatalogRepository
from site_monitor.db.repositories.crawl_run_repo import CrawlRunRepository
from site_monitor.logging import get_logger
from site_monitor.models import CatalogedURL
from site_monitor.services.classifier import Classifier
from site_monitor.services.crawler import CrawlResult

logger = get_logger(__name__)


@dataclass
class CatalogSummary:
    """Summary of a cataloging operation."""

    urls_discovered: int
    urls_new: int
    urls_known: int
    errors_count: int


class Cataloger:
    """Persists crawl results to the URL catalog with deduplication."""

    def __init__(self, conn: asyncpg.Connection) -> None:
        self._conn = conn
        self._catalog_repo = CatalogRepository(conn)
        self._crawl_repo = CrawlRunRepository(conn)
        self._classifier = Classifier(conn)

    async def catalog(
        self,
        crawl_result: CrawlResult,
        domain_id: UUID,
        crawl_run_id: UUID,
    ) -> CatalogSummary:
        """Catalog discovered URLs and update crawl run statistics."""
        # Build CatalogedURL objects from crawl results
        catalog_entries = [
            CatalogedURL(
                domain_id=domain_id,
                url=discovered.url,
                url_type=discovered.url_type,
                status_code=discovered.status_code,
                source_page=discovered.source_page,
            )
            for discovered in crawl_result.discovered_urls
        ]

        # Bulk upsert (handles deduplication)
        new_count, known_count = await self._catalog_repo.bulk_upsert(catalog_entries)

        summary = CatalogSummary(
            urls_discovered=len(catalog_entries),
            urls_new=new_count,
            urls_known=known_count,
            errors_count=len(crawl_result.errors),
        )

        # Update crawl run stats
        await self._crawl_repo.update_stats(
            crawl_id=crawl_run_id,
            urls_discovered=summary.urls_discovered,
            urls_new=summary.urls_new,
            urls_known=summary.urls_known,
            errors_count=summary.errors_count,
        )

        logger.info(
            "catalog_upsert_completed",
            urls_total=summary.urls_discovered,
            urls_new=summary.urls_new,
            urls_known=summary.urls_known,
        )

        # Classify newly cataloged URLs
        classification = await self._classifier.classify_domain(domain_id)
        logger.info(
            "classification_completed",
            classified=classification.classified_count,
            skipped_override=classification.skipped_override,
        )

        return summary
