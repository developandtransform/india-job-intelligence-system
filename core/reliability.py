"""Polite-scraping primitives shared by every connector: Retry-After parsing, jittered exponential back-off, per-key
cool-downs and a small circuit breaker.

Nothing here evades a website's limits. When a site says "slow down" (HTTP 429 / blocked) the code WAITS a bounded time,
retries a bounded number of times, and then STOPS asking that host for the rest of the run. No proxy rotation, no login
bypass, no header spoofing.
"""
from __future__ import annotations

import random
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable

DEFAULT_COOLDOWN_SECONDS = 900.0       # how long a host that returned 429 is left alone for the rest of this run
MAX_COOLDOWN_SECONDS = 3600.0

BLOCK_SIGNS = re.compile(r"\b(429|too many requests|rate[- ]?limit|blocked|captcha|forbidden|403|access denied)\b", re.I)


def parse_retry_after(value: str | None, cap: float = 60.0, now: datetime | None = None) -> float | None:
    """Seconds to wait from a Retry-After header (delta-seconds or an HTTP date), capped at ``cap``; None when absent/unreadable."""
    if value is None or str(value).strip() == "":
        return None
    text = str(value).strip()
    try:
        secs = float(text)
    except ValueError:
        try:
            when = parsedate_to_datetime(text)
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            secs = (when - (now or datetime.now(timezone.utc))).total_seconds()
        except (TypeError, ValueError):
            return None
    return max(0.0, min(secs, cap))


def backoff_delay(attempt: int, base: float = 2.0, cap: float = 30.0, jitter: float = 0.5,
                  rng: random.Random | None = None) -> float:
    """Exponential back-off with random jitter: base*2^attempt, capped, plus up to ``jitter`` (fraction) extra. attempt starts at 0."""
    raw = min(cap, base * (2 ** max(0, attempt)))
    r = rng or random
    return min(cap * (1 + jitter), raw * (1 + r.uniform(0.0, max(0.0, jitter))))


def looks_blocked(text: str) -> bool:
    """True when an error message says the site is rate limiting or blocking us (429 / blocked / captcha / forbidden)."""
    return bool(BLOCK_SIGNS.search(text or ""))


class CooldownRegistry:
    """Keys (a host, a job-board site) that must not be contacted again until a time has passed. In-memory: it lives for one run,
    which is deliberate - the next run starts from a fresh GitHub runner with a fresh address and a clean slate."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._until: dict[str, float] = {}
        self._reason: dict[str, str] = {}
        self.trips: dict[str, int] = {}

    def trip(self, key: str, seconds: float | None = None, reason: str = "") -> float:
        secs = min(MAX_COOLDOWN_SECONDS, max(1.0, seconds if seconds else DEFAULT_COOLDOWN_SECONDS))
        self._until[key] = self._clock() + secs
        self._reason[key] = reason or "rate limited"
        self.trips[key] = self.trips.get(key, 0) + 1
        return secs

    def remaining(self, key: str) -> float:
        return max(0.0, self._until.get(key, 0.0) - self._clock())

    def is_open(self, key: str) -> bool:
        return self.remaining(key) > 0

    def reason(self, key: str) -> str:
        return self._reason.get(key, "")

    def tripped_keys(self) -> list[str]:
        return sorted(k for k in self._until if self.trips.get(k))


class CircuitBreaker:
    """Opens after ``threshold`` consecutive failures of one key (or immediately via ``block``) and stays open for the run."""

    def __init__(self, threshold: int = 3) -> None:
        self.threshold = max(1, threshold)
        self._fails: dict[str, int] = {}
        self._open: dict[str, str] = {}

    def success(self, key: str) -> None:
        self._fails[key] = 0

    def failure(self, key: str, reason: str = "") -> bool:
        self._fails[key] = self._fails.get(key, 0) + 1
        if self._fails[key] >= self.threshold and key not in self._open:
            self._open[key] = reason or f"{self._fails[key]} failures in a row"
        return key in self._open

    def block(self, key: str, reason: str) -> None:
        """A 'we are blocked' answer is never worth repeating in the same run: open at once."""
        self._open.setdefault(key, reason)

    def is_open(self, key: str) -> bool:
        return key in self._open

    def reason(self, key: str) -> str:
        return self._open.get(key, "")
