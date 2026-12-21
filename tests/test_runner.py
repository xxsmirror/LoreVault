"""Offline tests for the crawl runner: max-page brake, atomic storage, resume, SIGINT."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from lorevault.config.models import SiteConfig
from lorevault.extractor.html_extractor import HtmlExtractor
from lorevault.fetcher.base import FetchResult
from lorevault.frontier.db import FrontierDB
from lorevault.runner import CrawlRunner
from lorevault.storage.markdown_store import (
    MarkdownStore,
    canonical_body,
    content_hash_of,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SAMPLE_HTML = (FIXTURES / "sample_article.html").read_text(encoding="utf-8")

URLS = [f"https://example.com/2025/03/post-{i}" for i in range(5)]


def make_cfg(urls: list[str], **overrides) -> SiteConfig:
    data = {
        "site_id": "test_site",
        "name": "Test Site",
        "base_url": "https://example.com",
        "allowed_domains": ["example.com"],
        "max_pages_per_run": 50,
        "discovery": {"mode": "url_list", "entry_urls": urls},
        "extractor": {"mode": "auto", "preserve_embed_links": True},
    }
    data.update(overrides)
    return SiteConfig.model_validate(data)


class FakeFetcher:
    """Serves the same fixture HTML for every URL; optionally trips the runner."""

    def __init__(self, html: str = SAMPLE_HTML, status: int = 200,
                 interrupt_after: int | None = None) -> None:
        self.html = html
        self.status = status
        self.interrupt_after = interrupt_after
        self.runner = None
        self.fetch_count = 0

    def fetch(self, url: str, **kwargs) -> FetchResult:
        self.fetch_count += 1
        if self.interrupt_after is not None and self.fetch_count > self.interrupt_after:
            # Simulates Ctrl+C landing mid-run: current page is abandoned,
            # pending pages stay queued for the next run.
            raise KeyboardInterrupt
        return FetchResult(
            url=url,
            status_code=self.status,
            html=self.html.encode("utf-8"),
            headers={"content-type": "text/html", "date": "2026-12-21T00:00:00Z"},
        )


class FakeGate:
    def __init__(self, disallow: set[str] | None = None) -> None:
        self.disallow = disallow or set()

    def can_fetch(self, url: str) -> bool:
        return url not in self.disallow


def make_runner(tmp_path: Path, cfg: SiteConfig, fetcher: FakeFetcher,
                gate=None) -> tuple[CrawlRunner, FrontierDB]:
    db = FrontierDB(tmp_path / "lorevault.db")
    output = tmp_path / "output"
    runner = CrawlRunner(
        cfg=cfg,
        db=db,
        fetcher=fetcher,
        output_dir=output,
        robots_gate=gate,
        breaker=None,
        extractor=HtmlExtractor(mode="auto", preserve_embed_links=True),
        store=MarkdownStore(output),
        install_signal_handler=False,
    )
    fetcher.runner = runner
    return runner, db


class TestMaxPagesBrakeAndResume:
    def test_stops_at_max_pages_and_resumes_next_run(self, tmp_path):
        cfg = make_cfg(URLS)
        fetcher = FakeFetcher()
        runner, db = make_runner(tmp_path, cfg, fetcher)

        summary = runner.run(max_pages=2)
        assert summary.stop_reason == "max_pages"
        assert summary.pages_fetched == 2
        assert summary.pages_saved == 2
        assert db.pending_count("test_site") == 3

        # Second run picks up the remaining pending pages
        runner2, db2 = make_runner(tmp_path, cfg, FakeFetcher())
        summary2 = runner2.run(max_pages=2)
        assert summary2.stop_reason == "max_pages"
        assert summary2.pages_fetched == 2
        assert db2.pending_count("test_site") == 1

        runner3, db3 = make_runner(tmp_path, cfg, FakeFetcher())
        summary3 = runner3.run(max_pages=2)
        assert summary3.stop_reason == "completed"
        assert summary3.pages_fetched == 1
        assert db3.pending_count("test_site") == 0

    def test_max_pages_must_stay_within_guardrail(self, tmp_path):
        cfg = make_cfg(URLS)
        fetcher = FakeFetcher()
        runner, db = make_runner(tmp_path, cfg, fetcher)
        with pytest.raises(ValueError, match="1 and 500"):
            runner.run(max_pages=0)
        with pytest.raises(ValueError, match="1 and 500"):
            runner.run(max_pages=501)


class TestInterruptAndResume:
    def test_sigint_stops_cleanly_and_resumes(self, tmp_path):
        cfg = make_cfg(URLS)
        fetcher = FakeFetcher(interrupt_after=2)
        runner, db = make_runner(tmp_path, cfg, fetcher)

        summary = runner.run(max_pages=50)
        assert summary.stop_reason == "interrupted"
        assert summary.pages_fetched == 2
        assert summary.pages_saved == 2
        # The interrupted run must leave pending pages for seamless resume
        assert db.pending_count("test_site") == 3

        runner2, db2 = make_runner(tmp_path, cfg, FakeFetcher())
        summary2 = runner2.run(max_pages=50)
        assert summary2.stop_reason == "completed"
        assert summary2.pages_fetched == 3
        assert db2.pending_count("test_site") == 0

    def test_sigint_handler_sets_flag(self, tmp_path):
        cfg = make_cfg(URLS[:1])
        fetcher = FakeFetcher()
        runner, db = make_runner(tmp_path, cfg, fetcher)
        runner._handle_sigint(None, None)
        assert runner._interrupted is True


class TestAtomicStorage:
    def test_markdown_file_written_atomically_with_frontmatter(self, tmp_path):
        cfg = make_cfg(URLS)
        fetcher = FakeFetcher()
        runner, db = make_runner(tmp_path, cfg, fetcher)

        runner.run(max_pages=1)

        md_files = list((tmp_path / "output").rglob("*.md"))
        assert len(md_files) == 1
        # No leftover temp files after atomic replace
        assert not list((tmp_path / "output").rglob("*.tmp"))

        content = md_files[0].read_text(encoding="utf-8")
        match = re.match(r"^---\n(.*?)\n---\n# .*\n\n(.*)$", content, re.S)
        assert match is not None, "frontmatter + body structure expected"
        frontmatter, body = match.group(1), match.group(2)

        assert "title:" in frontmatter
        assert 'site_id: "test_site"' in frontmatter
        assert "source_url: \"https://example.com/2025/03/post-0\"" in frontmatter
        assert "content_hash:" in frontmatter
        assert "New York Fed Survey Shows Solid Growth" in content

        stored_hash = re.search(r'content_hash: "([0-9a-f]{64})"', frontmatter).group(1)
        expected_doc = HtmlExtractor(mode="auto", preserve_embed_links=True).extract(
            SAMPLE_HTML, "https://example.com/2025/03/post-0"
        )
        assert expected_doc is not None
        assert stored_hash == content_hash_of(canonical_body(expected_doc))

    def test_windows_unsafe_url_mapped_to_safe_path(self, tmp_path):
        cfg = make_cfg(["https://example.com/2025/03/weird:name*?x"])
        fetcher = FakeFetcher()
        runner, db = make_runner(tmp_path, cfg, fetcher)
        runner.run(max_pages=1)

        md_files = list((tmp_path / "output").rglob("*.md"))
        assert len(md_files) == 1
        assert not re.search(r'[<>:"/\\|?*]', md_files[0].name)

    def test_duplicate_urls_get_distinct_hash_suffixes(self, tmp_path):
        # Two different URLs mapping to the same sanitized filename must not collide
        cfg = make_cfg([
            "https://example.com/2025/03/same-name?a=1",
            "https://example.com/2025/03/same-name?b=2",
        ])
        fetcher = FakeFetcher()
        runner, db = make_runner(tmp_path, cfg, fetcher)
        summary = runner.run(max_pages=50)
        assert summary.pages_saved == 2
        names = {p.name for p in (tmp_path / "output").rglob("*.md")}
        assert len(names) == 2


class TestRobotsAndFailure:
    def test_disallowed_url_marked_skipped(self, tmp_path):
        cfg = make_cfg(URLS)
        gate = FakeGate(disallow={URLS[0]})
        fetcher = FakeFetcher()
        runner, db = make_runner(tmp_path, cfg, fetcher, gate=gate)

        summary = runner.run(max_pages=50)
        assert summary.pages_skipped == 1
        assert summary.pages_fetched == 4

        row = db.conn.execute(
            "SELECT status FROM crawl_queue WHERE url = ?", (URLS[0],)
        ).fetchone()
        assert row["status"] == "skipped"

    def test_failed_fetch_marked_failed(self, tmp_path):
        cfg = make_cfg(URLS)
        fetcher = FakeFetcher(status=500)
        runner, db = make_runner(tmp_path, cfg, fetcher)

        summary = runner.run(max_pages=50)
        assert summary.pages_failed == 5
        assert summary.pages_saved == 0
        statuses = {r["status"] for r in db.conn.execute(
            "SELECT status FROM crawl_queue").fetchall()}
        assert statuses == {"failed"}


class TestIncrementalFingerprint:
    def test_unchanged_content_not_rewritten(self, tmp_path):
        cfg = make_cfg(URLS)
        fetcher = FakeFetcher()
        runner, db = make_runner(tmp_path, cfg, fetcher)

        first = runner.run(max_pages=1)
        assert first.pages_saved == 1

        # Simulate a re-check: page comes back as pending with identical content
        db.conn.execute(
            "UPDATE crawl_queue SET status = 'pending' WHERE url = ?", (URLS[0],)
        )
        db.conn.commit()

        second = runner.run(max_pages=1)
        assert second.pages_unchanged == 1
        assert second.pages_saved == 0
