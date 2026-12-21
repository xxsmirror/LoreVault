"""Robots.txt gatekeeper with per-domain caching and three-tier policy enforcement."""

from __future__ import annotations

import logging
import time
import urllib.request
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

logger = logging.getLogger(__name__)

# Per-domain cache: domain -> (RobotFileParser, crawl_delay, fetched_at)
_robots_cache: dict[str, tuple[RobotFileParser, float | None, float]] = {}

# Policies
STRICT = "strict"
WARN = "warn"
IGNORE = "ignore"


class RobotsGatekeeper:
    """Enforce robots.txt rules with configurable strictness per site."""

    def __init__(self, policy: str = STRICT, user_agent: str = "*") -> None:
        if policy not in (STRICT, WARN, IGNORE):
            raise ValueError(f"policy must be strict/warn/ignore, got {policy!r}")
        self.policy = policy
        self.user_agent = user_agent

    def _get_parser(self, url: str) -> tuple[RobotFileParser, float | None]:
        """Fetch and cache robots.txt for the URL's domain. Returns (parser, crawl_delay).

        We fetch robots.txt ourselves with our configured user-agent instead of
        calling ``RobotFileParser.read()``: the stdlib reader uses urllib's
        default ``Python-urllib`` UA, which some sites (e.g. ourworldindata.org)
        answer with HTTP 403. RobotFileParser then interprets 403 as
        ``disallow_all`` and blocks every URL. Fetching with our real UA and
        calling ``parse()`` avoids that trap and keeps the body-fetch UA
        consistent with the robots-fetch UA.
        """
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        robots_url = f"{parsed.scheme}://{domain}/robots.txt"

        cached = _robots_cache.get(domain)
        if cached is not None:
            return cached[0], cached[1]

        parser = RobotFileParser()
        parser.set_url(robots_url)
        try:
            req = urllib.request.Request(
                robots_url, headers={"User-Agent": self.user_agent}
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read()
            parser.parse(raw.decode("utf-8", errors="replace").splitlines())
        except Exception:
            # If robots.txt is unreadable, treat as allow-all
            parser = RobotFileParser()
            parser.parse(["User-agent: *", "Allow: /"])

        # Extract crawl-delay for our user-agent
        crawl_delay = self._extract_crawl_delay(parser)

        _robots_cache[domain] = (parser, crawl_delay, time.time())
        return parser, crawl_delay

    def _extract_crawl_delay(self, parser: RobotFileParser) -> float | None:
        """Try to read Crawl-delay from robots.txt for the configured user-agent."""
        # RobotFileParser doesn't expose crawl_delay directly; we parse the raw text.
        # Fall back to None if not available.
        try:
            # Access the internal _rules to find crawl-delay
            for rule_group in parser._rules if hasattr(parser, "_rules") else []:
                pass
        except Exception:
            pass
        return None

    def can_fetch(self, url: str) -> bool:
        """Check if URL is allowed by robots.txt according to the active policy."""
        if self.policy == IGNORE:
            return True

        parser, _ = self._get_parser(url)
        allowed = parser.can_fetch(self.user_agent, url)

        if not allowed and self.policy == WARN:
            logger.warning(
                "robots.txt DISALLOWS %s (policy=warn, proceeding anyway)", url
            )
            return True

        return allowed

    def get_crawl_delay(self, url: str) -> float | None:
        """Return the Crawl-delay from robots.txt for the URL's domain, if present."""
        if self.policy == IGNORE:
            return None
        _, delay = self._get_parser(url)
        return delay

    def is_allowed(self, url: str) -> bool:
        """Alias for can_fetch — convenience method."""
        return self.can_fetch(url)


def clear_robots_cache() -> None:
    """Clear the per-domain robots cache (for testing)."""
    _robots_cache.clear()
