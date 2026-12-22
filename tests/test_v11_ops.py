"""Offline tests for the v1.1.0 ops upgrade (all zero-network).

Covers:
- configurable storage paths (LOREVAULT_OUTPUT_DIR / LOREVAULT_DB_PATH)
- failure detail tracking (crawl_queue.error_msg + site_runs.error_detail)
- `lv errors` data source (recent_failures) and `--retry-failed` requeue
- extractor plugin slot (plugins/<module>.py dynamic loading + clear errors)
- `lv backup` hot SQLite backup + zip packaging
- `lv runall` enabled-site filtering
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from lorevault.config.models import SiteConfig
from lorevault.extractor.html_extractor import (
    ExtractedDocument,
    HtmlExtractor,
    load_plugin_extractor,
)
from lorevault.fetcher.base import FetchResult
from lorevault.frontier.db import FrontierDB
from lorevault.runner import CrawlRunner
from lorevault.storage.markdown_store import MarkdownStore

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SAMPLE_HTML = (FIXTURES / "sample_article.html").read_text(encoding="utf-8")


def make_cfg(**overrides) -> SiteConfig:
    data = {
        "site_id": "ops_site",
        "name": "Ops Site",
        "base_url": "https://example.com",
        "allowed_domains": ["example.com"],
        "max_pages_per_run": 10,
        "discovery": {"mode": "url_list", "entry_urls": [
            "https://example.com/2025/03/post-0",
            "https://example.com/2025/03/post-1",
        ]},
        "extractor": {"mode": "auto", "preserve_embed_links": True},
    }
    data.update(overrides)
    return SiteConfig.model_validate(data)


class _Fetcher:
    """Deterministic fake fetcher: configured URLs fail, the rest succeed."""

    def __init__(self, fail_urls: list[str] | None = None) -> None:
        self.fail_urls = set(fail_urls or [])

    def fetch(self, url: str, **kwargs) -> FetchResult:
        if url in self.fail_urls:
            return FetchResult(url=url, status_code=503, error="server error 503")
        return FetchResult(
            url=url, status_code=200,
            html=SAMPLE_HTML.encode("utf-8"),
            headers={"content-type": "text/html; charset=utf-8",
                     "date": "2026-12-21T00:00:00Z"},
        )


def make_runner(tmp_path: Path, cfg: SiteConfig, fetcher) -> tuple[CrawlRunner, FrontierDB]:
    db = FrontierDB(tmp_path / "lorevault.db")
    output = tmp_path / "output"
    runner = CrawlRunner(
        cfg=cfg, db=db, fetcher=fetcher, output_dir=output,
        robots_gate=None, breaker=None,
        extractor=HtmlExtractor(mode="auto", preserve_embed_links=True),
        store=MarkdownStore(output), install_signal_handler=False,
    )
    return runner, db

# ── configurable storage paths ─────────────────────────────────────────────


class TestConfigurablePaths:
    def test_env_overrides_respected(self, monkeypatch, tmp_path):
        from lorevault import paths

        monkeypatch.setenv("LOREVAULT_DB_PATH", str(tmp_path / "custom.db"))
        monkeypatch.setenv("LOREVAULT_OUTPUT_DIR", str(tmp_path / "custom_out"))
        assert paths.db_path() == tmp_path / "custom.db"
        assert paths.output_dir() == tmp_path / "custom_out"

    def test_relative_paths_resolve_against_project_root(self, monkeypatch):
        from lorevault import paths

        monkeypatch.setenv("LOREVAULT_DB_PATH", "rel/custom.db")
        monkeypatch.setenv("LOREVAULT_OUTPUT_DIR", "rel_out")
        assert paths.db_path() == paths.PROJECT_ROOT / "rel" / "custom.db"
        assert paths.output_dir() == paths.PROJECT_ROOT / "rel_out"

    def test_defaults_without_env(self, monkeypatch):
        from lorevault import paths

        monkeypatch.delenv("LOREVAULT_DB_PATH", raising=False)
        monkeypatch.delenv("LOREVAULT_OUTPUT_DIR", raising=False)
        assert paths.db_path() == paths.PROJECT_ROOT / "data" / "lorevault.db"
        assert paths.output_dir() == paths.PROJECT_ROOT / "output"


# ── failure detail tracking ──────────────────────────────────────────────────


class TestFailureTracking:
    def test_failed_rows_record_error_type_and_summary(self, tmp_path):
        cfg = make_cfg()
        runner, db = make_runner(tmp_path, cfg, _Fetcher(fail_urls={
            "https://example.com/2025/03/post-0",
        }))
        runner.run(max_pages=10)

        rows = db.recent_failures("ops_site")
        assert len(rows) == 1
        row = rows[0]
        assert row["site_id"] == "ops_site"
        assert row["http_status"] == 503
        assert row["error_msg"] == "server error 503"
        assert row["updated_at"]

        # site_runs carries a machine-readable failure summary
        latest = db.get_latest_run("ops_site")
        detail = json.loads(latest["error_detail"])
        assert detail[0]["url"] == "https://example.com/2025/03/post-0"
        assert detail[0]["status_code"] == 503
        assert detail[0]["error"] == "server error 503"

    def test_retry_failed_resets_rows_to_pending(self, tmp_path):
        cfg = make_cfg()
        runner, db = make_runner(tmp_path, cfg, _Fetcher(fail_urls={
            "https://example.com/2025/03/post-0",
        }))
        runner.run(max_pages=10)
        assert db.queue_stats("ops_site")["failed"] == 1

        requeued = db.retry_failed("ops_site")
        assert requeued == 1
        assert db.queue_stats("ops_site")["failed"] == 0
        assert db.queue_stats("ops_site")["pending"] == 1

        # After requeue the next run picks the failed URL back up
        runner2, _ = make_runner(tmp_path, cfg, _Fetcher())
        summary = runner2.run(max_pages=10)
        assert summary.pages_saved == 1  # post-0 recovered; post-1 was already done
        assert summary.pages_failed == 0
        assert len(list((tmp_path / "output").rglob("*.md"))) == 2

    def test_recent_failures_limit_and_newest_first(self, tmp_path):
        db = FrontierDB(tmp_path / "lorevault.db")
        urls = [f"https://example.com/2025/03/post-{i}" for i in range(5)]
        db.enqueue_urls("ops_site", urls)
        for url in urls:
            uh = hashlib.sha256(url.encode()).hexdigest()
            db.update_status(uh, "failed", 500, "boom")
        rows = db.recent_failures("ops_site", limit=3)
        assert len(rows) == 3
        times = [r["updated_at"] for r in rows]
        assert times == sorted(times, reverse=True)
        db.close()


# ── extractor plugin slot ───────────────────────────────────────────────────


GOOD_PLUGIN = '''\
from lorevault.extractor.html_extractor import ExtractedDocument


def extract(html: str, url: str) -> ExtractedDocument:
    return ExtractedDocument(
        url=url, title="Plugin Title", author="Plugin Author",
        published_at="2026-01-01", markdown="# Plugin Title\\n\\n" + html + "\\n",
    )
'''

BAD_SIG_PLUGIN = "def extract(html):\n    return html\n"

BAD_RET_PLUGIN = (
    "from lorevault.extractor.html_extractor import ExtractedDocument\n"
    "def extract(html: str, url: str) -> ExtractedDocument:\n"
    "    return 'plain string'\n"
)


class TestPluginSlot:
    def _write_plugin(self, tmp_path: Path, name: str, content: str) -> None:
        plugins_dir = tmp_path / "plugins"
        plugins_dir.mkdir(exist_ok=True)
        (plugins_dir / f"{name}.py").write_text(content, encoding="utf-8")

    def test_plugin_loaded_and_extract_called(self, tmp_path, monkeypatch):
        from lorevault.extractor import html_extractor

        self._write_plugin(tmp_path, "my_plugin", GOOD_PLUGIN)
        monkeypatch.setattr(html_extractor, "PLUGINS_DIR", tmp_path / "plugins")

        extractor = HtmlExtractor(mode="plugin", plugin="my_plugin")
        doc = extractor.extract("<p>hello</p>", "https://example.com/page")
        assert isinstance(doc, ExtractedDocument)
        assert doc.title == "Plugin Title"
        assert "<p>hello</p>" in doc.markdown

    def test_missing_plugin_file_raises_clear_error(self, tmp_path, monkeypatch):
        from lorevault.extractor import html_extractor

        monkeypatch.setattr(html_extractor, "PLUGINS_DIR", tmp_path / "plugins")
        with pytest.raises(FileNotFoundError, match="Plugin module not found"):
            load_plugin_extractor("no_such_plugin")

    def test_bad_signature_raises_clear_error(self, tmp_path, monkeypatch):
        from lorevault.extractor import html_extractor

        self._write_plugin(tmp_path, "bad_sig", BAD_SIG_PLUGIN)
        monkeypatch.setattr(html_extractor, "PLUGINS_DIR", tmp_path / "plugins")
        with pytest.raises(TypeError, match="must accept \\(html, url\\)"):
            load_plugin_extractor("bad_sig")

    def test_wrong_return_type_raises_clear_error(self, tmp_path, monkeypatch):
        from lorevault.extractor import html_extractor

        self._write_plugin(tmp_path, "bad_ret", BAD_RET_PLUGIN)
        monkeypatch.setattr(html_extractor, "PLUGINS_DIR", tmp_path / "plugins")
        extractor = HtmlExtractor(mode="plugin", plugin="bad_ret")
        with pytest.raises(TypeError, match="must return ExtractedDocument"):
            extractor.extract("<p>x</p>", "https://example.com/page")

    def test_config_validators(self):
        with pytest.raises(ValueError, match="plugin must name a module"):
            make_cfg(extractor={"mode": "plugin"})
        with pytest.raises(ValueError, match="only valid when extractor.mode"):
            make_cfg(extractor={"mode": "auto", "plugin": "some_plugin"})

    def test_enabled_flag_defaults_true(self):
        assert make_cfg().enabled is True
        assert make_cfg(enabled=False).enabled is False


# ── backup ──────────────────────────────────────────────────────────────────


class TestBackup:
    def test_backup_zips_db_and_output_tree(self, tmp_path, monkeypatch):
        import sqlite3
        import zipfile

        from lorevault import backup, paths

        db_file = tmp_path / "data" / "lorevault.db"
        db = FrontierDB(db_file)
        db.enqueue_urls("ops_site", ["https://example.com/a"])
        db.close()

        out_root = tmp_path / "output" / "ops_site"
        out_root.mkdir(parents=True)
        (out_root / "post_a.md").write_text("# A", encoding="utf-8")

        monkeypatch.setattr(paths, "db_path", lambda: db_file)
        monkeypatch.setattr(paths, "output_dir", lambda: out_root.parent)

        zip_path = backup.create_backup(tmp_path / "backups")
        assert zip_path.is_file()
        assert zip_path.name.startswith("lorevault-") and zip_path.suffix == ".zip"

        with zipfile.ZipFile(zip_path) as zf:
            names = zf.namelist()
            assert "lorevault.db" in names
            assert any(n.startswith("output/") and n.endswith("post_a.md")
                       for n in names)
            restored_db = zf.read("lorevault.db")

        # The restored database is readable and contains the queue row
        restored_file = tmp_path / "restored" / "lorevault.db"
        restored_file.parent.mkdir()
        restored_file.write_bytes(restored_db)
        restored_conn = sqlite3.connect(str(restored_file))
        count = restored_conn.execute(
            "SELECT COUNT(*) FROM crawl_queue"
        ).fetchone()[0]
        assert count == 1
        restored_conn.close()

    def test_backup_without_db_raises(self, tmp_path, monkeypatch):
        from lorevault import backup, paths

        monkeypatch.setattr(paths, "db_path", lambda: tmp_path / "missing.db")
        with pytest.raises(FileNotFoundError, match="Database not found"):
            backup.create_backup(tmp_path / "backups")


# ── runall enabled filtering ─────────────────────────────────────────────────


class TestRunAll:
    def test_runall_only_runs_enabled_sites(self, monkeypatch):
        import argparse

        from lorevault import cli

        sites = {
            "site_a": make_cfg(site_id="site_a"),
            "site_b": make_cfg(site_id="site_b", enabled=False),
        }
        ran: list[str] = []
        monkeypatch.setattr(cli, "load_all_sites", lambda: sites)
        monkeypatch.setattr(
            cli, "_execute_run",
            lambda cfg, site_id, max_pages, refresh: ran.append(site_id),
        )
        cli.cmd_runall(argparse.Namespace())

        assert ran == ["site_a"]

