"""Per-domain rate limiter with configurable jitter."""

from __future__ import annotations

import random
import time


class RateLimiter:
    """Enforce minimum delay between requests to the same domain, with jitter."""

    def __init__(self, min_delay_sec: float = 3.0, jitter_sec: float = 2.0) -> None:
        self.min_delay = min_delay_sec
        self.jitter = jitter_sec
        self._last_request: dict[str, float] = {}

    def wait(self, domain: str) -> float:
        """Block until enough time has elapsed since the last request to *domain*.
        Returns the actual sleep duration (for testing/logging).
        """
        now = time.monotonic()
        last = self._last_request.get(domain, 0.0)
        delay = self.min_delay + random.uniform(0, self.jitter)
        elapsed = now - last
        if elapsed < delay:
            sleep_time = delay - elapsed
            time.sleep(sleep_time)
            self._last_request[domain] = time.monotonic()
            return sleep_time
        self._last_request[domain] = now
        return 0.0

    def reset(self, domain: str | None = None) -> None:
        """Reset the rate limiter for a domain (or all domains)."""
        if domain is not None:
            self._last_request.pop(domain, None)
        else:
            self._last_request.clear()
