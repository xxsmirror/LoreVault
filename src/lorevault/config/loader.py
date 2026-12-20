"""YAML site configuration loader with dotenv support."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from .models import SiteConfig

# Load .env from project root on import
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
load_dotenv(_PROJECT_ROOT / ".env")


def load_site_config(yaml_path: str | Path) -> SiteConfig:
    """Load and validate a single site YAML file."""
    path = Path(yaml_path)
    if not path.exists():
        raise FileNotFoundError(f"Site config not found: {path}")
    with open(path, encoding="utf-8") as f:
        raw: dict[str, Any] = yaml.safe_load(f)
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid YAML in {path}: expected a mapping")
    return SiteConfig.model_validate(raw)


def load_all_sites(sites_dir: str | Path | None = None) -> dict[str, SiteConfig]:
    """Load all site YAMLs from sites/ directory. Returns dict keyed by site_id."""
    if sites_dir is None:
        sites_dir = _PROJECT_ROOT / "sites"
    sites_dir = Path(sites_dir)
    result: dict[str, SiteConfig] = {}
    if not sites_dir.exists():
        return result
    for yml_file in sorted(sites_dir.glob("*.yaml")):
        cfg = load_site_config(yml_file)
        result[cfg.site_id] = cfg
    return result
