"""Tests for URL normalization (offline)."""

from __future__ import annotations

from lorevault.frontier.url_utils import (
    filter_urls,
    is_same_domain,
    matches_patterns,
    normalize_url,
    url_hash,
)


class TestNormalizeUrl:
    def test_strips_fragment(self):
        assert normalize_url("https://example.com/page#section") == "https://example.com/page"

    def test_lowercases_domain(self):
        assert normalize_url("https://EXAMPLE.COM/Page") == "https://example.com/Page"

    def test_removes_tracking_params(self):
        result = normalize_url("https://example.com/page?utm_source=twitter&id=5")
        assert "utm_source" not in result
        assert "id=5" in result

    def test_sorts_query_params(self):
        result = normalize_url("https://example.com/page?b=2&a=1")
        assert result == "https://example.com/page?a=1&b=2"

    def test_removes_multiple_tracking_params(self):
        result = normalize_url(
            "https://example.com/p?utm_source=x&utm_medium=y&gclid=z&keep=1"
        )
        assert "utm_source" not in result
        assert "keep=1" in result

    def test_url_hash_consistent(self):
        u = "https://example.com/page"
        assert url_hash(u) == url_hash(u)
        assert len(url_hash(u)) == 64


class TestDomainFilter:
    def test_same_domain_exact(self):
        assert is_same_domain("https://example.com/page", ["example.com"])

    def test_same_domain_subdomain(self):
        assert is_same_domain("https://blog.example.com/page", ["example.com"])

    def test_different_domain_rejected(self):
        assert not is_same_domain("https://evil.com/page", ["example.com"])


class TestPatternFilter:
    def test_exclude_archives(self):
        assert not matches_patterns(
            "https://example.com/archives/2025",
            exclude_patterns=["/archives/"],
        )

    def test_exclude_doc(self):
        assert not matches_patterns(
            "https://example.com/doc/large.pdf",
            exclude_patterns=["/doc/"],
        )

    def test_include_pattern_match(self):
        assert matches_patterns(
            "https://example.com/2025/03/post",
            include_patterns=["^https://example\\.com/202[45]/.*"],
        )

    def test_include_pattern_no_match(self):
        assert not matches_patterns(
            "https://example.com/2023/old-post",
            include_patterns=["^https://example\\.com/202[45]/.*"],
        )

    def test_exclude_beats_include(self):
        assert not matches_patterns(
            "https://example.com/2025/03/archives/page",
            include_patterns=["^https://example\\.com/202[45]/.*"],
            exclude_patterns=["/archives/"],
        )


class TestFilterUrls:
    def test_dedup(self):
        urls = [
            "https://example.com/a",
            "https://example.com/a#frag",
            "https://example.com/a?utm_source=x",
        ]
        result = filter_urls(urls, ["example.com"])
        assert len(result) == 1

    def test_cross_domain_rejected(self):
        urls = [
            "https://example.com/page1",
            "https://evil.com/page2",
        ]
        result = filter_urls(urls, ["example.com"])
        assert len(result) == 1

    def test_exclude_pattern_in_batch(self):
        urls = [
            "https://example.com/2025/03/good",
            "https://example.com/archives/2025/bad",
        ]
        result = filter_urls(urls, ["example.com"], exclude_patterns=["/archives/"])
        assert len(result) == 1
        assert "archives" not in result[0]

class TestFrontierDB:
    def _make_db(self, tmp):
        from pathlib import Path
        from lorevault.frontier.db import FrontierDB
        return FrontierDB(Path(tmp) / "test.db")

    def test_enqueue_and_stats(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            db = self._make_db(tmp)
            try:
                db.enqueue_urls("site1", ["https://example.com/a", "https://example.com/b"])
                stats = db.queue_stats("site1")
                assert stats["pending"] == 2
            finally:
                db.close()

    def test_enqueue_dedup(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            db = self._make_db(tmp)
            try:
                db.enqueue_urls("site1", ["https://example.com/a"])
                count = db.enqueue_urls("site1", ["https://example.com/a"])
                assert count == 0
                assert db.queue_stats("site1")["pending"] == 1
            finally:
                db.close()

    def test_pop_next_pending(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            db = self._make_db(tmp)
            try:
                db.enqueue_urls("site1", ["https://example.com/a", "https://example.com/b"])
                first = db.pop_next_pending("site1")
                assert first is not None
                assert first["url"] == "https://example.com/a"
            finally:
                db.close()

    def test_update_status_to_done(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            db = self._make_db(tmp)
            try:
                db.enqueue_urls("site1", ["https://example.com/a"])
                row = db.pop_next_pending("site1")
                db.update_status(row["url_hash"], "done", http_status=200)
                stats = db.queue_stats("site1")
                assert stats["done"] == 1
                assert stats["pending"] == 0
            finally:
                db.close()

    def test_update_status_to_failed(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            db = self._make_db(tmp)
            try:
                db.enqueue_urls("site1", ["https://example.com/a"])
                row = db.pop_next_pending("site1")
                db.update_status(row["url_hash"], "failed", http_status=500, error_msg="timeout")
                stats = db.queue_stats("site1")
                assert stats["failed"] == 1
            finally:
                db.close()

    def test_resume_pending_after_partial(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            db = self._make_db(tmp)
            try:
                db.enqueue_urls("site1", [
                    "https://example.com/a",
                    "https://example.com/b",
                    "https://example.com/c",
                ])
                # Pop one at a time, updating status after each
                row_a = db.pop_next_pending("site1")
                db.update_status(row_a["url_hash"], "done")
                row_b = db.pop_next_pending("site1")
                db.update_status(row_b["url_hash"], "failed", error_msg="err")
                # row_c stays pending
                stats = db.queue_stats("site1")
                assert stats["pending"] == 1
                assert stats["done"] == 1
                assert stats["failed"] == 1
            finally:
                db.close()

    def test_increment_retry(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            db = self._make_db(tmp)
            try:
                db.enqueue_urls("site1", ["https://example.com/a"])
                row = db.pop_next_pending("site1")
                db.increment_retry(row["url_hash"])
                db.increment_retry(row["url_hash"])
                r = db.conn.execute(
                    "SELECT retry_count FROM crawl_queue WHERE url_hash = ?", (row["url_hash"],)
                ).fetchone()
                assert r["retry_count"] == 2
            finally:
                db.close()

    def test_upsert_document(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            db = self._make_db(tmp)
            try:
                doc = {
                    "url_hash": "abc123",
                    "site_id": "site1",
                    "url": "https://example.com/page",
                    "content_hash": "sha256hash",
                    "file_path": "site1/2025/03/page.md",
                }
                db.upsert_document(doc)
                assert db.document_count("site1") == 1
            finally:
                db.close()

    def test_start_and_finish_run(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            db = self._make_db(tmp)
            try:
                run_id = db.start_run("site1")
                assert run_id > 0
                db.finish_run(run_id, pages_fetched=5, pages_saved=5, stop_reason="completed")
                latest = db.get_latest_run("site1")
                assert latest is not None
                assert latest["pages_fetched"] == 5
                assert latest["stop_reason"] == "completed"
            finally:
                db.close()


