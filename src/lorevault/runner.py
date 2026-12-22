"""End-to-end crawl runner: Discovery -> Frontier -> Robots -> Fetcher -> Extractor -> Storage."""

from __future__ import annotations

import json
import logging
import re
import signal
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from lorevault.config.models import SiteConfig
from lorevault.extractor.html_extractor import ExtractedDocument, HtmlExtractor
from lorevault.frontier.db import FrontierDB
from lorevault.frontier.url_utils import filter_urls, url_hash
from lorevault.storage.markdown_store import MarkdownStore

logger = logging.getLogger(__name__)

# ── HTML decoding helpers (non-UTF-8 tolerance) ───────────────────────────────

_CHARSET_HEADER_RE = re.compile(r"charset\s*=\s*([\w.\-]+)", re.IGNORECASE)
_META_CHARSET_RE = re.compile(
    rb"""<meta[^>]*charset\s*=\s*["']?\s*([\w.\-]+)""", re.IGNORECASE
)

# Extracted bodies smaller than this are treated as empty/noise pages and
# skipped instead of writing a shell Markdown file.
_MIN_BODY_CHARS = 150
_MIN_BODY_WORDS = 15


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _declared_charset(content_type: str, raw: bytes) -> str:
    """Best-effort charset detection: Content-Type header, then <meta> tag."""
    match = _CHARSET_HEADER_RE.search(content_type or "")
    if match:
        return match.group(1)
    match = _META_CHARSET_RE.search(raw[:4096])
    if match:
        try:
            return match.group(1).decode("ascii", "ignore")
        except Exception:  # pragma: no cover - defensive
            pass
    return "utf-8"


def _decode_html(result) -> str:
    """Decode fetched bytes with the declared charset (GBK/ISO-8859-1/...).

    Falls back to UTF-8 when the declared charset is unknown or the bytes
    fail to decode, so a mislabeled page never crashes the crawl loop.
    """
    raw = result.html or b""
    charset = _declared_charset(result.headers.get("content-type", ""), raw)
    try:
        return raw.decode(charset, errors="replace")
    except (LookupError, UnicodeDecodeError):
        return raw.decode("utf-8", errors="replace")


@dataclass
class RunSummary:
    """Audit counters for one site run."""

    run_id: int = 0
    pages_fetched: int = 0
    pages_saved: int = 0
    pages_unchanged: int = 0
    pages_failed: int = 0
    pages_skipped: int = 0
    stop_reason: str = "completed"
    # Per-URL failure log (time, url, status, error) persisted into
    # site_runs.error_detail so every failed URL leaves a machine-readable trail.
    failure_log: list[dict] = field(default_factory=list)

    def record_failure(self, url: str, status_code: int, error: str) -> None:
        self.pages_failed += 1
        self.failure_log.append(
            {
                "time": _utcnow_iso(),
                "url": url,
                "status_code": status_code,
                "error": error,
            }
        )


def build_discovery(cfg: SiteConfig, fetcher):
    """Build the discovery strategy chosen by the site config."""
    from lorevault.discovery.list_page import ListPageDiscovery
    from lorevault.discovery.sitemap import SitemapDiscovery
    from lorevault.discovery.url_list import UrlListDiscovery

    d = cfg.discovery
    if d.mode == "sitemap":
        return SitemapDiscovery(entry_urls=d.entry_urls, fetcher=fetcher)
    if d.mode == "list_page":
        return ListPageDiscovery(
            entry_urls=d.entry_urls,
            link_selector=d.link_selector or "",
            next_page_selector=d.next_page_selector,
            max_discovery_pages=d.max_discovery_pages,
            fetcher=fetcher,
        )
    if d.mode == "url_list":
        return UrlListDiscovery(entry_urls=d.entry_urls)
    raise ValueError(f"Unknown discovery mode: {d.mode}")


