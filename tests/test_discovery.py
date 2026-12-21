"""Tests for discovery layer: sitemap, list_page, url_list (all offline via MockTransport)."""

from __future__ import annotations

import httpx
import pytest

from lorevault.discovery.list_page import ListPageDiscovery
from lorevault.discovery.sitemap import SitemapDiscovery
from lorevault.discovery.url_list import UrlListDiscovery


class _FakeFetcher:
    def __init__(self, results: list) -> None:
        self._results = list(results)


    def fetch(self, url: str, **kwargs: object) -> object:
        if self._results:
            return self._results.pop(0)
        from lorevault.fetcher.base import FetchResult
        return FetchResult(url=url, status_code=200, html=b"", error="no more responses")


SITEMAP_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.com/2025/03/post-a</loc></url>
  <url><loc>https://example.com/2025/03/post-b</loc></url>
  <url><loc>https://example.com/2025/02/post-c</loc></url>
</urlset>"""

SITEMAP_INDEX_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://example.com/sitemap-posts.xml</loc></sitemap>
</sitemapindex>"""

NESTED_SITEMAP_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.com/2025/03/nested-a</loc></url>
  <url><loc>https://example.com/2025/02/nested-b</loc></url>
</urlset>"""


class TestSitemapDiscovery:
    def test_parses_flat_sitemap(self):
        from lorevault.fetcher.base import FetchResult
        fetcher = _FakeFetcher([FetchResult(url="s", status_code=200, html=SITEMAP_XML, headers={"content-type": "text/xml"})])
        disc = SitemapDiscovery(entry_urls=["https://example.com/sitemap.xml"], fetcher=fetcher)
        urls = disc.discover()
        assert len(urls) == 3
        assert "https://example.com/2025/03/post-a" in urls
    def test_parses_nested_sitemap_index(self):
        from lorevault.fetcher.base import FetchResult
        fetcher = _FakeFetcher([
            FetchResult(url="i", status_code=200, html=SITEMAP_INDEX_XML, headers={"content-type": "text/xml"}),
            FetchResult(url="n", status_code=200, html=NESTED_SITEMAP_XML, headers={"content-type": "text/xml"}),
        ])
        disc = SitemapDiscovery(entry_urls=["https://example.com/sitemap-index.xml"], fetcher=fetcher)
        urls = disc.discover()
        assert "https://example.com/2025/03/nested-a" in urls
        assert "https://example.com/2025/02/nested-b" in urls
    def test_dedup_in_sitemap(self):
        from lorevault.fetcher.base import FetchResult
        fetcher = _FakeFetcher([FetchResult(url="s", status_code=200, html=SITEMAP_XML, headers={"content-type": "text/xml"})])
        disc = SitemapDiscovery(entry_urls=["https://example.com/sitemap.xml"], fetcher=fetcher)
        urls = disc.discover()
        assert len(urls) == 3

    def test_sitemap_fetch_passes_xml_content_types(self):
        # Sitemap discovery must opt the fetcher in to XML media types,
        # otherwise the body-fetch HTML guard rejects text/xml sitemaps.
        from lorevault.fetcher.base import FetchResult

        seen_kwargs: list[dict] = []

        class _RecordingFetcher:
            def fetch(self, url, **kwargs):
                seen_kwargs.append(kwargs)
                return FetchResult(url=url, status_code=200, html=SITEMAP_XML,
                                   headers={"content-type": "text/xml"})

        disc = SitemapDiscovery(entry_urls=["https://example.com/sitemap.xml"], fetcher=_RecordingFetcher())
        disc.discover()
        assert seen_kwargs, "fetcher.fetch was never called"
        allowed = seen_kwargs[0].get("allowed_content_types")
        assert allowed is not None
        assert "text/xml" in allowed
        assert "application/xml" in allowed


LIST_PAGE_HTML = b"""<html><body>
<article><h2><a href="/2025/03/article-one">Article One</a></h2></article>
<article><h2><a href="/2025/03/article-two">Article Two</a></h2></article>
<a class="next-page" href="/page/2/">Next</a>
</body></html>"""

LIST_PAGE_2_HTML = b"""<html><body>
<article><h2><a href="/2025/03/article-three">Article Three</a></h2></article>
</body></html>"""


class TestListPageDiscovery:
    def test_extracts_links_via_css_selector(self):
        from lorevault.fetcher.base import FetchResult
        fetcher = _FakeFetcher([FetchResult(url="l", status_code=200, html=LIST_PAGE_HTML, headers={"content-type": "text/html"})])
        disc = ListPageDiscovery(entry_urls=["https://example.com/blog"], link_selector="article h2 a", next_page_selector="a.next-page", max_discovery_pages=5, fetcher=fetcher)
        urls = disc.discover()
        assert any("article-one" in u for u in urls)
        assert any("article-two" in u for u in urls)
    def test_pagination_respects_max_pages(self):
        from lorevault.fetcher.base import FetchResult
        fetcher = _FakeFetcher([
            FetchResult(url="p1", status_code=200, html=LIST_PAGE_HTML, headers={"content-type": "text/html"}),
            FetchResult(url="p2", status_code=200, html=LIST_PAGE_2_HTML, headers={"content-type": "text/html"}),
        ])
        disc = ListPageDiscovery(entry_urls=["https://example.com/blog"], link_selector="article h2 a", next_page_selector="a.next-page", max_discovery_pages=2, fetcher=fetcher)
        urls = disc.discover()
        assert any("article-one" in u for u in urls)
        assert any("article-three" in u for u in urls)
    def test_no_pagination_stops_after_first_page(self):
        from lorevault.fetcher.base import FetchResult
        fetcher = _FakeFetcher([FetchResult(url="p1", status_code=200, html=LIST_PAGE_HTML, headers={"content-type": "text/html"})])
        disc = ListPageDiscovery(entry_urls=["https://example.com/blog"], link_selector="article h2 a", next_page_selector=None, max_discovery_pages=5, fetcher=fetcher)
        urls = disc.discover()
        assert any("article-one" in u for u in urls)
        assert not any("article-three" in u for u in urls)
    def test_max_discovery_pages_limits_follow(self):
        from lorevault.fetcher.base import FetchResult
        fetcher = _FakeFetcher([FetchResult(url="p1", status_code=200, html=LIST_PAGE_HTML, headers={"content-type": "text/html"})])
        disc = ListPageDiscovery(entry_urls=["https://example.com/blog"], link_selector="article h2 a", next_page_selector="a.next-page", max_discovery_pages=1, fetcher=fetcher)
        urls = disc.discover()
        assert any("article-one" in u for u in urls)
        assert not any("article-three" in u for u in urls)


class TestUrlListDiscovery:
    def test_returns_normalized_unique_urls(self):
        disc = UrlListDiscovery(entry_urls=[
            "https://example.com/page-a",
            "https://EXAMPLE.com/page-a#frag",
            "https://example.com/page-b?utm_source=x",
        ])
        urls = disc.discover()
        assert len(urls) == 2
        assert any("page-a" in u for u in urls)
        assert any("page-b" in u for u in urls)
    def test_empty_list(self):
        disc = UrlListDiscovery(entry_urls=[])
        assert disc.discover() == []
    def test_preserves_order(self):
        disc = UrlListDiscovery(entry_urls=[
            "https://example.com/z",
            "https://example.com/a",
            "https://example.com/m",
        ])
        urls = disc.discover()
        assert urls == ["https://example.com/z", "https://example.com/a", "https://example.com/m"]
