"""Offline tests for incremental refresh (--refresh), image localization, and
the Playwright fetcher slot. No network access: all fetchers are fakes or the
Playwright import guard is exercised directly.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from lorevault.config.models import SiteConfig
from lorevault.extractor.html_extractor import HtmlExtractor
from lorevault.fetcher.base import FetchResult
from lorevault.frontier.db import FrontierDB
from lorevault.runner import CrawlRunner
from lorevault.storage.markdown_store import MarkdownStore

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SAMPLE_HTML = (FIXTURES / "sample_article.html").read_text(encoding="utf-8")

URL = "https://example.com/2025/03/post-0"
IMAGE_HTML = (FIXTURES / "sample_with_image.html").read_text(encoding="utf-8")


def make_cfg(**overrides) -> SiteConfig:
    data = {
        "site_id": "inc_site",
        "name": "Incremental Site",
        "base_url": "https://example.com",
        "allowed_domains": ["example.com"],
        "max_pages_per_run": 10,
        "discovery": {"mode": "url_list", "entry_urls": [URL]},
        "extractor": {"mode": "auto", "preserve_embed_links": True},
    }
    data.update(overrides)
    return SiteConfig.model_validate(data)


class RefreshFetcher:
    """Configurable fake fetcher for refresh scenarios."""

    def __init__(self, status=200, html=SAMPLE_HTML,
                 etag="W/abc", last_modified="Wed, 21 Oct 2015 07:28:00 GMT"):
        self.status = status
        self.html = html
        self.etag = etag
        self.last_modified = last_modified
        self.calls: list[dict] = []

    def fetch(self, url, **kwargs):
        self.calls.append({"url": url, "if_none_match": kwargs.get("if_none_match"),
                           "if_modified_since": kwargs.get("if_modified_since")})
        headers = {"content-type": "text/html", "date": "2026-12-21T00:00:00Z",
                   "etag": self.etag, "last-modified": self.last_modified}
        return FetchResult(url=url, status_code=self.status,
                           html=self.html.encode("utf-8"), headers=headers)


def make_runner(tmp_path, cfg, fetcher):
    db = FrontierDB(tmp_path / "lorevault.db")
    output = tmp_path / "output"
    runner = CrawlRunner(
        cfg=cfg, db=db, fetcher=fetcher, output_dir=output,
        robots_gate=None, breaker=None,
        extractor=HtmlExtractor(mode="auto", preserve_embed_links=True),
        store=MarkdownStore(output), install_signal_handler=False,
    )
    return runner, db


class TestRefresh304:
    def test_304_counts_as_unchanged_and_skips_write(self, tmp_path):
        cfg = make_cfg()
        db = FrontierDB(tmp_path / "lorevault.db")
        uh = hashlib.sha256(URL.encode()).hexdigest()
        db.upsert_document({
            "url_hash": uh, "site_id": "inc_site", "url": URL,
            "title": "Old", "content_hash": "x" * 64, "etag": "W/abc",
            "last_modified": "Wed, 21 Oct 2015 07:28:00 GMT",
            "file_path": "inc_site/2025/03/post-0_abc.md", "word_count": 10,
            "fetched_at": "2026-01-01T00:00:00Z",
        })
        db.close()

        fetcher = RefreshFetcher(status=304)
        runner, _ = make_runner(tmp_path, cfg, fetcher)
        summary = runner.run(refresh=True)

        assert summary.pages_unchanged == 1
        assert summary.pages_saved == 0
        # A 304 transfers no body, so it is not counted as a fetched page
        assert summary.pages_fetched == 0
        assert fetcher.calls[0]["if_none_match"] == "W/abc"
        assert fetcher.calls[0]["if_modified_since"] == "Wed, 21 Oct 2015 07:28:00 GMT"
        assert not list((tmp_path / "output").rglob("*.md"))


class TestRefreshContentHash:
    def test_200_same_hash_skips_rewrite(self, tmp_path):
        cfg = make_cfg()
        runner, _ = make_runner(tmp_path, cfg, RefreshFetcher())
        runner.run(max_pages=1)
        first = next((tmp_path / "output").rglob("*.md")).read_text(encoding="utf-8")

        runner2, _ = make_runner(tmp_path, cfg, RefreshFetcher())
        summary = runner2.run(refresh=True)
        assert summary.pages_unchanged == 1
        assert summary.pages_saved == 0
        second = next((tmp_path / "output").rglob("*.md")).read_text(encoding="utf-8")
        assert first == second

    def test_200_changed_content_updates_file(self, tmp_path):
        cfg = make_cfg()
        runner, _ = make_runner(tmp_path, cfg, RefreshFetcher())
        runner.run(max_pages=1)

        changed = SAMPLE_HTML.replace("solid economic growth", "totally revised body")
        runner2, _ = make_runner(tmp_path, cfg, RefreshFetcher(html=changed))
        summary = runner2.run(refresh=True)
        assert summary.pages_saved == 1
        assert summary.pages_unchanged == 0
        content = next((tmp_path / "output").rglob("*.md")).read_text(encoding="utf-8")
        assert "totally revised body" in content


class TestImageLocalization:
    def test_images_downloaded_and_rewritten(self, tmp_path):
        cfg = make_cfg(extractor={"mode": "auto", "download_images": True,
                                  "preserve_embed_links": True})
        image_bytes = b"\x89PNG-fake-image"

        class ImageFetcher(RefreshFetcher):
            def __init__(self):
                super().__init__(html=IMAGE_HTML)

            def fetch_binary(self, url):
                return image_bytes

        runner, _ = make_runner(tmp_path, cfg, ImageFetcher())
        runner.run(max_pages=1)

        md = next((tmp_path / "output").rglob("*.md")).read_text(encoding="utf-8")
        assert "assets/" in md
        assert list((tmp_path / "output").rglob("assets/*"))

    def test_failed_image_keeps_original_link(self, tmp_path):
        cfg = make_cfg(extractor={"mode": "auto", "download_images": True,
                                  "preserve_embed_links": True})

        class FailingFetcher(RefreshFetcher):
            def __init__(self):
                super().__init__(html=IMAGE_HTML)

            def fetch_binary(self, url):
                return None

        runner, _ = make_runner(tmp_path, cfg, FailingFetcher())
        runner.run(max_pages=1)

        md = next((tmp_path / "output").rglob("*.md")).read_text(encoding="utf-8")
        assert "assets/" not in md


class TestPlaywrightSlot:
    def test_missing_playwright_raises_friendly_hint(self):
        from lorevault.fetcher.playwright_fetcher import (
            PlaywrightFetcher, PlaywrightNotInstalled,
        )

        fetcher = PlaywrightFetcher(use_proxy=True, cookie_env="MY_COOKIE",
                                    headers={"X-Test": "1"})
        with pytest.raises(PlaywrightNotInstalled) as exc:
            fetcher._load_sync_playwright()
        assert "pip install playwright" in str(exc.value)
        assert "playwright install" in str(exc.value)

    def test_parameter_assembly_stored(self):
        from lorevault.fetcher.playwright_fetcher import PlaywrightFetcher

        fetcher = PlaywrightFetcher(
            timeout_sec=30.0, max_bytes=2_000_000, user_agent="UA/1",
            use_proxy=True, headers={"X-A": "b"}, cookie_env="OWID_COOKIE",
        )
        assert fetcher.timeout == 30.0
        assert fetcher.max_bytes == 2_000_000
        assert fetcher.use_proxy is True
        assert fetcher.headers == {"X-A": "b"}
        assert fetcher.cookie_env == "OWID_COOKIE"

    def test_proxy_and_cookies_resolved_from_env(self, monkeypatch):
        from lorevault.fetcher.playwright_fetcher import PlaywrightFetcher

        monkeypatch.setenv("LOREVAULT_PROXY_URL", "http://127.0.0.1:7897")
        monkeypatch.setenv("OWID_COOKIE", "session=abc; token=xyz")
        fetcher = PlaywrightFetcher(use_proxy=True, cookie_env="OWID_COOKIE")
        assert fetcher._resolve_proxy() == "http://127.0.0.1:7897"
        cookies = fetcher._resolve_cookies()
        assert {"name": "session", "value": "abc"} in cookies
        assert {"name": "token", "value": "xyz"} in cookies

