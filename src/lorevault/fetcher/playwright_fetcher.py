"""Playwright dynamic-render fetcher slot (lazy import, optional dependency).

This module implements the ``BaseFetcher`` interface using Playwright's
synchronous Chromium API. Playwright is intentionally NOT imported at module
load time: the engine is only loaded when a site config selects
``fetcher.engine: playwright``. If the package (or its browser kernel) is not
installed, ``PlaywrightNotInstalled`` is raised with a clear install hint so
the rest of the stack keeps working with ``httpx``.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from lorevault.fetcher.base import BaseFetcher, FetchResult

logger = logging.getLogger(__name__)


class PlaywrightNotInstalled(RuntimeError):
    """Raised when Playwright or its browser kernel is missing."""


INSTALL_HINT = (
    "Playwright is not installed. Install it with:\n"
    "  pip install playwright\n"
    "  playwright install chromium\n"
    "Then set fetcher.engine: playwright in your site YAML to use this engine."
)


class PlaywrightFetcher(BaseFetcher):
    """Dynamic-render fetcher backed by Playwright Chromium.

    Reads LOREVAULT_PROXY_URL, custom headers and an optional cookie env var,
    all resolved at fetch time (never hardcoded).
    """

    def __init__(
        self,
        timeout_sec: float = 20.0,
        max_bytes: int = 10_485_760,
        user_agent: str = "",
        use_proxy: bool = False,
        headers: dict[str, str] | None = None,
        cookie_env: str | None = None,
    ) -> None:
        self.timeout = timeout_sec
        self.max_bytes = max_bytes
        self.user_agent = user_agent
        self.use_proxy = use_proxy
        self.headers = headers or {}
        self.cookie_env = cookie_env

    def _load_sync_playwright(self):
        """Lazily import Playwright; raise a friendly error if unavailable."""
        try:
            from playwright.sync_api import sync_playwright  # type: ignore
        except ImportError as exc:  # pragma: no cover - depends on env
            raise PlaywrightNotInstalled(INSTALL_HINT) from exc
        return sync_playwright

    def _resolve_proxy(self) -> str | None:
        if not self.use_proxy:
            return None
        return os.getenv("LOREVAULT_PROXY_URL")

    def _resolve_cookies(self) -> list[dict[str, str]]:
        if not self.cookie_env:
            return []
        raw = os.getenv(self.cookie_env)
        if not raw:
            return []
        # Very small cookie jar: "name=value; name2=value2"
        cookies: list[dict[str, str]] = []
        for pair in raw.split(";"):
            pair = pair.strip()
            if "=" not in pair:
                continue
            name, value = pair.split("=", 1)
            cookies.append({"name": name.strip(), "value": value.strip()})
        return cookies

    def fetch(self, url: str, **kwargs: Any) -> FetchResult:
        """Render *url* with Chromium and return the serialized HTML."""
        sync_playwright = self._load_sync_playwright()
        proxy_url = self._resolve_proxy()
        cookies = self._resolve_cookies()

        try:
            with sync_playwright() as pw:
                launch_kwargs: dict[str, Any] = {"headless": True}
                if proxy_url:
                    launch_kwargs["proxy"] = {"server": proxy_url}
                browser = pw.chromium.launch(**launch_kwargs)
                context_kwargs: dict[str, Any] = {
                    "user_agent": self.user_agent or None,
                    "viewport": {"width": 1280, "height": 900},
                }
                if self.headers:
                    context_kwargs["extra_http_headers"] = dict(self.headers)
                context = browser.new_context(**context_kwargs)
                if cookies:
                    # Playwright needs a domain to attach cookies to
                    from urllib.parse import urlparse

                    domain = urlparse(url).hostname or ""
                    context.add_cookies(
                        [{**c, "domain": domain, "path": "/"} for c in cookies]
                    )
                page = context.new_page()
                try:
                    response = page.goto(url, wait_until="domcontentloaded",
                                         timeout=int(self.timeout * 1000))
                    status = response.status if response else 200
                    html = page.content()
                finally:
                    context.close()
                    browser.close()
        except PlaywrightNotInstalled:
            raise
        except Exception as exc:
            return FetchResult(url=url, status_code=0, error=f"playwright_error: {exc}")

        if len(html.encode("utf-8")) > self.max_bytes:
            return FetchResult(
                url=url,
                status_code=status,
                final_url=url,
                html=html.encode("utf-8")[: self.max_bytes],
                headers={"content-type": "text/html"},
                error=f"Response exceeds max_bytes ({len(html)} > {self.max_bytes})",
            )

        return FetchResult(
            url=url,
            status_code=status,
            final_url=url,
            html=html.encode("utf-8"),
            headers={"content-type": "text/html"},
        )
