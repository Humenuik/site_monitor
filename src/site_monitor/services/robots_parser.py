"""Service for fetching and parsing robots.txt files.

Fetches robots.txt for a given domain using httpx and parses it
with protego to determine crawl permissions and delays.
"""

from __future__ import annotations

import logging
from urllib.parse import urlparse

import httpx
from protego import Protego

logger = logging.getLogger(__name__)


class RobotsParser:
    """Fetches and parses robots.txt for a domain.

    If the robots.txt cannot be fetched (missing, network error, or
    non-2xx status), the parser defaults to allowing all URLs with
    no crawl delay.
    """

    def __init__(self) -> None:
        self._parser: Protego | None = None
        self._domain: str = ""
        self._loaded: bool = False

    @property
    def loaded(self) -> bool:
        """Whether a robots.txt has been successfully loaded."""
        return self._loaded

    async def fetch(
        self,
        domain: str,
        client: httpx.AsyncClient | None = None,
        *,
        timeout: float = 10.0,
    ) -> None:
        """Fetch and parse robots.txt for the given domain.

        Args:
            domain: The domain to fetch robots.txt for (e.g. "example.com").
            client: Optional existing httpx client to reuse.
            timeout: HTTP request timeout in seconds.
        """
        self._domain = domain
        scheme = "https"
        robots_url = f"{scheme}://{domain}/robots.txt"

        try:
            if client:
                response = await client.get(robots_url)
            else:
                async with httpx.AsyncClient(
                    follow_redirects=True,
                    timeout=timeout,
                ) as _client:
                    response = await _client.get(robots_url)

            if response.status_code == 200:
                self._parser = Protego.parse(response.text)
                self._loaded = True
                logger.info("Parsed robots.txt for %s", domain)
            else:
                logger.warning(
                    "robots.txt returned status %d for %s; treating as allow-all",
                    response.status_code,
                    domain,
                )
                self._parser = None
                self._loaded = False

        except httpx.HTTPError as exc:
            logger.warning(
                "Failed to fetch robots.txt for %s: %s; treating as allow-all",
                domain,
                exc,
            )
            self._parser = None
            self._loaded = False

    def is_allowed(self, url: str, user_agent: str) -> bool:
        """Check whether the given URL is allowed for the user agent.

        If no robots.txt was loaded, all URLs are considered allowed.

        Args:
            url: The full URL to check.
            user_agent: The user-agent string to check against.

        Returns:
            True if crawling is permitted, False otherwise.
        """
        if self._parser is None:
            return True

        return self._parser.can_fetch(url, user_agent)

    def crawl_delay(self, user_agent: str = "*") -> float | None:
        """Return the crawl-delay directive for the given user agent.

        Args:
            user_agent: The user-agent string to look up.

        Returns:
            The crawl delay in seconds, or None if not specified.
        """
        if self._parser is None:
            return None

        delay = self._parser.crawl_delay(user_agent)
        if delay is not None:
            return float(delay)
        return None

    def sitemaps(self) -> list[str]:
        """Return sitemap URLs declared in robots.txt.

        Returns:
            A list of sitemap URL strings, empty if none found.
        """
        if self._parser is None:
            return []

        return list(self._parser.sitemaps)

    @staticmethod
    def _extract_domain(url: str) -> str:
        """Extract the domain from a URL string."""
        parsed = urlparse(url)
        return parsed.netloc or parsed.path
