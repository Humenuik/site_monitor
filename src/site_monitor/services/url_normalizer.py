"""URL normalization and domain comparison utilities.

Wraps w3lib's canonicalize_url and provides helpers for
consistent URL handling throughout the crawler.
"""

from __future__ import annotations

from urllib.parse import urlparse

from w3lib.url import canonicalize_url


class URLNormalizer:
    """Normalizes URLs and compares domains.

    Uses w3lib's canonicalize_url under the hood with fragment
    removal and scheme normalization applied on top.
    """

    @staticmethod
    def normalize(url: str) -> str:
        """Normalize a URL to a canonical form.

        Applies the following transformations:
        - Canonicalize via w3lib (query-param sorting, encoding, etc.)
        - Remove fragment identifiers (#...)
        - Lowercase the scheme and host
        - Strip trailing slashes from the path (unless root)

        Args:
            url: The raw URL string.

        Returns:
            The normalized URL string.
        """
        url = url.strip()
        if not url:
            return ""

        # Ensure scheme is present so urlparse works correctly
        if not url.startswith(("http://", "https://", "//")):
            url = f"https://{url}"

        # w3lib handles encoding, query sorting, and basic normalization
        canonical = canonicalize_url(url, keep_fragments=False)

        # Further normalize scheme and host casing
        parsed = urlparse(canonical)
        scheme = parsed.scheme.lower() or "https"
        netloc = parsed.netloc.lower()
        path = parsed.path

        # Strip trailing slash unless it is the root path
        if path != "/" and path.endswith("/"):
            path = path.rstrip("/")

        # Reconstruct with normalized components
        normalized = f"{scheme}://{netloc}{path}"
        if parsed.query:
            normalized = f"{normalized}?{parsed.query}"

        return normalized

    @staticmethod
    def is_same_domain(url: str, domain: str) -> bool:
        """Check whether a URL belongs to the given domain.

        The comparison is case-insensitive and matches both the exact
        domain and any subdomain (e.g. ``www.example.com`` matches
        ``example.com``).

        Args:
            url: The URL to check.
            domain: The domain to compare against (e.g. "example.com").

        Returns:
            True if the URL's host matches or is a subdomain of *domain*.
        """
        parsed = urlparse(url)
        host = parsed.netloc.lower().split(":")[0]  # strip port
        domain = domain.lower().strip()

        if not host or not domain:
            return False

        return host == domain or host.endswith(f".{domain}")
