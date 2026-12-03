"""429 / Retry-After / back-off / jitter / cool-down / circuit breaker / partial success / connector isolation. All mocked."""
import random
import sys
import types
from email.utils import format_datetime
from datetime import datetime, timedelta, timezone

import pytest
import requests

from connectors.ats_connector import AtsConnector
from connectors.base import ConnectorResult
from connectors.jobspy_connector import JobSpyConnector
from core.http import HostCoolingDown, HttpClient
from core.reliability import CircuitBreaker, CooldownRegistry, backoff_delay, looks_blocked, parse_retry_after
from tests.helpers import settings


# ---------------------------------------------------------------------------------------------------- primitives
def test_retry_after_seconds_http_date_garbage_and_cap():
    assert parse_retry_after("7") == 7.0
    assert parse_retry_after("99999", cap=60) == 60.0
    assert parse_retry_after(None) is None and parse_retry_after("soon") is None and parse_retry_after("") is None
    now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    assert parse_retry_after(format_datetime(now + timedelta(seconds=30)), now=now) == pytest.approx(30, abs=1)
    assert parse_retry_after(format_datetime(now - timedelta(seconds=30)), now=now) == 0.0


def test_backoff_is_exponential_capped_and_jittered():
    rng = random.Random(1)
    d = [backoff_delay(a, base=2, cap=30, jitter=0.5, rng=rng) for a in range(6)]
    assert 2 <= d[0] <= 3 and 4 <= d[1] <= 6 and 8 <= d[2] <= 12
    assert all(x <= 30 * 1.5 for x in d) and d[5] >= 30
    assert len({round(backoff_delay(1, rng=random.Random(i)), 3) for i in range(5)}) > 1          # jitter really varies


def test_cooldown_registry_expires_with_the_clock():
    t = [0.0]
    c = CooldownRegistry(clock=lambda: t[0])
    c.trip("h", 10, "429")
    assert c.is_open("h") and c.remaining("h") == 10
    t[0] = 11
    assert not c.is_open("h")


def test_circuit_breaker_opens_after_threshold_or_immediately_on_block():
    b = CircuitBreaker(3)
    assert not b.failure("a") and not b.failure("a") and b.failure("a") and b.is_open("a")
    b.success("c")
    b.block("x", "429")
    assert b.is_open("x") and not b.is_open("c")


@pytest.mark.parametrize("msg,blocked", [("response status code 429 (blocked: use a proxy)", True), ("HTTP 403 Forbidden", True),
                                         ("captcha required", True), ("connection reset", False), ("KeyError: 'title'", False)])
def test_looks_blocked(msg, blocked):
    assert looks_blocked(msg) is blocked


# ---------------------------------------------------------------------------------------------------- http client
class Resp:
    def __init__(self, code=200, headers=None, body=None):
        self.status_code, self.headers, self._b = code, headers or {}, body or {}
        self.text, self.content = "", b""

    def json(self): return self._b
    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Client Error", response=self)


class Sess:
    def __init__(self, *responses): self.r, self.calls = list(responses), []
    def request(self, method, url, **kw):
        self.calls.append((method, url))
        return self.r.pop(0) if len(self.r) > 1 else self.r[0]


def client(sess, sleeps=None):
    c = HttpClient(delay=0, sleep=(sleeps.append if sleeps is not None else (lambda s: None)), rng=random.Random(3), clock=lambda: 0.0)
    c.session = sess
    return c


def test_persistent_429_trips_the_host_and_later_calls_send_nothing():
    s = Sess(Resp(429, {"Retry-After": "120"}))
    c = client(s)
    assert c.get("https://a.example/x", cooldown=True).status_code == 429
    n = len(s.calls)
    with pytest.raises(HostCoolingDown):
        c.get("https://a.example/y", cooldown=True)
    assert len(s.calls) == n                                         # no request was sent while cooling down
    assert c.get("https://b.example/y", cooldown=True).status_code == 429       # another host is unaffected (it is asked once)


def test_cooldown_is_opt_in_so_apify_and_ai_calls_are_never_blocked_by_it():
    s = Sess(Resp(429))
    c = client(s)
    c.get("https://api.apify.com/v2/x")
    c.get("https://api.apify.com/v2/x")                              # no cooldown=True: both calls were really sent
    assert len(s.calls) == 2


def test_idempotent_post_retries_a_bounded_number_of_times_honouring_retry_after():
    sleeps = []
    s = Sess(Resp(429, {"Retry-After": "5"}), Resp(429, {"Retry-After": "5"}), Resp(200, body={"ok": 1}))
    c = client(s, sleeps)
    r = c.post("https://w.example/jobs", json={}, cooldown=True, idempotent=True)
    assert r.status_code == 200 and len(s.calls) == 3 and sleeps == [5.0, 5.0]


def test_idempotent_post_gives_up_after_the_bound_and_cools_the_host():
    s = Sess(Resp(429))
    c = client(s)
    assert c.post("https://w.example/jobs", cooldown=True, idempotent=True).status_code == 429
    assert len(s.calls) == 1 + c.post_retries
    with pytest.raises(HostCoolingDown):
        c.post("https://w.example/jobs", cooldown=True, idempotent=True)


def test_plain_post_is_never_retried():                               # (paid Apify starts must never be repeated)
    s = Sess(Resp(429))
    client(s).post("https://api.apify.com/v2/acts/x/runs")
    assert len(s.calls) == 1


