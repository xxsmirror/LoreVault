"""Offline edge-case regression suite (slice 5): extreme boundaries.

Covers, with zero network access (fake fetchers + httpx.MockTransport only):
- non-UTF-8 encodings (GBK / ISO-8859-1) decoded without mojibake
- infinite redirect loops caught without crashing the crawl loop
- request timeouts counted as failures, loop keeps going, resume after reconnect
- oversize (> max_bytes) responses and binary files (PDF/zip) intercepted
- empty / noise-only pages gracefully skipped, no shell Markdown written
- Windows-illegal filename characters and over-long URL paths sanitized
- Ctrl+C mid-run: done pages persisted, pending pages resume seamlessly
"""

from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest

from lorevault.config.models import SiteConfig
from lorevault.extractor.html_extractor import HtmlExtractor
from lorevault.fetcher.base import FetchResult
from lorevault.fetcher.httpx_fetcher import HttpxFetcher
from lorevault.frontier.db import FrontierDB
from lorevault.runner import CrawlRunner
from lorevault.storage.markdown_store import MarkdownStore, build_file_path

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SAMPLE_HTML = (FIXTURES / "sample_article.html").read_text(encoding="utf-8")

GBK_PAGE = (
    "<html><head><title>中文标题</title></head>"
    "<body><article>"
    "<p>你好世界，这是 GBK 编码页面，用于验证中文不乱码。"
    "LoreVault 在抓取阶段会读取 Content-Type 头中的 charset 参数，"
    "并按该编码正确解码页面正文，避免中文 Windows 站点常见的乱码问题。</p>"
    "<p>这一段补充了足够的正文长度，确保页面不被最小内容阈值误判为噪音。"
    "GBK 编码在中文站点上依然广泛使用，正确处理它非常重要。</p>"
    "<p>第三段进一步保证提取后的 Markdown 正文长度明显高于噪音阈值，"
    "让本测试专注于验证 charset 解码链路本身，而不是内容长度过滤。</p>"
    "</article></body></html>"
)
GBK_PAGE_META = (
    "<html><head><meta charset=\"gbk\"><title>中文标题</title></head>"
    "<body><article>"
    "<p>你好世界，这是 GBK 编码页面，header 无 charset 时靠 meta 嗅探解码。</p>"
    "<p>补充正文长度，确保不被噪音阈值拦截，验证 meta charset 回退链路。</p>"
    "<p>第三段保证提取后的正文长度明显高于噪音阈值，让本测试专注于验证 "
    "header 缺失时 meta 嗅探解码链路本身，而不是内容长度过滤逻辑。</p>"
    "</article></body></html>"
)
LATIN1_PAGE = (
    "<html><head><title>Café résumé</title></head>"
    "<body><article>"
    "<p>Le café est très chaud, l'été arrive à Paris."
    "Cette page encode ses accents en ISO-8859-1, et LoreVault doit "
    "les décoder correctement instead of writing mojibake to disk.</p>"
    "<p>Ce second paragraphe donne assez de longueur de corps pour que "
    "le filtre anti-bruit ne rejette pas à tort cette page.</p>"
    "</article></body></html>"
)
NOISE_PAGE = (
    "<html><head><title>Home</title></head>"
    "<body><nav><a href=\"/a\">A</a><a href=\"/b\">B</a></nav>"
    "<footer>Copyright 2026</footer></body></html>"
)
EMPTY_PAGE = "<html><head><title>empty</title></head><body></body></html>"
SHORT_ARTICLE = (
    "<html><head><title>A Short但真实的文章</title></head><body>"
    "<article><p>This is a genuinely short but real article with enough body "
    "text to clear the noise filter. It contains well over twenty words and "
    "several hundred characters of plain prose, so the extractor should keep "
    "it instead of silently dropping it as noise.</p>"
    "<p>A second paragraph adds more body text so the page stays above the "
    "minimum content threshold, while remaining a legitimately short piece "
    "of writing rather than a navigation shell.</p>"
    "</article></body></html>"
)

URLS = [f"https://example.com/2025/03/post-{i}" for i in range(3)]


