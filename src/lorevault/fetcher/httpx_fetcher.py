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

    def fetch(
        self,
        url: str,
        allowed_content_types: tuple[str, ...] | None = None,
        **kwargs: Any,
    ) -> FetchResult:
        """Fetch a single URL. Returns FetchResult with status, content, and headers.

        Optional kwargs:
            allowed_content_types: opt in to non-HTML media types (e.g. XML for
                sitemap discovery). When None, only text/html and
                application/xhtml+xml are accepted (body-fetch safety guard).
            if_none_match:    ETag value to send as If-None-Match (incremental refresh).
            if_modified_since: Last-Modified value to send as If-Modified-Since.
        """
        extra_headers: dict[str, str] = {}
        if_none_match = kwargs.get("if_none_match")
        if if_none_match:
            extra_headers["If-None-Match"] = if_none_match
        if_modified_since = kwargs.get("if_modified_since")
        if if_modified_since:
            extra_headers["If-Modified-Since"] = if_modified_since

        accepted = tuple(allowed_content_types) if allowed_content_types is not None else _HTML_CONTENT_TYPES

        try:
            with self._build_client() as client:
                # Streamed GET: the body is never buffered whole in memory.
                # Conditional headers (If-None-Match / If-Modified-Since) are
                # sent per-request so incremental refresh actually reaches the
                # server (v1.0 bug: they were built but never passed to httpx).
                with client.stream("GET", url, headers=extra_headers) as resp:
                    status_code = resp.status_code
                    final_url = str(resp.url)
                    resp_headers = dict(resp.headers)

                    # 1) Reject oversize responses before downloading the body.
                    length_header = resp_headers.get("content-length")
                    declared = None
                    if length_header is not None:
                        try:
                            declared = int(length_header)
                        except ValueError:
                            declared = None
                    if declared is not None and declared > self.max_bytes:
                        return FetchResult(
                            url=url,
                            status_code=status_code,
                            final_url=final_url,
                            headers=resp_headers,
                            error=(
                                f"Response Content-Length {declared} exceeds "
                                f"max_bytes ({declared} > {self.max_bytes})"
                            ),
                        )

                    # 2) Only accept allowed media types (HTML by default).
                    ct = resp_headers.get("content-type", "")
                    if not any(t in ct for t in accepted):
                        return FetchResult(
                            url=url,
                            status_code=status_code,
                            final_url=final_url,
                            headers=resp_headers,
                            error=f"Rejected content-type: {ct}",
                        )

                    # 3) Accumulate chunks and abort as soon as the budget is
                    #    exceeded (chunked responses without Content-Length).
                    chunks: list[bytes] = []
                    total = 0
                    exceeded = False
                    for chunk in resp.iter_bytes():
                        total += len(chunk)
                        if total > self.max_bytes:
                            exceeded = True
                            break
                        chunks.append(chunk)
                    if exceeded:
                        return FetchResult(
                            url=url,
                            status_code=status_code,
                            final_url=final_url,
                            html=b"".join(chunks),
                            headers=resp_headers,
                            error=(
                                f"Response body exceeds max_bytes "
                                f"({total} > {self.max_bytes})"
                            ),
                        )
                    return FetchResult(
                        url=url,
                        status_code=status_code,
                        final_url=final_url,
                        html=b"".join(chunks),
                        headers=resp_headers,
                    )
        except httpx.TimeoutException:
            return FetchResult(url=url, status_code=0, error="timeout")
        except httpx.ConnectError as exc:
            return FetchResult(url=url, status_code=0, error=f"connect_error: {exc}")
        except Exception as exc:
            return FetchResult(url=url, status_code=0, error=str(exc))

    def fetch_binary(self, url: str) -> bytes | None:
        """Download raw bytes (images, etc.) without HTML content-type validation.

        Reuses the fetcher's proxy / timeout / max_bytes guardrails. Returns
        None on any failure or oversize response so callers can degrade safely.
        """
        try:
            with self._build_client() as client:
                resp = client.get(url)
                content = resp.content
                if len(content) > self.max_bytes:
                    logger.warning(
                        "Binary %s exceeds max_bytes (%d > %d)",
                        url, len(content), self.max_bytes,
                    )
                    return None
                return content
        except Exception as exc:
            logger.warning("Binary fetch failed %s: %s", url, exc)
            return None
