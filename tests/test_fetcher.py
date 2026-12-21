"""Tests for fetcher layer: robots policy, circuit breaker, httpx fetcher (all offline via MockTransport)."""

from __future__ import annotations

import os
from unittest.mock import patch

import httpx
import pytest
from urllib.robotparser import RobotFileParser

from lorevault.fetcher.circuit_breaker import CircuitBreaker, CircuitBreakerOpen
from lorevault.fetcher.httpx_fetcher import HttpxFetcher
from lorevault.fetcher.rate_limit import RateLimiter
from lorevault.fetcher.robots import RobotsGatekeeper, clear_robots_cache


def _make_mock_transport(
    responses: list[tuple[int, bytes, dict[str, str]]],
) -> httpx.MockTransport:
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        if not queue:
            return httpx.Response(200, content=b"<html>ok</html>")
        status, body, headers = queue.pop(0)
        return httpx.Response(status, content=body, headers=headers)

    return httpx.MockTransport(handler)


class _FakeClient:
    def __init__(self, transport: httpx.MockTransport) -> None:
        self._real = httpx.Client(trust_env=False, transport=transport)

    def __enter__(self) -> httpx.Client:
        return self._real

    def __exit__(self, *args: object) -> None:
        self._real.close()


class TestRobotsPolicy:
    def setup_method(self):
        clear_robots_cache()
    def teardown_method(self):
        clear_robots_cache()
    def test_strict_disallows_blocked_path(self):
        gate = RobotsGatekeeper(policy="strict", user_agent="*")
        parser = RobotFileParser()
        parser.parse(["User-agent: *", "Disallow: /private/"])
        with patch.object(gate, "_get_parser", return_value=(parser, None)):
            assert gate.can_fetch("https://example.com/private/secret") is False
            assert gate.can_fetch("https://example.com/public/page") is True
    def test_warn_allows_blocked_path(self):
        gate = RobotsGatekeeper(policy="warn", user_agent="*")
        parser = RobotFileParser()
        parser.parse(["User-agent: *", "Disallow: /private/"])
        with patch.object(gate, "_get_parser", return_value=(parser, None)):
            assert gate.can_fetch("https://example.com/private/secret") is True
    def test_ignore_never_checks(self):
        gate = RobotsGatekeeper(policy="ignore", user_agent="*")
        with patch.object(gate, "_get_parser", side_effect=AssertionError("should not be called")):
            assert gate.can_fetch("https://example.com/anything") is True
    def test_strict_allows_when_robots_allows(self):
        gate = RobotsGatekeeper(policy="strict", user_agent="*")
        parser = RobotFileParser()
        parser.parse(["User-agent: *", "Allow: /"])
        with patch.object(gate, "_get_parser", return_value=(parser, None)):
            assert gate.can_fetch("https://example.com/page") is True
    def test_invalid_policy_raises(self):
        with pytest.raises(ValueError, match="policy"):
            RobotsGatekeeper(policy="bogus")
    def test_get_parser_fetches_with_configured_user_agent(self):
        # Regression: sites like ourworldindata.org return 403 to urllib's
        # default "Python-urllib" UA, which RobotFileParser.read() turns into
        # disallow_all=True (blocks every URL). _get_parser must fetch with
        # our configured UA and parse() the body instead.
        import urllib.request

        gate = RobotsGatekeeper(policy="strict", user_agent="LoreVault/0.1 test")
        captured = {}

        class _Resp:
            def __init__(self, body):
                self._body = body
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def read(self):
                return self._body

        def fake_urlopen(req, timeout=None):
            # urllib.request.Request capitalizes header keys ("User-Agent" -> "User-agent")
            captured["ua"] = req.headers.get("User-agent") or req.headers.get("User-Agent")
            return _Resp(b"Sitemap: https://example.com/sitemap.xml\n")

        with patch("lorevault.fetcher.robots.urllib.request.urlopen", side_effect=fake_urlopen):
            parser, _ = gate._get_parser("https://example.com/page")
        assert captured["ua"] == "LoreVault/0.1 test"
        # A robots.txt with only a Sitemap directive must allow all URLs.
        assert parser.can_fetch("LoreVault/0.1 test", "https://example.com/page") is True
        assert parser.disallow_all is False
    def test_get_parser_403_treated_as_allow_all(self):
        # If robots.txt is unreachable (e.g. network error), degrade to allow-all.
        gate = RobotsGatekeeper(policy="strict", user_agent="LoreVault/0.1 test")
        with patch("lorevault.fetcher.robots.urllib.request.urlopen", side_effect=OSError("boom")):
            parser, _ = gate._get_parser("https://example.com/page")
        assert parser.can_fetch("LoreVault/0.1 test", "https://example.com/anything") is True
    def test_crawl_delay_returned(self):
        gate = RobotsGatekeeper(policy="strict", user_agent="*")
        parser = RobotFileParser()
        parser.parse(["User-agent: *", "Crawl-delay: 5"])
        with patch.object(gate, "_get_parser", return_value=(parser, 5.0)):
            assert gate.get_crawl_delay("https://example.com/page") == 5.0


