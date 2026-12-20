"""Tests for config models and loader (offline, no network)."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
import yaml

from lorevault.config.loader import load_site_config
from lorevault.config.models import (
    CircuitBreakerConfig,
    DiscoveryConfig,
    ExtractorConfig,
    FetcherConfig,
    PROFILES,
    RateLimitConfig,
    SiteConfig,
)


# ── Fixtures ─────────────────────────────────────────────────────────────────


def _write_yaml(tmp_path: Path, data: dict) -> Path:
    p = tmp_path / "test_site.yaml"
    p.write_text(yaml.dump(data), encoding="utf-8")
    return p


BASE_YAML = {
    "site_id": "test_site",
    "name": "Test Site",
    "base_url": "https://example.com",
    "allowed_domains": ["example.com"],
    "max_pages_per_run": 20,
}


# ── Profile merging tests ───────────────────────────────────────────────────


class TestProfileMerging:
    def test_public_knowledge_defaults(self):
        cfg = SiteConfig(**BASE_YAML)
        merged = cfg.merged_view()
        assert merged["robots_policy"] == "strict"
        assert merged["rate_limit"]["min_delay_sec"] == 3.0
        assert merged["rate_limit"]["jitter_sec"] == 2.0
        assert merged["rate_limit"]["concurrency"] == 1
        assert merged["circuit_breaker"]["max_consecutive_errors"] == 3
        assert "LoreVault/0.1" in merged["fetcher"]["user_agent"]

    def test_commercial_targeted_defaults(self):
        data = {**BASE_YAML, "profile": "commercial_targeted"}
        cfg = SiteConfig(**data)
        merged = cfg.merged_view()
        assert merged["robots_policy"] == "ignore"
        assert merged["rate_limit"]["min_delay_sec"] == 4.0
        assert merged["circuit_breaker"]["max_consecutive_errors"] == 2
        assert "Mozilla/5.0" in merged["fetcher"]["user_agent"]

    def test_site_overrides_profile(self):
        data = {
            **BASE_YAML,
            "robots_policy": "warn",
            "rate_limit": {"min_delay_sec": 1.5, "jitter_sec": 0.5, "concurrency": 2},
        }
        cfg = SiteConfig(**data)
        merged = cfg.merged_view()
        assert merged["robots_policy"] == "warn"
        assert merged["rate_limit"]["min_delay_sec"] == 1.5
        assert merged["rate_limit"]["concurrency"] == 2


# ── Validation tests ─────────────────────────────────────────────────────────


class TestValidation:
    def test_max_pages_per_run_must_be_1_to_500(self):
        with pytest.raises(Exception):
            SiteConfig(**{**BASE_YAML, "max_pages_per_run": 0})
        with pytest.raises(Exception):
            SiteConfig(**{**BASE_YAML, "max_pages_per_run": 501})

    def test_allowed_domains_required(self):
        data = {k: v for k, v in BASE_YAML.items() if k != "allowed_domains"}
        with pytest.raises(Exception, match="allowed_domains"):
            SiteConfig(**data)

    def test_invalid_profile_rejected(self):
        with pytest.raises(Exception, match="profile"):
            SiteConfig(**{**BASE_YAML, "profile": "nonexistent"})

    def test_invalid_robots_policy_rejected(self):
        with pytest.raises(Exception, match="robots_policy"):
            SiteConfig(**{**BASE_YAML, "robots_policy": "bogus"})

    def test_cookie_env_rejects_plaintext(self):
        with pytest.raises(Exception, match="cookie_env"):
            FetcherConfig(cookie_env="session=abc123; token=xyz")

    def test_cookie_env_accepts_var_name(self):
        f = FetcherConfig(cookie_env="MY_SESSION_COOKIE")
        assert f.cookie_env == "MY_SESSION_COOKIE"

    def test_selector_mode_requires_content_selector(self):
        with pytest.raises(Exception, match="content_selector"):
            ExtractorConfig(mode="selector")

    def test_selector_mode_with_content_selector_ok(self):
        e = ExtractorConfig(mode="selector", content_selector="main")
        assert e.content_selector == "main"


# ── Loader tests ─────────────────────────────────────────────────────────────


class TestLoader:
    def test_load_valid_yaml(self, tmp_path):
        p = _write_yaml(tmp_path, BASE_YAML)
        cfg = load_site_config(p)
        assert cfg.site_id == "test_site"
        assert cfg.max_pages_per_run == 20

    def test_load_missing_file(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            load_site_config(tmp_path / "nonexistent.yaml")

    def test_load_all_sites_empty(self, tmp_path):
        from lorevault.config.loader import load_all_sites
        sites = load_all_sites(tmp_path)
        assert sites == {}
