"""Reliability policy for the streaming LLM gateway."""
from __future__ import annotations

import random
import threading
import time


CONFIG = {
    "primary_model": "main-large",
    "fallback_model": "fallback-small",
    "max_attempts": 2,
    "request_timeout_s": 2.0,
    "max_inflight": 12,
    "tenant_rate_per_s": 10.0,
    "tenant_burst": 12,
    "breaker_failure_threshold": 5,
    "breaker_reset_s": 2.0,
}

_BACKOFF_BASE_S = 0.025
_BACKOFF_CAP_S = 0.200


def backoff_delay(attempt: int, retry_after_s: float | None, rng: random.Random) -> float:
    """Return a full-jitter delay with any provider-supplied minimum."""
    delay = _BACKOFF_BASE_S
    for _ in range(max(0, attempt - 1)):
        delay = min(_BACKOFF_CAP_S, 2 * delay)
        if delay == _BACKOFF_CAP_S:
            break
    return max(rng.uniform(0, delay), retry_after_s or 0)


def is_retryable(status: int) -> bool:
    """Retry transient upstream failures within the per-model attempt limit."""
    return status in (502, 503, 504)


class CircuitBreaker:
    """Track upstream failures and admit one recovery probe per open interval."""

    def __init__(self, failure_threshold: int, reset_s: float):
        self.failure_threshold = failure_threshold
        self.reset_s = reset_s
        self.state = "closed"
        self._failures = 0
        self._retry_at = 0.0
        self._generation = 0
        self._admission = threading.local()
        self._lock = threading.Lock()

    def allow(self) -> bool:
        with self._lock:
            if self.state == "half-open":
                return False
            if self.state == "open":
                if now() < self._retry_at:
                    return False
                self.state = "half-open"
            self._admission.generation = self._generation
            return True

    def record(self, success: bool) -> None:
        with self._lock:
            # In-flight calls from before opening cannot complete a new probe.
            generation = getattr(self._admission, "generation", self._generation)
            if self.state == "open" or generation != self._generation:
                return
            if success:
                self.state = "closed"
                self._failures = 0
                return

            self._failures += 1
            if self.state == "half-open" or self._failures >= self.failure_threshold:
                self.state = "open"
                self._retry_at = now() + self.reset_s
                self._generation += 1


class TokenBucket:
    """Limit each tenant's request rate while allowing short bursts."""

    def __init__(self, rate_per_s: float, burst: int):
        self.rate_per_s = rate_per_s
        self.burst = burst
        self._tokens = float(burst)
        self._updated_at = now()
        self._lock = threading.Lock()

    def allow(self) -> bool:
        with self._lock:
            timestamp = now()
            elapsed = timestamp - self._updated_at
            self._tokens = min(self.burst, self._tokens + elapsed * self.rate_per_s)
            self._updated_at = timestamp
            if self._tokens < 1:
                return False
            self._tokens -= 1
            return True


def should_shed(inflight: int, recent_p95_ttft_ms: float | None) -> bool:
    """Bound the shared queue using an admission limit on in-flight requests."""
    return inflight >= CONFIG["max_inflight"]


def now() -> float:
    return time.monotonic()
