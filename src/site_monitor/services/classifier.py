from __future__ import annotations

import re
from dataclasses import dataclass
from uuid import UUID

import asyncpg

from site_monitor.db.repositories.catalog_repo import CatalogRepository
from site_monitor.models import CatalogedURL

# Default tier-to-frequency mapping (seconds)
DEFAULT_TIER_FREQUENCIES: dict[int, int] = {
    1: 600,     # 10 minutes
    2: 3_600,   # 1 hour
    3: 43_200,  # 12 hours
    4: 86_400,  # 24 hours
}

# URL path patterns for tier classification
TIER_1_PATTERNS = [
    re.compile(r"^https?://[^/]+/?$"),          # homepage
    re.compile(r"/category/", re.IGNORECASE),
    re.compile(r"/categories/", re.IGNORECASE),
    re.compile(r"/nav/", re.IGNORECASE),
    re.compile(r"/checkout/", re.IGNORECASE),
    re.compile(r"/cart/", re.IGNORECASE),
]

TIER_2_PATTERNS = [
    re.compile(r"/product/", re.IGNORECASE),
    re.compile(r"/products/", re.IGNORECASE),
    re.compile(r"/article/", re.IGNORECASE),
    re.compile(r"/articles/", re.IGNORECASE),
    re.compile(r"/blog/", re.IGNORECASE),
    re.compile(r"/landing/", re.IGNORECASE),
    re.compile(r"/page/", re.IGNORECASE),
]


@dataclass
class ClassificationResult:
    """Result of classifying a batch of URLs."""

    classified_count: int
    skipped_override: int


class Classifier:
    """Assigns priority tiers and monitoring frequencies to cataloged URLs."""

    def __init__(
        self,
        conn: asyncpg.Connection,
        tier_frequencies: dict[int, int] | None = None,
    ) -> None:
        self._catalog_repo = CatalogRepository(conn)
        self._tier_frequencies = tier_frequencies or DEFAULT_TIER_FREQUENCIES

    async def classify_domain(self, domain_id: UUID) -> ClassificationResult:
        """Classify all non-overridden URLs for a domain."""
        urls = await self._catalog_repo.get_unclassified(domain_id)
        skipped = 0
        updates: list[tuple[UUID, int, int]] = []

        for url in urls:
            if url.is_override:
                skipped += 1
                continue

            tier, frequency = self._score(url)
            updates.append((url.id, tier, frequency))

        if updates:
            await self._catalog_repo.batch_update_priority(updates)

        return ClassificationResult(
            classified_count=len(updates),
            skipped_override=skipped,
        )

    def _score(self, url: CatalogedURL) -> tuple[int, int]:
        """Score a URL and return (priority_level, monitor_frequency)."""
        # ── HTML Pages ──────────────────────────────────────────
        if url.url_type == "page":
            return self._score_page(url)

        # ── Assets ──────────────────────────────────────────────

        # Tier 2: Critical assets (CSS/JS break page rendering)
        if url.url_type in ("css", "js") and url.crawl_depth <= 2:
            return 2, self._tier_frequencies[2]

        # Tier 3: Standard assets
        if url.url_type in ("css", "js"):
            return 3, self._tier_frequencies[3]
        if url.url_type == "font":
            return 3, self._tier_frequencies[3]

        # Tier 4: Low-priority assets and deep content
        if url.url_type == "image":
            return 4, self._tier_frequencies[4]
        if url.url_type in ("document", "api"):
            return 4, self._tier_frequencies[4]
        if url.crawl_depth > 3:
            return 4, self._tier_frequencies[4]

        # Default: Tier 3
        return 3, self._tier_frequencies[3]

    def _score_page(self, url: CatalogedURL) -> tuple[int, int]:
        """Score an HTML page by depth and URL pattern."""
        # Tier 1: Homepage
        if url.crawl_depth == 0:
            return 1, self._tier_frequencies[1]

        # Tier 1: Critical pattern match at any depth
        for pattern in TIER_1_PATTERNS:
            if pattern.search(url.url):
                return 1, self._tier_frequencies[1]

        # Tier 1: Top-level navigation (depth 1)
        if url.crawl_depth == 1:
            return 1, self._tier_frequencies[1]

        # Tier 2: Important pattern match at any depth
        for pattern in TIER_2_PATTERNS:
            if pattern.search(url.url):
                return 2, self._tier_frequencies[2]

        # Tier 2: Shallow content (depth 2-3)
        if url.crawl_depth <= 3:
            return 2, self._tier_frequencies[2]

        # Tier 3: Mid-depth pages (depth 4-6)
        if url.crawl_depth <= 6:
            return 3, self._tier_frequencies[3]

        # Tier 4: Deep/archived pages (depth 7+)
        return 4, self._tier_frequencies[4]