def make_cfg(urls: list[str], **overrides) -> SiteConfig:
    data = {
        "site_id": "edge_site",
        "name": "Edge Site",
        "base_url": "https://example.com",
        "allowed_domains": ["example.com"],
        "max_pages_per_run": 50,
        "discovery": {"mode": "url_list", "entry_urls": urls},
        "extractor": {"mode": "auto", "preserve_embed_links": True},
    }
    data.update(overrides)
    return SiteConfig.model_validate(data)


class ScriptedFetcher:
    """Per-URL fetch results; unlisted URLs get the default sample article."""

    def __init__(self, pages: dict[str, FetchResult] | None = None,
                 default_html: str = SAMPLE_HTML) -> None:
        self.pages = dict(pages or {})
        self.default_html = default_html
        self.calls: list[str] = []

    def fetch(self, url: str, **kwargs) -> FetchResult:
        self.calls.append(url)
        if url in self.pages:
            return self.pages[url]
        return FetchResult(
            url=url,
            status_code=200,
            html=self.default_html.encode("utf-8"),
            headers={"content-type": "text/html; charset=utf-8",
                     "date": "2026-12-21T00:00:00Z"},
        )


class InterruptFetcher(ScriptedFetcher):
    """Raises KeyboardInterrupt (simulating Ctrl+C) after N fetches."""

    def __init__(self, interrupt_after: int) -> None:
        super().__init__()
        self.interrupt_after = interrupt_after
        self.fetch_count = 0

    def fetch(self, url: str, **kwargs) -> FetchResult:
        self.fetch_count += 1
        if self.fetch_count > self.interrupt_after:
            raise KeyboardInterrupt
        return super().fetch(url, **kwargs)


def make_runner(tmp_path: Path, cfg: SiteConfig, fetcher) -> tuple[CrawlRunner, FrontierDB]:
    db = FrontierDB(tmp_path / "lorevault.db")
    output = tmp_path / "output"
    runner = CrawlRunner(
        cfg=cfg,
        db=db,
        fetcher=fetcher,
        output_dir=output,
        robots_gate=None,
        breaker=None,
        extractor=HtmlExtractor(mode="auto", preserve_embed_links=True),
        store=MarkdownStore(output),
        install_signal_handler=False,
    )
    return runner, db


class _FakeClient:
    """httpx.Client stand-in backed by an offline MockTransport."""

    def __init__(self, transport: httpx.MockTransport) -> None:
        self._real = httpx.Client(trust_env=False, transport=transport,
                                  follow_redirects=True)

    def __enter__(self) -> httpx.Client:
        return self._real

    def __exit__(self, *args: object) -> None:
        self._real.close()

    def get(self, url: str, **kwargs: object) -> httpx.Response:
        return self._real.get(url, **kwargs)  # type: ignore[arg-type]

    def stream(self, method: str, url: str, **kwargs: object) -> httpx.Response:
        return self._real.stream(method, url, **kwargs)  # type: ignore[arg-type]


def _patch_client(transport: httpx.MockTransport):
    from unittest.mock import patch

    return patch(
        "lorevault.fetcher.httpx_fetcher.httpx.Client",
        return_value=_FakeClient(transport),
    )


# ── non-UTF-8 encodings ─────────────────────────────────────────────────────


