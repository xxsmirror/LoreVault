"""Sitemap discovery with nested Sitemap Index support."""

from __future__ import annotations

import logging
from urllib.parse import urljoin
from xml.etree import ElementTree as ET

from lorevault.frontier.url_utils import normalize_url

logger = logging.getLogger(__name__)

_NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}

# Media types a sitemap / robots document may legally use. We opt the fetcher
# in to these via allowed_content_types so the body-fetch HTML guard is not
# applied to discovery documents.
_XML_CONTENT_TYPES: tuple[str, ...] = (
    "text/xml",
    "application/xml",
    "application/rss+xml",
    "text/plain",
)


class SitemapDiscovery:
    """Discover URLs from sitemap.xml (supports nested Sitemap Index)."""

    def __init__(self, entry_urls: list[str], fetcher=None) -> None:
        self.entry_urls = entry_urls
        self._fetcher = fetcher

    def _fetch_xml(self, url: str) -> str:
        """Fetch a sitemap URL and return raw XML text."""
        if self._fetcher is not None:
            result = self._fetcher.fetch(url, allowed_content_types=_XML_CONTENT_TYPES)
            if not result.ok or not result.html:
                logger.warning("Failed to fetch sitemap %s: %s", url, result.error)
                return ""
            return result.html.decode("utf-8", errors="replace")
        # If no fetcher provided, this is a direct XML string (for testing)
        return url

    def discover(self) -> list[str]:
        """Walk all entry URLs, parse sitemaps (including nested indexes), return normalized URLs."""
        all_urls: list[str] = []
        seen: set[str] = set()

        for entry in self.entry_urls:
            xml_text = self._fetch_xml(entry)
            if not xml_text or not xml_text.strip():
                continue
            try:
                root = ET.fromstring(xml_text)
            except ET.ParseError as exc:
                logger.warning("XML parse error for %s: %s", entry, exc)
                continue

            for elem in root.findall(".//s:url/s:loc", _NS):
                loc = elem.text
                if loc:
                    norm = normalize_url(loc.strip())
                    if norm not in seen:
                        seen.add(norm)
                        all_urls.append(norm)

            # Nested Sitemap Index
            for elem in root.findall(".//s:sitemap/s:loc", _NS):
                sub_url = elem.text
                if sub_url:
                    sub_xml = self._fetch_xml(sub_url.strip())
                    if not sub_xml or not sub_xml.strip():
                        continue
                    try:
                        sub_root = ET.fromstring(sub_xml)
                    except ET.ParseError:
                        continue
                    for url_elem in sub_root.findall(".//s:url/s:loc", _NS):
                        loc = url_elem.text
                        if loc:
                            norm = normalize_url(loc.strip())
                            if norm not in seen:
                                seen.add(norm)
                                all_urls.append(norm)

        return all_urls
