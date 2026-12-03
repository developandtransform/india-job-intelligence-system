"""One HTTP client used by every connector: timeouts, retries with back-off, polite rate limiting."""
from __future__ import annotations

import logging
import random
import threading
import time
from typing import Any, Callable
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from core.reliability import CooldownRegistry, backoff_delay, parse_retry_after

log = logging.getLogger("http")

# Hosts that need more spacing between requests than the global delay (seconds between two requests to the same host).
DEFAULT_HOST_DELAYS = {"myworkdayjobs.com": 2.5, "linkedin.com": 3.0}


class HostCoolingDown(requests.exceptions.RequestException):
    """The host answered HTTP 429 earlier in this run; it is left alone (no request is sent) until the cool-down ends."""

USER_AGENT = ("Mozilla/5.0 (compatible; IndiaJobIntelligence/1.0; personal job-search tracker; "
              "public endpoints only)")


class HttpClient:
    """Thin wrapper over ``requests.Session``.

    * every request has a timeout
    * GET/HEAD: 429/5xx retried with capped, jittered exponential back-off (honours ``Retry-After``, max 60 s);
      POST is never retried automatically; 4xx other than 429 (auth, permission, bad request) are never retried
    * a minimum delay between two requests to the same host (rate limiting)
    """

    def __init__(self, timeout: float = 25.0, max_retries: int = 3, delay: float = 1.0,
                 host_delays: dict[str, float] | None = None, sleep: Callable[[float], None] = time.sleep,
                 rng: random.Random | None = None, clock: Callable[[], float] = time.monotonic,
                 post_retries: int = 2, retry_after_cap: float = 30.0) -> None:
        self.timeout = timeout
        self.delay = max(0.0, delay)
        self.host_delays = dict(DEFAULT_HOST_DELAYS if host_delays is None else host_delays) if delay > 0 else {}
        self._sleep, self._rng, self._clock = sleep, rng or random.Random(), clock
        self.post_retries = max(0, post_retries)
        self.retry_after_cap = retry_after_cap
        self.cooldowns = CooldownRegistry(clock)
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()
        self.session = requests.Session()
        # Only idempotent methods are retried automatically. POST is NEVER retried here: an Apify "start run" POST
        # that was retried after a 5xx could start a second PAID run. Callers that need POST retries do it explicitly.
        # Back-off is exponential, capped (backoff_max), jittered, and Retry-After is honoured up to retry_after_max seconds.
        retry = Retry(total=max_retries, backoff_factor=1.5, backoff_max=30, backoff_jitter=0.5,
                      status_forcelist=(429, 500, 502, 503, 504), allowed_methods=frozenset({"GET", "HEAD"}),
                      respect_retry_after_header=True, retry_after_max=60, raise_on_status=False)
        adapter = HTTPAdapter(max_retries=retry, pool_connections=4, pool_maxsize=8)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json, text/html;q=0.9, */*;q=0.5"})

    def _gap(self, host: str) -> float:
        gap = self.delay
        for suffix, d in self.host_delays.items():
            if host == suffix or host.endswith("." + suffix):
                gap = max(gap, d)
        return gap

    def _throttle(self, url: str) -> None:
        """Minimum spacing between two requests to the same host, plus up to 40% random jitter (no machine-regular rhythm)."""
        host = urlparse(url).netloc
        gap = self._gap(host)
        with self._lock:
            spacing = gap * (1 + self._rng.uniform(0.0, 0.4)) if gap > 0 else 0.0
            wait = self._last.get(host, 0.0) + spacing - self._clock()
            if wait > 0:
                self._sleep(wait)
            self._last[host] = self._clock()

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        """``cooldown=True`` opts a call into the per-host 429 cool-down (used by the career-page / ATS connectors only: Apify
        and the AI providers have their own, safer failover logic and must never be blocked by a shared cool-down).
        ``idempotent=True`` marks a POST that only READS (e.g. a Workday job search) so a 429 may be retried a bounded number of times."""
        use_cooldown = bool(kwargs.pop("cooldown", False))
        idempotent = bool(kwargs.pop("idempotent", False))
        host = urlparse(url).netloc
        if use_cooldown and self.cooldowns.is_open(host):
            raise HostCoolingDown(f"{host} is cooling down after HTTP 429 ({self.cooldowns.remaining(host):.0f}s left); "
                                  "not contacted again in this run")
        kwargs.setdefault("timeout", self.timeout)
        attempt = 0
        while True:
            self._throttle(url)
            resp = self.session.request(method, url, **kwargs)
            if resp.status_code != 429:
                return resp
            wait = parse_retry_after(resp.headers.get("Retry-After"), cap=self.retry_after_cap)
            if method.upper() == "POST" and idempotent and attempt < self.post_retries:
                pause = wait if wait is not None else backoff_delay(attempt, 2.0, self.retry_after_cap, 0.5, self._rng)
                log.warning("HTTP 429 from %s; retry %d/%d after %.1fs", host, attempt + 1, self.post_retries, pause)
                self._sleep(pause)
                attempt += 1
                continue
            if use_cooldown:
                secs = self.cooldowns.trip(host, parse_retry_after(resp.headers.get("Retry-After"), cap=3600.0) or None, "HTTP 429")
                log.warning("HTTP 429 from %s persisted; the host is left alone for the rest of this run (%.0fs)", host, secs)
            return resp

    def get(self, url: str, **kw: Any) -> requests.Response:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw: Any) -> requests.Response:
        return self.request("POST", url, **kw)

    def get_json(self, url: str, **kw: Any) -> Any:
        resp = self.get(url, **kw)
        resp.raise_for_status()
        return resp.json()

    def post_json(self, url: str, **kw: Any) -> Any:
        resp = self.post(url, **kw)
        resp.raise_for_status()
        return resp.json()