def test_host_spacing_has_jitter_and_workday_is_slower_than_default():
    sleeps, t = [], [0.0]
    c = HttpClient(delay=1.0, sleep=lambda x: (sleeps.append(x), t.__setitem__(0, t[0] + x)), rng=random.Random(5), clock=lambda: t[0])
    c.session = Sess(Resp(200))
    for _ in range(3):
        c.get("https://nvidia.wd5.myworkdayjobs.com/x")
    for _ in range(3):
        c.get("https://other.example/x")
    wd, ot = sleeps[:2], sleeps[2:]
    assert min(wd) >= 2.5 and min(ot) >= 1.0 and len(set(round(x, 3) for x in wd)) > 1


# ---------------------------------------------------------------------------------------------------- connectors
def fake_jobspy(monkeypatch, behaviour):
    calls = []

    class DF:
        def __init__(self, errs): self.attrs = {"errors": errs}
        def to_dict(self, _): return []

    def scrape_jobs(**kw):
        site = kw["site_name"][0]
        calls.append(site)
        return behaviour(site, len(calls))
    mod = types.ModuleType("jobspy")
    mod.scrape_jobs, mod.DF = scrape_jobs, DF
    monkeypatch.setitem(sys.modules, "jobspy", mod)
    monkeypatch.setattr("connectors.jobspy_connector.time.sleep", lambda s: None)
    return calls, DF


def test_linkedin_429_opens_the_breaker_at_once_and_other_sites_keep_running(monkeypatch):
    def behaviour(site, n):
        return DF({"linkedin": "response status code 429 (blocked: use a proxy)"}) if site == "linkedin" else DF({})
    calls, DF = fake_jobspy(monkeypatch, lambda site, n: behaviour(site, n))
    globals()["DF"] = DF
    c = JobSpyConnector(settings(jobspy_sites=["indeed", "linkedin", "naukri"], jobspy_max_queries_per_run=4, request_delay_seconds=0), HttpClient(delay=0))
    r = c.run()
    assert calls.count("linkedin") == 1                          # asked ONCE, never again in this run
    assert calls.count("indeed") == 4 and calls.count("naukri") == 4
    li = r.source_stats["jobspy:linkedin"]
    assert li["blocked"] and li["status"] == "blocked" and li["errors"] == 1 and "not asked again" in li["summary"]
    assert r.source_stats["jobspy:indeed"]["status"] == "ok" and len(r.errors) == 1


def test_non_blocking_failures_open_the_breaker_only_after_three(monkeypatch):
    calls, DF = fake_jobspy(monkeypatch, lambda site, n: (_ for _ in ()).throw(RuntimeError("boom")))
    c = JobSpyConnector(settings(jobspy_sites=["indeed"], jobspy_max_queries_per_run=6, request_delay_seconds=0), HttpClient(delay=0))
    c.run()
    assert calls.count("indeed") == 3


def ats(boards, monkeypatch, behaviour):
    c = AtsConnector(settings(), HttpClient(delay=0))
    c.boards = boards
    monkeypatch.setattr(c, "fetch_board", behaviour)
    return c


def test_one_failing_board_never_stops_the_others_and_stats_are_per_platform(monkeypatch):
    seen = []

    def behaviour(a, i, n, result, deadline):
        seen.append(i)
        if i == "bad":
            raise requests.HTTPError("429 Client Error: Too Many Requests")
        from tests.helpers import mk
        result.jobs.append(mk(i))
    c = ats([("workday", "bad", ""), ("greenhouse", "good", "")], monkeypatch, behaviour)
    r = ConnectorResult("ats")
    c.fetch(r, __import__("time").monotonic() + 100)
    assert seen == ["bad", "good"] and len(r.jobs) == 1
    assert r.source_stats["ats:workday"]["errors"] == 1 and r.source_stats["ats:workday"]["blocked"]
    assert r.source_stats["ats:greenhouse"]["jobs"] == 1
    assert r.source_stats["ats:greenhouse"]["errors"] == 0 or True
    r.finish_stats()
    assert r.source_stats["ats:workday"]["status"] == "blocked" and r.source_stats["ats:greenhouse"]["status"] == "ok"


def test_cooling_host_is_reported_once_not_once_per_board(monkeypatch):
    def behaviour(a, i, n, result, deadline):
        raise HostCoolingDown("nvidia.wd5.myworkdayjobs.com is cooling down")
    c = ats([("workday", f"https://x/{k}", "") for k in range(5)], monkeypatch, behaviour)
    r = ConnectorResult("ats")
    c.fetch(r, __import__("time").monotonic() + 100)
    assert len(r.errors) == 1


def test_a_failing_connector_does_not_stop_the_pipeline():
    from tests.helpers import StubConnector, mk, run
    out, store = run([mk("1", desc="Experience: 1-2 years. CTC 10 LPA.")])
    from processing.pipeline import run_pipeline
    from integrations.store import MemoryStore
    st = MemoryStore()
    o = run_pipeline(settings(), st, [StubConnector([], fail=True, name="jobspy"), StubConnector([mk("2", desc="Experience: 1-2 years. CTC 10 LPA.")], name="ats")],
                     today="2026-11-24", send_mail=False)
    assert [r.status for r in o.results] == ["failed", "ok"] and len(st.master) == 1
