"""List-page discovery using CSS selectors with pagination support."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from lorevault.frontier.url_utils import normalize_url

logger = logging.getLogger(__name__)


class ListPageDiscovery:
    """Discover article URLs by extracting links from a list page using CSS selectors."""

    def __init__(
        self,
        entry_urls: list[str],
        link_selector: str,
        next_page_selector: str | None = None,
        max_discovery_pages: int = 5,
        fetcher: Any | None = None,
    ) -> None:
        self.entry_urls = entry_urls
        self.link_selector = link_selector
        self.next_page_selector = next_page_selector
        self.max_discovery_pages = max_discovery_pages
        self._fetcher = fetcher

    def _fetch_html(self, url: str) -> str:
        """Fetch a page and return its HTML text."""
        if self._fetcher is not None:
            result = self._fetcher.fetch(url)
            if not result.ok or not result.html:
                logger.warning("Failed to fetch list page %s: %s", url, result.error)
                return ""
            return result.html.decode("utf-8", errors="replace")
        return url

    def discover(self) -> list[str]:
        """Walk entry URLs, extract article links via CSS selector, follow next-page links up to max_discovery_pages."""
        all_urls: list[str] = []
        seen: set[str] = set()

        for entry_url in self.entry_urls:
            current_url: str | None = entry_url
            pages_visited = 0

            while current_url and pages_visited < self.max_discovery_pages:
                html_text = self._fetch_html(current_url)
                if not html_text:
                    break

                soup = BeautifulSoup(html_text, "lxml")
                # Extract article links
                for a in soup.select(self.link_selector):
                    href = a.get("href")
                    if href:
                        full_url = urljoin(current_url, href)
                        norm = normalize_url(full_url)
                        if norm not in seen:
                            seen.add(norm)
                            all_urls.append(norm)

                # Follow next-page link
                if self.next_page_selector:
                    next_link = soup.select_one(self.next_page_selector)
                    if next_link:
                        next_href = next_link.get("href")
                        if next_href:
                            current_url = urljoin(current_url, next_href)
                            pages_visited += 1
                            continue
                break  # No next page or no selector

        return all_urls
