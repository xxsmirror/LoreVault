"""SQLite WAL-mode task queue with schema for crawl_queue, documents, and site_runs."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA busy_timeout=5000;

CREATE TABLE IF NOT EXISTS crawl_queue (
    url_hash    TEXT PRIMARY KEY,
    site_id     TEXT NOT NULL,
    url         TEXT NOT NULL UNIQUE,
    status      TEXT NOT NULL DEFAULT 'pending',
    depth       INTEGER NOT NULL DEFAULT 0,
    retry_count INTEGER NOT NULL DEFAULT 0,
    http_status INTEGER,
    error_msg   TEXT,
    discovered_at TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_queue_site_status ON crawl_queue(site_id, status);

CREATE TABLE IF NOT EXISTS documents (
    url_hash    TEXT PRIMARY KEY,
    site_id     TEXT NOT NULL,
    url         TEXT NOT NULL,
    title       TEXT,
    author      TEXT,
    published_at TEXT,
    content_hash TEXT NOT NULL,
    etag        TEXT,
    last_modified TEXT,
    file_path   TEXT NOT NULL,
    word_count  INTEGER NOT NULL DEFAULT 0,
    fetched_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_docs_site ON documents(site_id);

CREATE TABLE IF NOT EXISTS site_runs (
    run_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id       TEXT NOT NULL,
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    pages_fetched INTEGER NOT NULL DEFAULT 0,
    pages_saved   INTEGER NOT NULL DEFAULT 0,
    pages_unchanged INTEGER NOT NULL DEFAULT 0,
    pages_failed  INTEGER NOT NULL DEFAULT 0,
    stop_reason   TEXT,
    error_detail  TEXT
);
"""

