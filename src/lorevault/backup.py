"""Hot SQLite backup + zip packaging for `lv backup`.

Uses the SQLite native ``sqlite3.Connection.backup()`` API so the WAL file is
merged into the destination database safely (copying the .db file directly
while WAL mode is active can produce a torn/inconsistent backup). The backup
database and the entire output/ tree are then packed into one timestamped zip.
"""

from __future__ import annotations

import logging
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path

from lorevault import paths

logger = logging.getLogger(__name__)


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _hot_backup_db(src: Path, dest: Path) -> None:
    """Copy *src* into *dest* using SQLite's online backup API (WAL-safe)."""
    src_conn = sqlite3.connect(str(src))
    try:
        dest_conn = sqlite3.connect(str(dest))
        try:
            src_conn.backup(dest_conn)
        finally:
            dest_conn.close()
    finally:
        src_conn.close()


def create_backup(out_dir: str | Path = "backups") -> Path:
    """Back up the SQLite DB + output/ tree into a timestamped zip.

    Returns the path of the created .zip file.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    src = paths.db_path()
    if not src.is_file():
        raise FileNotFoundError(f"Database not found: {src} (run a crawl first)")

    stamp = _stamp()
    db_copy = out / f"lorevault-{stamp}.db"
    _hot_backup_db(src, db_copy)

    zip_path = out / f"lorevault-{stamp}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(db_copy, arcname="lorevault.db")
        out_root = paths.output_dir()
        if out_root.exists():
            for file in sorted(out_root.rglob("*")):
                if file.is_file():
                    zf.write(file, arcname=str(Path("output") / file.relative_to(out_root)))
        else:
            logger.info("output/ does not exist yet; backing up the database only")
    db_copy.unlink()
    logger.info("Backup created: %s", zip_path)
    return zip_path