class TestNonUtf8Decoding:
    def test_gbk_page_decoded_without_mojibake(self, tmp_path):
        cfg = make_cfg(URLS)
        fetcher = ScriptedFetcher(pages={
            URLS[0]: FetchResult(
                url=URLS[0], status_code=200,
                html=GBK_PAGE.encode("gbk"),
                headers={"content-type": "text/html; charset=GBK",
                         "date": "2026-12-21T00:00:00Z"},
            ),
        })
        runner, _ = make_runner(tmp_path, cfg, fetcher)
        summary = runner.run(max_pages=1)

        assert summary.pages_saved == 1
        md = next((tmp_path / "output").rglob("*.md")).read_text(encoding="utf-8")
        assert "中文标题" in md
        assert "你好世界" in md
        # No UTF-8 replacement chars leaked into the archived file
        assert "\ufffd" not in md

    def test_latin1_page_decoded_without_mojibake(self, tmp_path):
        cfg = make_cfg(URLS)
        fetcher = ScriptedFetcher(pages={
            URLS[0]: FetchResult(
                url=URLS[0], status_code=200,
                html=LATIN1_PAGE.encode("iso-8859-1"),
                headers={"content-type": "text/html; charset=ISO-8859-1",
                         "date": "2026-12-21T00:00:00Z"},
            ),
        })
        runner, _ = make_runner(tmp_path, cfg, fetcher)
        summary = runner.run(max_pages=1)

        assert summary.pages_saved == 1
        md = next((tmp_path / "output").rglob("*.md")).read_text(encoding="utf-8")
        assert "Café résumé" in md
        assert "très chaud" in md
        assert "\ufffd" not in md

    def test_meta_charset_used_when_header_silent(self, tmp_path):
        cfg = make_cfg(URLS)
        fetcher = ScriptedFetcher(pages={
            URLS[0]: FetchResult(
                url=URLS[0], status_code=200,
                html=GBK_PAGE_META.encode("gbk"),
                headers={"content-type": "text/html",
                         "date": "2026-12-21T00:00:00Z"},
            ),
        })
        runner, _ = make_runner(tmp_path, cfg, fetcher)
        runner.run(max_pages=1)

        md = next((tmp_path / "output").rglob("*.md")).read_text(encoding="utf-8")
        assert "中文标题" in md
        assert "你好世界" in md

    def test_unknown_charset_falls_back_to_utf8(self, tmp_path):
        cfg = make_cfg(URLS)
        fetcher = ScriptedFetcher(pages={
            URLS[0]: FetchResult(
                url=URLS[0], status_code=200,
                html=SAMPLE_HTML.encode("utf-8"),
                headers={"content-type": "text/html; charset=x-bogus-charset",
                         "date": "2026-12-21T00:00:00Z"},
            ),
        })
        runner, _ = make_runner(tmp_path, cfg, fetcher)
        summary = runner.run(max_pages=1)

        assert summary.pages_saved == 1
        md = next((tmp_path / "output").rglob("*.md")).read_text(encoding="utf-8")
        assert "New York Fed Survey" in md


# ── infinite redirect loops ─────────────────────────────────────────────────


