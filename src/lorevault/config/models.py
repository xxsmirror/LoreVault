"""Pydantic models for site YAML configuration with profile merging."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator


# ── Profile presets ──────────────────────────────────────────────────────────

PUBLIC_KNOWLEDGE_DEFAULTS: dict[str, Any] = {
    "robots_policy": "strict",
    "rate_limit": {"min_delay_sec": 3.0, "jitter_sec": 2.0, "concurrency": 1},
    "circuit_breaker": {
        "max_consecutive_errors": 3,
        "error_statuses": [403, 429, 500, 502, 503, 504],
    },
    "fetcher": {
        "engine": "httpx",
        "user_agent": "LoreVault/0.1 (Personal Local Knowledge Archiver; polite-crawler)",
    },
}

COMMERCIAL_TARGETED_DEFAULTS: dict[str, Any] = {
    "robots_policy": "ignore",
    "rate_limit": {"min_delay_sec": 4.0, "jitter_sec": 2.5, "concurrency": 1},
    "circuit_breaker": {
        "max_consecutive_errors": 2,
        "error_statuses": [403, 429, 500, 502, 503, 504],
    },
    "fetcher": {
        "engine": "httpx",
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
    },
}

PROFILES: dict[str, dict[str, Any]] = {
    "public_knowledge": PUBLIC_KNOWLEDGE_DEFAULTS,
    "commercial_targeted": COMMERCIAL_TARGETED_DEFAULTS,
}

# ── Sub-models ───────────────────────────────────────────────────────────────


class RateLimitConfig(BaseModel):
    min_delay_sec: float = Field(default=3.0, ge=0)
    jitter_sec: float = Field(default=2.0, ge=0)
    concurrency: int = Field(default=1, ge=1)


class CircuitBreakerConfig(BaseModel):
    max_consecutive_errors: int = Field(default=3, ge=1)
    error_statuses: list[int] = Field(default_factory=lambda: [403, 429, 500, 502, 503, 504])


class FetcherConfig(BaseModel):
    engine: str = "httpx"
    timeout_sec: float = Field(default=20.0, ge=1)
    max_bytes: int = Field(default=10_485_760, ge=1024)
    user_agent: str = ""
    cookie_env: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)

    @field_validator("cookie_env")
    @classmethod
    def cookie_env_must_be_name(cls, v: str | None) -> str | None:
        if v is not None and ("=" in v or ";" in v):
            raise ValueError("cookie_env must be an env var name, not a plaintext cookie")
        return v


class DiscoveryConfig(BaseModel):
    mode: str = "sitemap"
    entry_urls: list[str] = Field(default_factory=list)
    link_selector: str | None = None
    next_page_selector: str | None = None
    max_discovery_pages: int = Field(default=5, ge=1)
    include_patterns: list[str] = Field(default_factory=list)
    exclude_patterns: list[str] = Field(default_factory=list)


class ExtractorConfig(BaseModel):
    mode: str = "auto"
    content_selector: str | None = None
    remove_selectors: list[str] = Field(default_factory=list)
    download_images: bool = False
    preserve_embed_links: bool = True
    plugin: str | None = None

    @model_validator(mode="after")
    def selector_requires_content_selector(self) -> "ExtractorConfig":
        if self.mode == "selector" and not self.content_selector:
            raise ValueError("content_selector required when extractor.mode is 'selector'")
        return self

    @model_validator(mode="after")
    def plugin_mode_requires_plugin_name(self) -> "ExtractorConfig":
        if self.mode == "plugin" and not self.plugin:
            raise ValueError(
                "plugin must name a module under plugins/ when extractor.mode is 'plugin'"
            )
        if self.plugin and self.mode != "plugin":
            raise ValueError("extractor.plugin is only valid when extractor.mode is 'plugin'")
        return self


class SiteConfig(BaseModel):
    site_id: str
    name: str = ""
    profile: str = "public_knowledge"
    base_url: str
    allowed_domains: list[str] = Field(default_factory=list)
    use_proxy: bool = False
    robots_policy: str | None = None
    max_pages_per_run: int = Field(default=50, ge=1, le=500)
    enabled: bool = True

    discovery: DiscoveryConfig = Field(default_factory=DiscoveryConfig)
    rate_limit: RateLimitConfig = Field(default_factory=RateLimitConfig)
    circuit_breaker: CircuitBreakerConfig = Field(default_factory=CircuitBreakerConfig)
    fetcher: FetcherConfig = Field(default_factory=FetcherConfig)
    extractor: ExtractorConfig = Field(default_factory=ExtractorConfig)

    @field_validator("profile")
    @classmethod
    def profile_must_be_valid(cls, v: str) -> str:
        if v not in PROFILES:
            raise ValueError(f"profile must be one of {list(PROFILES.keys())}")
        return v

    @field_validator("robots_policy")
    @classmethod
    def robots_policy_valid(cls, v: str | None) -> str | None:
        if v is not None and v not in ("strict", "warn", "ignore"):
            raise ValueError("robots_policy must be 'strict', 'warn', or 'ignore'")
        return v

    @model_validator(mode="after")
    def validate_allowed_domains_nonempty(self) -> "SiteConfig":
        if not self.allowed_domains:
            raise ValueError("allowed_domains must not be empty")
        return self

    def merged_view(self) -> dict[str, Any]:
        """Return the fully-merged effective configuration (profile defaults + overrides)."""
        profile_defaults = PROFILES[self.profile]
        fields_set = self.model_fields_set
        merged: dict[str, Any] = {}

        # robots_policy: use site override if set, else profile default
        merged["robots_policy"] = self.robots_policy or profile_defaults["robots_policy"]

        # rate_limit: use profile defaults for fields not explicitly set
        if "rate_limit" in fields_set:
            merged["rate_limit"] = {
                "min_delay_sec": self.rate_limit.min_delay_sec,
                "jitter_sec": self.rate_limit.jitter_sec,
                "concurrency": self.rate_limit.concurrency,
            }
        else:
            merged["rate_limit"] = profile_defaults["rate_limit"]

        # circuit_breaker: use profile defaults for fields not explicitly set
        if "circuit_breaker" in fields_set:
            merged["circuit_breaker"] = {
                "max_consecutive_errors": self.circuit_breaker.max_consecutive_errors,
                "error_statuses": self.circuit_breaker.error_statuses,
            }
        else:
            merged["circuit_breaker"] = profile_defaults["circuit_breaker"]

        # fetcher: merge profile defaults with site overrides
        fetcher_defaults = profile_defaults["fetcher"]
        merged["fetcher"] = {
            "engine": self.fetcher.engine,
            "timeout_sec": self.fetcher.timeout_sec,
            "max_bytes": self.fetcher.max_bytes,
            "user_agent": self.fetcher.user_agent or fetcher_defaults["user_agent"],
            "cookie_env": self.fetcher.cookie_env,
            "headers": self.fetcher.headers,
        }

        merged["discovery"] = self.discovery.model_dump()
        merged["extractor"] = self.extractor.model_dump()
        merged["site_id"] = self.site_id
        merged["name"] = self.name
        merged["profile"] = self.profile
        merged["base_url"] = self.base_url
        merged["allowed_domains"] = self.allowed_domains
        merged["use_proxy"] = self.use_proxy
        merged["max_pages_per_run"] = self.max_pages_per_run
        merged["enabled"] = self.enabled
        return merged

