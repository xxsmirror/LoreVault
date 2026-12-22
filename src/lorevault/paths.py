"""Project path resolution with .env overrides.

- LOREVAULT_OUTPUT_DIR: Markdown 落盘根目录（默认 <root>/output）
- LOREVAULT_DB_PATH:    SQLite 队列/审计库路径（默认 <root>/data/lorevault.db）

.paths 模块在 config.loader 导入 .env 之后被读取，因此 .env 中的覆盖值
对 CLI 与 runner 全局生效；相对路径一律相对项目根目录解析。
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def db_path() -> Path:
    """Resolve the SQLite database path (LOREVAULT_DB_PATH override or default)."""
    override = os.getenv("LOREVAULT_DB_PATH")
    if override:
        path = Path(override)
        return path if path.is_absolute() else PROJECT_ROOT / path
    return PROJECT_ROOT / "data" / "lorevault.db"


def output_dir() -> Path:
    """Resolve the Markdown output root (LOREVAULT_OUTPUT_DIR override or default)."""
    override = os.getenv("LOREVAULT_OUTPUT_DIR")
    if override:
        path = Path(override)
        return path if path.is_absolute() else PROJECT_ROOT / path
    return PROJECT_ROOT / "output"