class CrawlRunner:
    """Drive the full polite-crawl loop for one site, with graceful Ctrl+C."""

    def __init__(
        self,
        cfg: SiteConfig,
        db: FrontierDB,
        fetcher,
        output_dir: str | Path,
        *,
        robots_gate=None,
        rate_limiter=None,
        breaker=None,
        extractor: HtmlExtractor | None = None,
        store: MarkdownStore | None = None,
        install_signal_handler: bool = True,
    ) -> None:
        self.cfg = cfg
        self.db = db
        self.fetcher = fetcher
        self.output_dir = Path(output_dir)
        self.robots_gate = robots_gate
        self.rate_limiter = rate_limiter
        self.breaker = breaker
        self.extractor = extractor
        self.store = store
        self.install_signal_handler = install_signal_handler
        self._interrupted = False

    # ── public API ────────────────────────────────────────────────────────

    def run(self, max_pages: int | None = None, refresh: bool = False) -> RunSummary:
        """Run one crawl session. Returns the audit summary.

        When *refresh* is True, already-done documents are re-checked with
        conditional headers (If-None-Match / If-Modified-Since) instead of
        re-queuing pending pages.
        """
        max_pages = self._validate_max_pages(
            max_pages if max_pages is not None else self.cfg.max_pages_per_run
        )

        summary = RunSummary(run_id=self.db.start_run(self.cfg.site_id))
        self._install_signal_handler()

        try:
            if refresh:
                self._refresh_loop(max_pages, summary)
            else:
                discovery = build_discovery(self.cfg, self.fetcher)
                discovered = discovery.discover()
                filtered = filter_urls(
                    discovered,
                    self.cfg.allowed_domains,
                    self.cfg.discovery.include_patterns,
                    self.cfg.discovery.exclude_patterns,
                )
                self.db.enqueue_urls(self.cfg.site_id, filtered)
                logger.info(
                    "Site %s: discovered=%d queued=%d max_pages=%d",
                    self.cfg.site_id, len(discovered), len(filtered), max_pages,
                )
                self._crawl_loop(max_pages, summary)
        except KeyboardInterrupt:
            # Safety net when SIGINT lands outside the handler window
            logger.info("KeyboardInterrupt received, stopping after current page")
            summary.stop_reason = "interrupted"
        finally:
            if self.install_signal_handler:
                try:
                    signal.signal(signal.SIGINT, signal.SIG_DFL)
                except (ValueError, OSError):
                    pass

        self.db.finish_run(
            run_id=summary.run_id,
            pages_fetched=summary.pages_fetched,
            pages_saved=summary.pages_saved,
            pages_unchanged=summary.pages_unchanged,
            pages_failed=summary.pages_failed,
            stop_reason=summary.stop_reason,
            error_detail=json.dumps(summary.failure_log, ensure_ascii=False) if summary.failure_log else None,
        )
        logger.info(
            "Run #%d finished: stop_reason=%s fetched=%d saved=%d "
            "unchanged=%d failed=%d",
            summary.run_id, summary.stop_reason, summary.pages_fetched,
            summary.pages_saved, summary.pages_unchanged, summary.pages_failed,
        )
        return summary

    @staticmethod
    def _validate_max_pages(max_pages: int) -> int:
        if not (1 <= max_pages <= 500):
            raise ValueError(f"max_pages must be between 1 and 500, got {max_pages}")
        return max_pages

    def _install_signal_handler(self) -> None:
        if not self.install_signal_handler:
            return
        try:
            signal.signal(signal.SIGINT, self._handle_sigint)
        except (ValueError, OSError):
            # Not in the main thread (e.g. under pytest) - skip registration
            pass

    def _handle_sigint(self, signum, frame) -> None:
        logger.info("SIGINT received: completing current page then stopping")
        self._interrupted = True

    # ── crawl loop ────────────────────────────────────────────────────────

    def _crawl_loop(self, max_pages: int, summary: RunSummary) -> None:
        site_id = self.cfg.site_id
        while not self._interrupted:
            item = self.db.pop_next_pending(site_id)
            if item is None:
                summary.stop_reason = "completed"
                return
            if summary.pages_fetched >= max_pages:
                summary.stop_reason = "max_pages"
                return

            url = item["url"]
            uh = item["url_hash"]
            domain = urlparse(url).netloc

            if self.robots_gate is not None and not self.robots_gate.can_fetch(url):
                self.db.update_status(
                    uh, "skipped", error_msg="disallowed by robots.txt"
                )
                summary.pages_skipped += 1
                logger.info("Skipped (robots.txt): %s", url)
                continue

            if self.rate_limiter is not None:
                self.rate_limiter.wait(domain)

            result = self.fetcher.fetch(url)
            if self.breaker is not None:
                try:
                    self.breaker.record(result.status_code, domain)
                except Exception:
                    summary.record_failure(
                        url, result.status_code, "circuit breaker tripped"
                    )
                    self.db.update_status(
                        uh, "failed", result.status_code, "circuit breaker tripped"
                    )
                    summary.stop_reason = "circuit_breaker"
                    return

            summary.pages_fetched += 1

            if not result.ok or not result.is_html or not result.html:
                error = result.error or "not HTML"
                summary.record_failure(url, result.status_code, error)
                self.db.update_status(uh, "failed", result.status_code, error)
                logger.warning("Failed fetch %s: %s", url, error)
                continue

            doc = self._extract(_decode_html(result), url)
            if doc is None:
                self.db.update_status(
                    uh, "skipped", result.status_code, "empty/noise content"
                )
                summary.pages_skipped += 1
                logger.info("Skipped empty/noise page: %s", url)
                continue

            doc = self._localize_images(doc, url, uh)
            self._store_document(uh, url, doc, result, summary)

        if self._interrupted:
            summary.stop_reason = "interrupted"

    # ── incremental refresh loop ────────────────────────────────────────────

    def _refresh_loop(self, max_pages: int, summary: RunSummary) -> None:
        """Re-check already-done documents with conditional GET requests."""
        site_id = self.cfg.site_id
        done_docs = self.db.get_done_documents(site_id)
        logger.info("Site %s: refresh re-checking %d done document(s)", site_id, len(done_docs))

        for row in done_docs:
            if self._interrupted:
                summary.stop_reason = "interrupted"
                return
            if summary.pages_fetched >= max_pages:
                summary.stop_reason = "max_pages"
                return

            url = row["url"]
            uh = row["url_hash"]
            domain = urlparse(url).netloc

            if self.robots_gate is not None and not self.robots_gate.can_fetch(url):
                summary.pages_skipped += 1
                logger.info("Skipped (robots.txt) during refresh: %s", url)
                continue

            if self.rate_limiter is not None:
                self.rate_limiter.wait(domain)

            result = self.fetcher.fetch(
                url,
                if_none_match=row.get("etag"),
                if_modified_since=row.get("last_modified"),
            )

            # 304 Not Modified -> nothing changed on the server, skip entirely
            if result.status_code == 304:
                summary.pages_unchanged += 1
                logger.info("304 Not Modified, skipped: %s", url)
                continue

            if self.breaker is not None:
                try:
                    self.breaker.record(result.status_code, domain)
                except Exception:
                    summary.record_failure(
                        url, result.status_code, "circuit breaker tripped"
                    )
                    summary.stop_reason = "circuit_breaker"
                    return

            summary.pages_fetched += 1

            if not result.ok or not result.is_html or not result.html:
                error = result.error or "not HTML"
                summary.record_failure(url, result.status_code, error)
                logger.warning("Refresh fetch failed %s: %s", url, error)
                continue

            doc = self._extract(_decode_html(result), url)
            if doc is None:
                summary.pages_skipped += 1
                logger.info("Skipped empty/noise page during refresh: %s", url)
                continue

            doc = self._localize_images(doc, url, uh)
            self._store_document(uh, url, doc, result, summary)

        if self._interrupted:
            summary.stop_reason = "interrupted"

    def _extract(self, html: str, url: str) -> ExtractedDocument | None:
        assert self.extractor is not None
        doc = self.extractor.extract(html, url)
        if doc is not None and self._is_noise(doc):
            logger.info("Noise/empty content, skipping %s", url)
            return None
        return doc

    @staticmethod
    def _is_noise(doc: ExtractedDocument) -> bool:
        """True when the extracted body is too short to be a real article."""
        body = (doc.markdown or "").strip()
        if len(body) < _MIN_BODY_CHARS:
            return True
        return len(body.split()) < _MIN_BODY_WORDS

    def _localize_images(self, doc: ExtractedDocument, url: str, uh: str) -> ExtractedDocument:
        """Download body images into a sibling assets/ dir when configured."""
        if not self.cfg.extractor.download_images:
            return doc
        if not hasattr(self.fetcher, "fetch_binary"):
            logger.warning(
                "download_images enabled but fetcher has no fetch_binary(); "
                "keeping original image links"
            )
            return doc

        from lorevault.extractor.image_downloader import localize_document

        file_path = self.store.file_path(self.cfg.site_id, url, uh)
        assets_dir = file_path.parent / "assets"
        return localize_document(
            doc,
            base_url=url,
            assets_dir=assets_dir,
            download_fn=self.fetcher.fetch_binary,
            max_bytes=self.cfg.fetcher.max_bytes,
        )

    def _store_document(
        self,
        uh: str,
        url: str,
        doc: ExtractedDocument,
        result,
        summary: RunSummary,
    ) -> None:
        existing = self._existing_content_hash(uh)
        row = self.store.save(
            site_id=self.cfg.site_id,
            url=url,
            url_hash=uh,
            doc=doc,
            fetched_at=result.headers.get("date"),
            existing_hash=existing,
            etag=result.headers.get("etag"),
            last_modified=result.headers.get("last-modified"),
        )
        if existing is not None and existing == row["content_hash"]:
            summary.pages_unchanged += 1
            logger.info("Unchanged content, skipped rewrite: %s", url)
        else:
            summary.pages_saved += 1
        self.db.upsert_document(row)
        self.db.update_status(uh, "done", result.status_code)

    def _existing_content_hash(self, uh: str) -> str | None:
        row = self.db.conn.execute(
            "SELECT content_hash FROM documents WHERE url_hash = ?", (uh,)
        ).fetchone()
        return row["content_hash"] if row else None
