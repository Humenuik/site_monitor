"""HTML link and asset extraction service.

Parses HTML content using selectolax (Lexbor backend) and extracts
all discoverable URLs, classifying each by type.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import urljoin, urlparse

from selectolax.lexbor import LexborHTMLParser


@dataclass(slots=True)
class DiscoveredURL:
    """A URL discovered during HTML parsing.

    Attributes:
        url: The absolute, resolved URL.
        url_type: Classification of the resource
            ("page", "image", "css", "js", "font", "document", "api").
        source_page: The page URL where this link was found.
        status_code: HTTP status from crawl (pages only, None for assets).
    """

    url: str
    url_type: str
    source_page: str
    status_code: int | None = None


# File extensions that map to the "document" url_type
_DOCUMENT_EXTENSIONS: frozenset[str] = frozenset(
    {".pdf", ".doc", ".docx", ".xls", ".xlsx"}
)

# File extensions considered asset types (not pages)
_ASSET_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico", ".bmp",
        ".css", ".js",
        ".woff", ".woff2", ".ttf", ".eot", ".otf",
        ".pdf", ".doc", ".docx", ".xls", ".xlsx",
        ".zip", ".gz", ".tar", ".rar",
        ".mp3", ".mp4", ".avi", ".mov", ".webm",
        ".json", ".xml",
    }
)

# Regex to extract individual URLs from an srcset attribute value
_SRCSET_URL_RE: re.Pattern[str] = re.compile(r"(\S+)\s+[\d.]+[wx]")


class URLParser:
    """Extracts and classifies URLs from HTML content.

    Uses selectolax with the Lexbor backend for fast HTML parsing.
    """

    def __init__(self, domain: str) -> None:
        """Initialize the parser.

        Args:
            domain: The domain used for same-domain checks
                (e.g. "example.com").
        """
        self._domain = domain.lower()

    def parse(self, html: str, source_page: str) -> list[DiscoveredURL]:
        """Parse HTML and extract all discoverable URLs.

        Args:
            html: The raw HTML content string.
            source_page: The URL of the page being parsed (used to
                resolve relative links and as the source_page value).

        Returns:
            A deduplicated list of DiscoveredURL instances.
        """
        tree = LexborHTMLParser(html)
        seen: set[str] = set()
        results: list[DiscoveredURL] = []

        def _add(url: str, url_type: str) -> None:
            resolved = self._resolve(url, source_page)
            if resolved and resolved not in seen:
                seen.add(resolved)
                results.append(
                    DiscoveredURL(
                        url=resolved,
                        url_type=url_type,
                        source_page=source_page,
                    )
                )

        # --- <a href="..."> ---
        for node in tree.css("a[href]"):
            href = node.attributes.get("href", "")
            if href:
                _add(href, self._classify_anchor(href, source_page))

        # --- <img src="..."> and <img srcset="..."> ---
        for node in tree.css("img[src]"):
            src = node.attributes.get("src", "")
            if src:
                _add(src, "image")

        for node in tree.css("img[srcset]"):
            srcset = node.attributes.get("srcset", "")
            for img_url in self._parse_srcset(srcset):
                _add(img_url, "image")

        # --- <link rel="stylesheet"> ---
        for node in tree.css('link[rel="stylesheet"]'):
            href = node.attributes.get("href", "")
            if href:
                _add(href, "css")

        # --- <link rel="preload" as="font"> ---
        for node in tree.css('link[rel="preload"][as="font"]'):
            href = node.attributes.get("href", "")
            if href:
                _add(href, "font")

        # --- <script src="..."> ---
        for node in tree.css("script[src]"):
            src = node.attributes.get("src", "")
            if src:
                _add(src, "js")

        return results

    # ------------------------------------------------------------------
    # Classification helpers
    # ------------------------------------------------------------------

    def _classify_anchor(self, href: str, source_page: str) -> str:
        """Classify an anchor href into a url_type.

        Order of checks:
        1. API paths or .json extension -> "api"
        2. Document extensions -> "document"
        3. Asset extensions -> detected type
        4. Same-domain, non-asset -> "page"
        5. External links -> "page"
        """
        resolved = self._resolve(href, source_page)
        if not resolved:
            return "page"

        parsed = urlparse(resolved)
        path_lower = parsed.path.lower()
        ext = PurePosixPath(path_lower).suffix

        # API detection
        if "/api/" in path_lower or ext == ".json":
            return "api"

        # Document detection
        if ext in _DOCUMENT_EXTENSIONS:
            return "document"

        # Other known asset extensions
        if ext in _ASSET_EXTENSIONS:
            return self._type_from_extension(ext)

        return "page"

    @staticmethod
    def _type_from_extension(ext: str) -> str:
        """Map a file extension to a url_type."""
        if ext in {".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico", ".bmp"}:
            return "image"
        if ext == ".css":
            return "css"
        if ext == ".js":
            return "js"
        if ext in {".woff", ".woff2", ".ttf", ".eot", ".otf"}:
            return "font"
        if ext in _DOCUMENT_EXTENSIONS:
            return "document"
        if ext == ".json":
            return "api"
        # Catch-all for remaining asset extensions
        return "page"

    # ------------------------------------------------------------------
    # URL resolution helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve(url: str, base: str) -> str:
        """Resolve a potentially relative URL against a base URL.

        Skips mailto:, tel:, javascript:, and data: URIs.

        Returns:
            The absolute URL string, or empty string if the URL
            should be skipped.
        """
        url = url.strip()
        if not url:
            return ""

        # Skip non-HTTP schemes
        lower = url.lower()
        if lower.startswith(("mailto:", "tel:", "javascript:", "data:", "#")):
            return ""

        return urljoin(base, url)

    @staticmethod
    def _parse_srcset(srcset: str) -> list[str]:
        """Extract individual URLs from an HTML srcset attribute.

        Handles both width (w) and pixel-density (x) descriptors.

        Args:
            srcset: The raw srcset attribute value.

        Returns:
            A list of URL strings.
        """
        urls: list[str] = []
        for candidate in srcset.split(","):
            candidate = candidate.strip()
            if not candidate:
                continue
            parts = candidate.split()
            if parts:
                urls.append(parts[0])
        return urls

    def _is_same_domain(self, url: str) -> bool:
        """Check if a resolved URL belongs to the configured domain."""
        parsed = urlparse(url)
        host = parsed.netloc.lower().split(":")[0]
        return host == self._domain or host.endswith(f".{self._domain}")
