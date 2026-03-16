from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field

import httpx

from site_monitor.config import settings
from site_monitor.logging import get_logger
from site_monitor.services.robots_parser import RobotsParser
from site_monitor.services.url_normalizer import URLNormalizer
from site_monitor.services.url_parser import DiscoveredURL, URLParser

logger = get_logger(__name__)


@dataclass
class CrawlResult:
    """Aggregated result of a domain crawl."""

    domain: str
    discovered_urls: list[DiscoveredURL] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    pages_fetched: int = 0


class Crawler:
    """Async BFS crawler that discovers all pages and assets on a domain."""

    def __init__(
        self,
        domain: str,
        max_concurrency: int | None = None,
        user_agent: str | None = None,
    ) -> None:
        self._domain = domain
        self._max_concurrency = max_concurrency or settings.default_concurrency
        self._user_agent = user_agent or settings.user_agent
        self._normalizer = URLNormalizer()
        self._parser = URLParser(domain)
        self._robots: RobotsParser | None = None

    async def crawl(self) -> CrawlResult:
        """Perform a full BFS crawl of the domain. Returns all discovered URLs."""
        import time as _time

        crawl_start = _time.monotonic()
        logger.info("crawl_started", domain=self._domain)

        result = CrawlResult(domain=self._domain)
        seen_urls: set[str] = set()
        discovered: dict[str, DiscoveredURL] = {}
        semaphore = asyncio.Semaphore(self._max_concurrency)

        homepage = f"https://{self._domain}/"
        homepage = self._normalizer.normalize(homepage)

        # Fetch and parse robots.txt
        self._robots = RobotsParser()
        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=httpx.Timeout(float(settings.head_request_timeout), connect=5.0),
            headers={"User-Agent": self._user_agent},
            http2=True,
        ) as client:
            await self._robots.fetch(self._domain, client)

            # BFS queue: (url, depth, source_page)
            queue: deque[tuple[str, int, str | None]] = deque()
            queue.append((homepage, 0, None))
            seen_urls.add(homepage)

            # Add homepage as a discovered page
            homepage_url = DiscoveredURL(
                url=homepage, url_type="page", source_page=None
            )
            discovered[homepage] = homepage_url

            async def fetch_page(
                url: str, depth: int, source_page: str | None
            ) -> list[tuple[str, int, str | None]]:
                """Fetch a single page and return new URLs to enqueue."""
                new_to_enqueue: list[tuple[str, int, str | None]] = []
                async with semaphore:
                    try:
                        response = await client.get(url)
                        status = response.status_code

                        # Record status code on the discovered URL
                        if url in discovered:
                            discovered[url].status_code = status

                        # Retryable status codes — back off and retry
                        retryable = {408, 429, 500, 502, 503, 504}
                        if status in retryable:
                            for attempt in range(1, 3):
                                delay = 2 ** attempt
                                await asyncio.sleep(delay)
                                response = await client.get(url)
                                status = response.status_code
                                if url in discovered:
                                    discovered[url].status_code = status
                                if status < 400:
                                    break

                        # 4xx/5xx after retries — record error, don't parse
                        if status >= 400:
                            result.errors.append(
                                f"HTTP {status} at {url}"
                            )
                            return new_to_enqueue

                        content_type = response.headers.get("content-type", "")

                        if "text/html" not in content_type:
                            return new_to_enqueue

                        result.pages_fetched += 1
                        html = response.text

                        # Parse and extract links/assets
                        extracted = self._parser.parse(
                            html=html,
                            source_page=url,
                        )

                        for item in extracted:
                            normalized = self._normalizer.normalize(item.url)

                            # Skip external domains
                            if not self._normalizer.is_same_domain(
                                normalized, self._domain
                            ):
                                continue

                            # Skip robots-disallowed
                            if not self._robots.is_allowed(
                                normalized, self._user_agent
                            ):
                                continue

                            # Deduplicate
                            if normalized in discovered:
                                continue

                            discovered_url = DiscoveredURL(
                                url=normalized,
                                url_type=item.url_type,
                                source_page=url,
                            )
                            discovered[normalized] = discovered_url

                            # Only enqueue pages for further crawling
                            if item.url_type == "page" and normalized not in seen_urls:
                                seen_urls.add(normalized)
                                new_to_enqueue.append(
                                    (normalized, depth + 1, url)
                                )

                    except httpx.HTTPError as exc:
                        result.errors.append(f"Error fetching {url}: {exc}")
                    except Exception as exc:
                        result.errors.append(f"Unexpected error at {url}: {exc}")

                return new_to_enqueue

            # BFS with bounded concurrency
            while queue:
                # Process batch from queue
                batch_size = min(len(queue), self._max_concurrency)
                batch = [queue.popleft() for _ in range(batch_size)]

                tasks = [
                    asyncio.create_task(fetch_page(url, depth, source))
                    for url, depth, source in batch
                ]

                results_list = await asyncio.gather(*tasks, return_exceptions=True)

                for task_result in results_list:
                    if isinstance(task_result, Exception):
                        result.errors.append(f"Task error: {task_result}")
                        continue
                    for new_url, new_depth, new_source in task_result:
                        queue.append((new_url, new_depth, new_source))

            # ── Asset verification phase ─────────────────────────
            # HEAD request every non-page URL to get initial status codes
            assets = [
                url_obj for url_obj in discovered.values()
                if url_obj.url_type != "page" and url_obj.status_code is None
            ]

            if assets:
                logger.info(
                    "asset_verification_started",
                    domain=self._domain,
                    assets_count=len(assets),
                )

                async def verify_asset(asset: DiscoveredURL) -> None:
                    async with semaphore:
                        try:
                            resp = await client.head(asset.url)
                            asset.status_code = resp.status_code
                        except httpx.HTTPError:
                            asset.status_code = None
                        except Exception:
                            asset.status_code = None

                verify_tasks = [
                    asyncio.create_task(verify_asset(a))
                    for a in assets
                ]
                await asyncio.gather(*verify_tasks, return_exceptions=True)

                verified = sum(1 for a in assets if a.status_code is not None)
                logger.info(
                    "asset_verification_completed",
                    domain=self._domain,
                    verified=verified,
                    failed=len(assets) - verified,
                )

        # Assign crawl depths to discovered URLs
        result.discovered_urls = list(discovered.values())

        duration = _time.monotonic() - crawl_start
        logger.info(
            "crawl_completed",
            domain=self._domain,
            pages_fetched=result.pages_fetched,
            urls_discovered=len(result.discovered_urls),
            errors=len(result.errors),
            duration_seconds=round(duration, 2),
        )
        return result
