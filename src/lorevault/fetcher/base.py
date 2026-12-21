"""Base fetcher abstractions: FetchResult dataclass and BaseFetcher ABC."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass
class FetchResult:
    """Result of a single URL fetch attempt."""

    url: str
    status_code: int
    final_url: str = ""
    html: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300 and self.error is None

    @property
    def is_html(self) -> bool:
        ct = self.headers.get("content-type", "")
        return "text/html" in ct or "application/xhtml+xml" in ct


class BaseFetcher(ABC):
    """Abstract base for pluggable fetcher implementations."""

    @abstractmethod
    def fetch(
        self,
        url: str,
        allowed_content_types: tuple[str, ...] | None = None,
        **kwargs: Any,
    ) -> FetchResult:
        """Fetch a single URL and return a FetchResult.

        ``allowed_content_types`` lets callers (e.g. sitemap discovery) opt
        in to non-HTML media types; when None only text/html and
        application/xhtml+xml are accepted (the body-fetch safety guard).
        """
        ...
