"""Circuit breaker: exponential backoff on consecutive 403/429/5xx errors."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


class CircuitBreakerOpen(Exception):
    """Raised when the circuit breaker trips and the site must stop."""


@dataclass
class CircuitBreaker:
    """Track consecutive error responses and trip when threshold is reached.

    error_statuses: set of HTTP status codes that count as errors.
    max_consecutive_errors: trip after this many consecutive errors.
    base_backoff_sec: initial backoff before retry (doubles each consecutive error).
    max_backoff_sec: cap on backoff duration.
    """

    error_statuses: set[int] = field(
        default_factory=lambda: {403, 429, 500, 502, 503, 504}
    )
    max_consecutive_errors: int = 3
    base_backoff_sec: float = 2.0
    max_backoff_sec: float = 120.0

    _consecutive_errors: int = 0
    _domain: str = ""

    def record(self, status_code: int, domain: str = "") -> None:
        """Record a response status. Trips if consecutive errors exceed threshold."""
        if status_code in self.error_statuses:
            self._consecutive_errors += 1
            backoff = min(
                self.base_backoff_sec * (2 ** (self._consecutive_errors - 1)),
                self.max_backoff_sec,
            )
            logger.warning(
                "Circuit breaker: %d consecutive errors (status=%d), "
                "backoff=%.1fs",
                self._consecutive_errors,
                status_code,
                backoff,
            )
            if self._consecutive_errors >= self.max_consecutive_errors:
                raise CircuitBreakerOpen(
                    f"Circuit breaker tripped after {self._consecutive_errors} "
                    f"consecutive errors (last status={status_code})"
                )
        else:
            self._consecutive_errors = 0

    @property
    def consecutive_errors(self) -> int:
        return self._consecutive_errors

    def reset(self) -> None:
        """Manually reset the consecutive error counter."""
        self._consecutive_errors = 0
