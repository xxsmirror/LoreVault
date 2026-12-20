"""Httpx-based fetcher with trust_env=False, explicit proxy, and content-type validation."""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

from lorevault.fetcher.base import BaseFetcher, FetchResult

logger = logging.getLogger(__name__)

# Only these content-types are accepted as HTML pages
_HTML_CONTENT_TYPES = {"text/html", "application/xhtml+xml"}


class HttpxFetcher(BaseFetcher):
    """HTTP fetcher that explicitly disables trust_env and only reads proxy from .env when use_proxy=True."""

    def __init__(
        self,
        timeout_sec: float = 20.0,
        max_bytes: int = 10_485_760,
        user_agent: str = "LoreVault/0.1 (Personal Local Knowledge Archiver; polite-crawler)",
        use_proxy: bool = False,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.timeout = timeout_sec
        self.max_bytes = max_bytes
        self.user_agent = user_agent
        self.use_proxy = use_proxy
        self._extra_headers = headers or {}

        # Resolve proxy URL ONLY when use_proxy=True
        self._proxy_url: str | None = None
        if use_proxy:
            self._proxy_url = os.getenv("LOREVAULT_PROXY_URL")
            if self._proxy_url:
                logger.info("Proxy enabled: LOREVAULT_PROXY_URL=%s", self._proxy_url)
            else:
                logger.warning(
                    "use_proxy=True but LOREVAULT_PROXY_URL not set; "
                    "proceeding without proxy"
                )

    def _build_client(self) -> httpx.Client:
        """Build an httpx.Client with trust_env=False (hard requirement)."""
        client_kwargs: dict[str, Any] = {
            "trust_env": False,  # CRITICAL: never read system proxy env vars
            "timeout": self.timeout,
            "follow_redirects": True,
            "headers": {
                "User-Agent": self.user_agent,
                **self._extra_headers,
            },
        }
        if self._proxy_url:
            client_kwargs["proxy"] = self._proxy_url
        return httpx.Client(**client_kwargs)

    def fetch(self, url: str, **kwargs: Any) -> FetchResult:
        """Fetch a single URL. Returns FetchResult with status, content, and headers."""
        try:
            with self._build_client() as client:
                resp = client.get(url)
                content = resp.content
                if len(content) > self.max_bytes:
                    return FetchResult(
                        url=url,
                        status_code=resp.status_code,
                        final_url=str(resp.url),
                        html=content[: self.max_bytes],
                        headers=dict(resp.headers),
                        error=f"Response exceeds max_bytes ({len(content)} > {self.max_bytes})",
                    )
                ct = resp.headers.get("content-type", "")
                # Only accept HTML / XHTML
                if not any(t in ct for t in _HTML_CONTENT_TYPES):
                    return FetchResult(
                        url=url,
                        status_code=resp.status_code,
                        final_url=str(resp.url),
                        html=content,
                        headers=dict(resp.headers),
                        error=f"Rejected content-type: {ct}",
                    )
                return FetchResult(
                    url=url,
                    status_code=resp.status_code,
                    final_url=str(resp.url),
                    html=content,
                    headers=dict(resp.headers),
                )
        except httpx.TimeoutException:
            return FetchResult(url=url, status_code=0, error="timeout")
        except httpx.ConnectError as exc:
            return FetchResult(url=url, status_code=0, error=f"connect_error: {exc}")
        except Exception as exc:
            return FetchResult(url=url, status_code=0, error=str(exc))