class TestCircuitBreaker:
    def test_no_trip_on_success(self):
        cb = CircuitBreaker(max_consecutive_errors=3)
        cb.record(200); cb.record(200); cb.record(200)
        assert cb.consecutive_errors == 0
    def test_trips_on_consecutive_429(self):
        cb = CircuitBreaker(max_consecutive_errors=3)
        cb.record(200); cb.record(429); cb.record(429)
        with pytest.raises(CircuitBreakerOpen):
            cb.record(429)
    def test_trips_on_consecutive_5xx(self):
        cb = CircuitBreaker(max_consecutive_errors=2)
        with pytest.raises(CircuitBreakerOpen):
            cb.record(503); cb.record(503)
    def test_resets_on_success_after_errors(self):
        cb = CircuitBreaker(max_consecutive_errors=3)
        cb.record(429); cb.record(429); cb.record(200)
        assert cb.consecutive_errors == 0
        cb.record(429); cb.record(429)
        assert cb.consecutive_errors == 2
    def test_custom_error_statuses(self):
        cb = CircuitBreaker(error_statuses={404}, max_consecutive_errors=2)
        cb.record(200); cb.record(404)
        with pytest.raises(CircuitBreakerOpen):
            cb.record(404)
    def test_403_trips(self):
        cb = CircuitBreaker(max_consecutive_errors=3)
        cb.record(403); cb.record(403)
        with pytest.raises(CircuitBreakerOpen):
            cb.record(403)


class TestHttpxFetcher:
    def test_fetches_html(self):
        transport = _make_mock_transport([(200, b"<html><body>hello</body></html>", {"content-type": "text/html; charset=utf-8"})])
        fetcher = HttpxFetcher()
        with patch("lorevault.fetcher.httpx_fetcher.httpx.Client", return_value=_FakeClient(transport)):
            result = fetcher.fetch("https://example.com/page")
        assert result.ok
        assert b"hello" in result.html
    def test_rejects_non_html_content_type(self):
        transport = _make_mock_transport([(200, b"%PDF-1.4 fake pdf", {"content-type": "application/pdf"})])
        fetcher = HttpxFetcher()
        with patch("lorevault.fetcher.httpx_fetcher.httpx.Client", return_value=_FakeClient(transport)):
            result = fetcher.fetch("https://example.com/file.pdf")
        assert not result.ok
        assert "Rejected content-type" in (result.error or "")
    def test_accepts_xhtml_content_type(self):
        transport = _make_mock_transport([(200, b"<html/>", {"content-type": "application/xhtml+xml"})])
        fetcher = HttpxFetcher()
        with patch("lorevault.fetcher.httpx_fetcher.httpx.Client", return_value=_FakeClient(transport)):
            result = fetcher.fetch("https://example.com/page")
        assert result.ok
    def test_rejects_text_xml_by_default(self):
        # Body-fetch guard must still reject XML sitemap responses
        transport = _make_mock_transport([(200, b"<urlset/>", {"content-type": "text/xml; charset=UTF-8"})])
        fetcher = HttpxFetcher()
        with patch("lorevault.fetcher.httpx_fetcher.httpx.Client", return_value=_FakeClient(transport)):
            result = fetcher.fetch("https://example.com/sitemap.xml")
        assert not result.ok
        assert "Rejected content-type" in (result.error or "")
    def test_accepts_text_xml_when_opted_in(self):
        transport = _make_mock_transport([(200, b"<urlset/>", {"content-type": "text/xml; charset=UTF-8"})])
        fetcher = HttpxFetcher()
        with patch("lorevault.fetcher.httpx_fetcher.httpx.Client", return_value=_FakeClient(transport)):
            result = fetcher.fetch(
                "https://example.com/sitemap.xml",
                allowed_content_types=("text/xml", "application/xml"),
            )
        assert result.ok
        assert b"<urlset/>" in result.html
    def test_max_bytes_truncation(self):
        big_body = b"x" * 20_000_000
        transport = _make_mock_transport([(200, big_body, {"content-type": "text/html"})])
        fetcher = HttpxFetcher(max_bytes=10_000_000)
        with patch("lorevault.fetcher.httpx_fetcher.httpx.Client", return_value=_FakeClient(transport)):
            result = fetcher.fetch("https://example.com/big")
        assert result.error is not None
        assert "exceeds max_bytes" in result.error
    def test_proxy_injected_when_use_proxy(self):
        with patch.dict(os.environ, {"LOREVAULT_PROXY_URL": "http://127.0.0.1:7897"}):
            fetcher = HttpxFetcher(use_proxy=True)
            assert fetcher._proxy_url == "http://127.0.0.1:7897"
    def test_no_proxy_when_use_proxy_false(self):
        with patch.dict(os.environ, {"LOREVAULT_PROXY_URL": "http://127.0.0.1:7897"}):
            fetcher = HttpxFetcher(use_proxy=False)
            assert fetcher._proxy_url is None
    def test_timeout_returns_error(self):
        class SlowClient:
            def __init__(self, **kwargs): pass
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def get(self, url): raise httpx.TimeoutException("timeout")
        with patch("lorevault.fetcher.httpx_fetcher.httpx.Client", return_value=SlowClient()):
            fetcher = HttpxFetcher()
            result = fetcher.fetch("https://example.com/slow")
        assert result.status_code == 0
        assert "timeout" in (result.error or "")
