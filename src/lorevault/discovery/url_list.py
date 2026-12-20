"""Static URL list discovery — import a pre-defined list of URLs."""

from __future__ import annotations

from lorevault.frontier.url_utils import normalize_url


class UrlListDiscovery:
    """Pass through a static list of URLs (after normalization and dedup)."""

    def __init__(self, entry_urls: list[str]) -> None:
        self.entry_urls = entry_urls

    def discover(self) -> list[str]:
        """Return normalized, deduplicated URLs from the configured entry_urls."""
        seen: set[str] = set()
        result: list[str] = []
        for url in self.entry_urls:
            norm = normalize_url(url)
            if norm not in seen:
                seen.add(norm)
                result.append(norm)
        return result