class TestRedirectLoop:
    def test_infinite_redirect_loop_returns_error_not_crash(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(302, headers={"Location": str(request.url)})

        fetcher = HttpxFetcher()
        with _patch_client(httpx.MockTransport(handler)):
            result = fetcher.fetch("https://example.com/loop")

        assert not result.ok
        assert "redirect" in (result.error or "").lower()

    def test_redirect_loop_page_does_not_kill_crawl_loop(self, tmp_path):
        cfg = make_cfg(URLS)
        fetcher = ScriptedFetcher(pages={
            URLS[0]: FetchResult(
                url=URLS[0], status_code=0,
                error="Exceeded 30 redirects for https://example.com/loop",
            ),
        })
        runner, db = make_runner(tmp_path, cfg, fetcher)
        summary = runner.run(max_pages=3)

        # Loop survived the redirect-loop page and kept crawling the rest
        assert summary.pages_failed == 1
        assert summary.pages_saved == 2
        row = db.conn.execute(
            "SELECT status FROM crawl_queue WHERE url = ?", (URLS[0],)
        ).fetchone()
        assert row["status"] == "failed"
        assert len(list((tmp_path / "output").rglob("*.md"))) == 2


# ── timeouts / reconnect ────────────────────────────────────────────────────


class TestTimeoutHandling:
    def test_timeout_counted_as_failure_loop_continues(self, tmp_path):
        cfg = make_cfg(URLS)
        fetcher = ScriptedFetcher(pages={
            URLS[0]: FetchResult(url=URLS[0], status_code=0, error="timeout"),
        })
        runner, db = make_runner(tmp_path, cfg, fetcher)
        summary = runner.run(max_pages=3)

        assert summary.pages_failed == 1
        assert summary.pages_saved == 2
        assert db.pending_count("edge_site") == 0
        assert len(list((tmp_path / "output").rglob("*.md"))) == 2

    def test_timeout_run_then_reconnect_resumes_all(self, tmp_path):
        cfg = make_cfg(URLS)
        down = ScriptedFetcher(pages={
            url: FetchResult(url=url, status_code=0, error="timeout")
            for url in URLS
        })
        runner, db = make_runner(tmp_path, cfg, down)
        first = runner.run(max_pages=3)
        assert first.pages_failed == 3
        # Timed-out pages are marked failed (not silently dropped)
        statuses = {r["status"] for r in db.conn.execute(
            "SELECT status FROM crawl_queue").fetchall()}
        assert statuses == {"failed"}
        assert not list((tmp_path / "output").rglob("*.md"))

        # Network reconnects: operator requeues the failed pages, a fresh
        # run picks them up and archives everything
        db.conn.execute(
            "UPDATE crawl_queue SET status = 'pending' WHERE site_id = ?",
            ("edge_site",),
        )
        db.conn.commit()
        runner2, db2 = make_runner(tmp_path, cfg, ScriptedFetcher())
        second = runner2.run(max_pages=3)
        assert second.stop_reason == "completed"
        assert second.pages_saved == 3
        assert db2.pending_count("edge_site") == 0
        assert len(list((tmp_path / "output").rglob("*.md"))) == 3


# ── oversize + binary interception ──────────────────────────────────────────


class TestOversizeAndBinary:
    def _run_with_transport(self, tmp_path, body, content_type, max_bytes):
        cfg = make_cfg(URLS)
        transport = httpx.MockTransport(
            lambda req: httpx.Response(200, content=body,
                                       headers={"content-type": content_type})
        )
        fetcher = HttpxFetcher(max_bytes=max_bytes)
        runner, db = make_runner(tmp_path, cfg, fetcher)
        with _patch_client(transport):
            summary = runner.run(max_pages=3)
        return runner, db, summary

    def test_oversize_html_intercepted_end_to_end(self, tmp_path):
        _, _, summary = self._run_with_transport(
            tmp_path,
            b"<html><body>" + b"x" * (2 * 1024 * 1024) + b"</body></html>",
            "text/html", max_bytes=1_000_000,
        )
        assert summary.pages_failed == 3
        assert summary.pages_saved == 0
        assert not list((tmp_path / "output").rglob("*.md"))

    def test_pdf_binary_intercepted_end_to_end(self, tmp_path):
        _, db, summary = self._run_with_transport(
            tmp_path, b"%PDF-1.4 fake pdf body", "application/pdf",
            max_bytes=10_485_760,
        )
        assert summary.pages_failed == 3
        statuses = {r["status"] for r in db.conn.execute(
            "SELECT status FROM crawl_queue").fetchall()}
        assert statuses == {"failed"}
        assert not list((tmp_path / "output").rglob("*.md"))

    def test_zip_binary_intercepted_end_to_end(self, tmp_path):
        _, _, summary = self._run_with_transport(
            tmp_path, b"PK\x03\x04 fake zip body", "application/zip",
            max_bytes=10_485_760,
        )
        assert summary.pages_failed == 3
        assert not list((tmp_path / "output").rglob("*.md"))


# ── empty / noise pages ─────────────────────────────────────────────────────


class TestEmptyAndNoisePages:
    def test_noise_only_page_skipped_without_shell_file(self, tmp_path):
        cfg = make_cfg(URLS)
        fetcher = ScriptedFetcher(
            pages={URLS[0]: FetchResult(
                url=URLS[0], status_code=200, html=NOISE_PAGE.encode("utf-8"),
                headers={"content-type": "text/html; charset=utf-8",
                         "date": "2026-12-21T00:00:00Z"},
            )},
            default_html=NOISE_PAGE,
        )
        runner, db = make_runner(tmp_path, cfg, fetcher)
        summary = runner.run(max_pages=3)

        assert summary.pages_skipped == 3
        assert summary.pages_saved == 0
        assert not list((tmp_path / "output").rglob("*.md"))
        row = db.conn.execute(
            "SELECT status, error_msg FROM crawl_queue WHERE url = ?", (URLS[0],)
        ).fetchone()
        assert row["status"] == "skipped"
        assert "noise" in (row["error_msg"] or "")

    def test_empty_body_page_marked_failed_without_shell_file(self, tmp_path):
        cfg = make_cfg(URLS)
        fetcher = ScriptedFetcher(
            pages={URLS[0]: FetchResult(
                url=URLS[0], status_code=200, html=b"",
                headers={"content-type": "text/html; charset=utf-8",
                         "date": "2026-12-21T00:00:00Z"},
            )},
            default_html=EMPTY_PAGE,
        )
        runner, db = make_runner(tmp_path, cfg, fetcher)
        summary = runner.run(max_pages=3)

        assert summary.pages_failed == 1
        assert summary.pages_skipped == 2
        assert not list((tmp_path / "output").rglob("*.md"))

    def test_real_short_article_is_not_overfiltered(self, tmp_path):
        cfg = make_cfg(URLS)
        fetcher = ScriptedFetcher(default_html=SHORT_ARTICLE)
        runner, _ = make_runner(tmp_path, cfg, fetcher)
        summary = runner.run(max_pages=3)

        assert summary.pages_saved == 3
        md = next((tmp_path / "output").rglob("*.md")).read_text(encoding="utf-8")
        assert "genuinely short but real article" in md


# ── Windows path safety ─────────────────────────────────────────────────────


class TestWindowsPathSafety:
    def test_all_illegal_chars_sanitized(self):
        url = "https://example.com/2025/03/a:b*c?d\"e<f>g|h"
        path = build_file_path("edge_site", url, "a" * 64)
        assert not re.search(r'[<>:"/\\|?*\x00-\x1f]', path.name)

    def test_long_segment_truncated_with_hash_suffix(self):
        long_segment = "x" * 200
        url = f"https://example.com/2025/03/{long_segment}"
        path = build_file_path("edge_site", url, "b" * 64)
        # 80-char segment + "_" + 8-char hash suffix (+ ".md")
        assert len(path.stem) <= 80 + 1 + 8
        assert path.stem.endswith("_" + "b" * 8)

    def test_deep_long_url_lands_on_disk(self, tmp_path, monkeypatch):
        # Deep + over-long URL segments: the relative path is trimmed to fit
        # the Windows MAX_PATH headroom budget and the file still lands.
        urls = [f"https://example.com/{'y' * 120}/{i}/{'z' * 120}" for i in range(2)]
        cfg = make_cfg(urls)
        short_root = tmp_path / "w"
        short_root.mkdir()
        monkeypatch.chdir(short_root)
        runner, _ = make_runner(short_root, cfg, ScriptedFetcher())
        summary = runner.run(max_pages=2)

        assert summary.pages_saved == 2
        md_files = list((short_root / "output").rglob("*.md"))
        assert len(md_files) == 2
        for md_file in md_files:
            assert len(md_file.stem) <= 80 + 1 + 8
            relative = md_file.relative_to(short_root / "output")
            # Leading dirs were trimmed so the relative path fits the
            # Windows MAX_PATH headroom budget
            assert len(str(relative)) <= 150
            assert md_file.read_text(encoding="utf-8").startswith("---")


# ── Ctrl+C interrupt + seamless resume ─────────────────────────────────────


class TestInterruptAndResume:
    def test_sigint_mid_run_persists_done_resumes_pending(self, tmp_path):
        cfg = make_cfg(URLS)
        runner, db = make_runner(tmp_path, cfg, InterruptFetcher(interrupt_after=1))
        summary = runner.run(max_pages=3)

        assert summary.stop_reason == "interrupted"
        assert summary.pages_fetched == 1
        # The finished page is safely on disk; the rest stay pending
        assert len(list((tmp_path / "output").rglob("*.md"))) == 1
        assert db.pending_count("edge_site") == 2

        runner2, db2 = make_runner(tmp_path, cfg, ScriptedFetcher())
        summary2 = runner2.run(max_pages=3)
        assert summary2.stop_reason == "completed"
        assert summary2.pages_saved == 2
        assert len(list((tmp_path / "output").rglob("*.md"))) == 3
        assert db2.pending_count("edge_site") == 0

    def test_interrupted_run_recorded_in_audit(self, tmp_path):
        cfg = make_cfg(URLS)
        runner, db = make_runner(tmp_path, cfg, InterruptFetcher(interrupt_after=1))
        runner.run(max_pages=3)

        latest = db.get_latest_run("edge_site")
        assert latest is not None
        assert latest["stop_reason"] == "interrupted"
        assert latest["pages_saved"] == 1