# Columns added after the initial v1.0 release; applied to pre-existing DBs too.
_POST_SCHEMA_MIGRATIONS = [
    "ALTER TABLE site_runs ADD COLUMN error_detail TEXT",
]


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class FrontierDB:
    """SQLite-backed frontier queue with WAL mode."""

    def __init__(self, db_path: str | Path = "data/lorevault.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA_SQL)
        self._migrate()
        self.conn.commit()

    def _migrate(self) -> None:
        """Apply post-schema columns to databases created before v1.1.0."""
        for sql in _POST_SCHEMA_MIGRATIONS:
            try:
                self.conn.execute(sql)
            except sqlite3.OperationalError:
                pass  # Column already exists
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "FrontierDB":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    # ── crawl_queue operations ───────────────────────────────────────────

    def enqueue_urls(
        self,
        site_id: str,
        urls: list[str],
        depth: int = 0,
    ) -> int:
        """Batch-insert URLs into crawl_queue. Returns count of newly inserted rows."""
        now = _utcnow_iso()
        inserted = 0
        for url in urls:
            uh = hashlib.sha256(url.encode("utf-8")).hexdigest()
            try:
                self.conn.execute(
                    """INSERT INTO crawl_queue
                       (url_hash, site_id, url, status, depth, discovered_at, updated_at)
                       VALUES (?, ?, ?, 'pending', ?, ?, ?)""",
                    (uh, site_id, url, depth, now, now),
                )
                inserted += 1
            except sqlite3.IntegrityError:
                pass
        self.conn.commit()
        return inserted

    def pop_next_pending(self, site_id: str) -> dict[str, Any] | None:
        """Return the next pending URL for a site (without claiming)."""
        row = self.conn.execute(
            """SELECT * FROM crawl_queue
               WHERE site_id = ? AND status = 'pending'
               ORDER BY discovered_at ASC LIMIT 1""",
            (site_id,),
        ).fetchone()
        return dict(row) if row else None

    def update_status(
        self,
        url_hash: str,
        status: str,
        http_status: int | None = None,
        error_msg: str | None = None,
    ) -> None:
        now = _utcnow_iso()
        self.conn.execute(
            """UPDATE crawl_queue SET status = ?, http_status = ?,
               error_msg = ?, updated_at = ? WHERE url_hash = ?""",
            (status, http_status, error_msg, now, url_hash),
        )
        self.conn.commit()

    def increment_retry(self, url_hash: str) -> None:
        now = _utcnow_iso()
        self.conn.execute(
            "UPDATE crawl_queue SET retry_count = retry_count + 1, updated_at = ? WHERE url_hash = ?",
            (now, url_hash),
        )
        self.conn.commit()

    def queue_stats(self, site_id: str | None = None) -> dict[str, int]:
        if site_id:
            rows = self.conn.execute(
                "SELECT status, COUNT(*) as cnt FROM crawl_queue WHERE site_id = ? GROUP BY status",
                (site_id,),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT status, COUNT(*) as cnt FROM crawl_queue GROUP BY status"
            ).fetchall()
        stats = {"pending": 0, "done": 0, "failed": 0, "skipped": 0}
        for row in rows:
            stats[row["status"]] = row["cnt"]
        return stats

    def pending_count(self, site_id: str) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) as cnt FROM crawl_queue WHERE site_id = ? AND status = 'pending'",
            (site_id,),
        ).fetchone()
        return row["cnt"]

    def recent_failures(
        self,
        site_id: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Return the most recent failed queue rows (newest first).

        Each row carries the failure timestamp, site, URL, HTTP status code
        and the recorded error reason so `lv errors` can render a clear table.
        """
        if site_id:
            rows = self.conn.execute(
                """SELECT site_id, url, http_status, error_msg, updated_at
                   FROM crawl_queue
                   WHERE site_id = ? AND status = 'failed'
                   ORDER BY updated_at DESC, rowid DESC
                   LIMIT ?""",
                (site_id, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                """SELECT site_id, url, http_status, error_msg, updated_at
                   FROM crawl_queue
                   WHERE status = 'failed'
                   ORDER BY updated_at DESC, rowid DESC
                   LIMIT ?""",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def retry_failed(self, site_id: str) -> int:
        """Reset failed queue rows back to pending so the next run retries them.

        Clears the stale error message and status code. Returns how many rows
        were requeued.
        """
        cur = self.conn.execute(
            """UPDATE crawl_queue
               SET status = 'pending', http_status = NULL, error_msg = NULL,
                   updated_at = ?
               WHERE site_id = ? AND status = 'failed'""",
            (_utcnow_iso(), site_id),
        )
        self.conn.commit()
        return cur.rowcount

    # ── documents operations ─────────────────────────────────────────────

    def upsert_document(self, doc: dict[str, Any]) -> None:
        now = _utcnow_iso()
        self.conn.execute(
            """INSERT OR REPLACE INTO documents
               (url_hash, site_id, url, title, author, published_at,
                content_hash, etag, last_modified, file_path, word_count,
                fetched_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                doc["url_hash"], doc["site_id"], doc["url"],
                doc.get("title"), doc.get("author"), doc.get("published_at"),
                doc["content_hash"], doc.get("etag"), doc.get("last_modified"),
                doc["file_path"], doc.get("word_count", 0),
                doc.get("fetched_at", now), now,
            ),
        )
        self.conn.commit()

    def document_count(self, site_id: str | None = None) -> int:
        if site_id:
            row = self.conn.execute(
                "SELECT COUNT(*) as cnt FROM documents WHERE site_id = ?", (site_id,)
            ).fetchone()
        else:
            row = self.conn.execute("SELECT COUNT(*) as cnt FROM documents").fetchone()
        return row["cnt"]

    # ── site_runs operations ─────────────────────────────────────────────

    def start_run(self, site_id: str) -> int:
        now = _utcnow_iso()
        cur = self.conn.execute(
            "INSERT INTO site_runs (site_id, started_at) VALUES (?, ?)",
            (site_id, now),
        )
        self.conn.commit()
        return cur.lastrowid

    def finish_run(
        self,
        run_id: int,
        pages_fetched: int = 0,
        pages_saved: int = 0,
        pages_unchanged: int = 0,
        pages_failed: int = 0,
        stop_reason: str = "completed",
        error_detail: str | None = None,
    ) -> None:
        now = _utcnow_iso()
        self.conn.execute(
            """UPDATE site_runs SET finished_at = ?, pages_fetched = ?,
               pages_saved = ?, pages_unchanged = ?, pages_failed = ?, stop_reason = ?,
               error_detail = ?
               WHERE run_id = ?""",
            (now, pages_fetched, pages_saved, pages_unchanged, pages_failed,
             stop_reason, error_detail, run_id),
        )
        self.conn.commit()

    def get_latest_run(self, site_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM site_runs WHERE site_id = ? ORDER BY run_id DESC LIMIT 1",
            (site_id,),
        ).fetchone()
        return dict(row) if row else None

    def get_done_documents(self, site_id: str) -> list[dict[str, Any]]:
        """Return all documents for a site (used by --refresh re-checks).

        Includes url / url_hash / etag / last_modified / content_hash / file_path
        so the runner can send conditional request headers and compare hashes.
        """
        rows = self.conn.execute(
            """SELECT url_hash, site_id, url, title, author, published_at,
                      content_hash, etag, last_modified, file_path, word_count,
                      fetched_at, updated_at
               FROM documents WHERE site_id = ? ORDER BY fetched_at ASC""",
            (site_id,),
        ).fetchall()
        return [dict(r) for r in rows]


    def __exit__(self, *args: Any) -> None:
        self.close()
