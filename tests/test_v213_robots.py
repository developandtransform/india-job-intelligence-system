"""v2.1.3: robots.txt failure handling per RFC 9309 s.2.3.1 (fail closed on unreachable). Every test asserts the exact recorded
HTTP request sequence. Mocked DNS/HTTP only: no real network."""
from __future__ import annotations

import pytest
import requests

from contacts.research import FAILED, ContactResearcher
from contacts.sources import PageFetcher
from tests.helpers import settings
from tests.test_v21_contacts import TEAM, FakeResp, info
from tests.test_v212_patch import Dns, SeqHttp, redirect

ROBOTS = "https://acme.com/robots.txt"
PAGE = "https://acme.com/team"


class Boom(SeqHttp):
    """robots.txt raises ``exc``; everything else behaves normally."""
    def __init__(self, exc, **kw):
        super().__init__(**kw)
        self.exc = exc

    def get(self, url, **kw):
        if url.endswith("/robots.txt") and "acme.com" in url:
            self.calls.append(url)
            raise self.exc
        return super().get(url, **kw)


def fetcher(http, dns=None):
    return PageFetcher(http, "ua", 5, 5, resolver=dns or Dns())


# ------------------------------------------------------------------ unavailable (4xx): allowed, except 401/403/429
@pytest.mark.parametrize("code", [404, 410, 400, 451])
def test_unavailable_4xx_means_no_restrictions_and_the_page_is_fetched_after_robots(code):
    http = SeqHttp({ROBOTS: FakeResp(code), PAGE: "<html>team</html>"})
    html, why = fetcher(http).get(PAGE)
    assert why == "" and "team" in html
    assert http.calls == [ROBOTS, PAGE]


@pytest.mark.parametrize("code", [401, 403, 429])
def test_401_403_429_stay_conservative_complete_disallow_page_never_requested(code):
    http = SeqHttp({ROBOTS: FakeResp(code), PAGE: "<html>team</html>"})
    html, why = fetcher(http).get(PAGE)
    assert html == "" and why == "disallowed by robots.txt"
    assert http.calls == [ROBOTS]


# ------------------------------------------------------------------ unreachable (5xx, errors): complete disallow
@pytest.mark.parametrize("code", [500, 502, 503, 504, 599])
def test_5xx_is_complete_disallow_page_never_requested(code):
    http = SeqHttp({ROBOTS: FakeResp(code), PAGE: "<html>team</html>", "https://acme.com/": "<html>home</html>"})
    f = fetcher(http)
    assert f.get(PAGE) == ("", "disallowed by robots.txt")
    assert http.calls == [ROBOTS]
    # the failure is remembered for the rest of the run: no second robots request, still no page request, any path on that host
    assert f.get("https://acme.com/") == ("", "disallowed by robots.txt")
    assert f.get("https://acme.com/careers") == ("", "disallowed by robots.txt")
    assert http.calls == [ROBOTS]


@pytest.mark.parametrize("exc", [requests.exceptions.ConnectTimeout("t"), requests.exceptions.ReadTimeout("t"), requests.exceptions.ConnectionError("refused"),
                                 requests.exceptions.SSLError("bad cert"), requests.exceptions.TooManyRedirects("loop"), OSError("network unreachable"),
                                 TimeoutError("timed out"), RuntimeError("anything else")])
def test_timeouts_connection_failures_and_any_error_are_complete_disallow(exc):
    http = Boom(exc, pages={PAGE: "<html>team</html>"})
    f = fetcher(http)
    assert f.get(PAGE) == ("", "disallowed by robots.txt")
    assert http.calls == [ROBOTS]
    assert f.get(PAGE) == ("", "disallowed by robots.txt") and http.calls == [ROBOTS]       # cached for the run


def test_dns_failure_means_nothing_is_requested_at_all():
    class NX(Dns):
        def __call__(self, host, port):
            self.asked.append(host)
            raise OSError("NXDOMAIN")
    http = SeqHttp({PAGE: "<html>team</html>"})
    html, why = fetcher(http, NX()).get(PAGE)
    assert html == "" and why.startswith("blocked") and "DNS" in why
    assert http.calls == []


def test_unexpected_statuses_without_usable_content_fail_closed():
    http = SeqHttp({ROBOTS: FakeResp(301, "", {}), PAGE: "<html>team</html>"})           # redirect without Location
    assert fetcher(http).get(PAGE) == ("", "disallowed by robots.txt") and http.calls == [ROBOTS]


# ------------------------------------------------------------------ one host's failure never affects another host, nor the next run
def test_failure_is_per_host_and_per_run():
    http = SeqHttp({ROBOTS: FakeResp(503), "https://other.com/p": "<html>ok</html>"})
    f = fetcher(http)
    assert f.get(PAGE)[1] == "disallowed by robots.txt"
    html, why = f.get("https://other.com/p")
    assert why == "" and "ok" in html
    assert http.calls == [ROBOTS, "https://other.com/robots.txt", "https://other.com/p"]
    http.pages[ROBOTS] = FakeResp(404)                                                    # site recovers; a NEW run (new fetcher) retries
    http.pages[PAGE] = "<html>team</html>"
    f2 = fetcher(http)
    assert f2.get(PAGE)[1] == "" and http.calls[-2:] == [ROBOTS, PAGE]


# ------------------------------------------------------------------ success
def test_successful_robots_is_parsed_and_enforced_exactly():
    robots = "User-agent: *\nDisallow: /private\nAllow: /team\n"
    http = SeqHttp({ROBOTS: robots, PAGE: "<html>team</html>", "https://acme.com/private/x": "<html>no</html>"})
    f = fetcher(http)
    assert f.get(PAGE)[1] == ""
    assert f.get("https://acme.com/private/x")[1] == "disallowed by robots.txt"
    assert http.calls == [ROBOTS, PAGE]                                                  # one robots request; the private page never requested


def test_robots_that_names_our_agent_is_obeyed_and_empty_2xx_allows_all():
    http = SeqHttp({ROBOTS: "User-agent: ua\nDisallow: /\n", PAGE: "x"})
    assert fetcher(http).get(PAGE)[1] == "disallowed by robots.txt" and http.calls == [ROBOTS]
    http2 = SeqHttp({ROBOTS: FakeResp(200, ""), PAGE: "<html>t</html>"})
    assert fetcher(http2).get(PAGE)[1] == "" and http2.calls == [ROBOTS, PAGE]


# ------------------------------------------------------------------ redirects / LinkedIn (the v2.1.2 behaviours keep failing closed)
def test_robots_redirect_cases_still_fail_closed_with_exact_sequences():
    for target in ("http://169.254.169.254/robots.txt", "https://www.linkedin.com/robots.txt", "https://lnkd.in/robots.txt", "https://other.example/robots.txt"):
        http = SeqHttp({ROBOTS: redirect(target), PAGE: "x"})
        assert fetcher(http).get(PAGE) == ("", "disallowed by robots.txt")
        assert http.calls == [ROBOTS], target
    loop = SeqHttp({ROBOTS: redirect(ROBOTS), PAGE: "x"})
    assert fetcher(loop).get(PAGE)[1] == "disallowed by robots.txt" and PAGE not in loop.calls


def test_robots_redirecting_to_a_5xx_on_the_same_host_fails_closed():
    http = SeqHttp({"http://acme.com/robots.txt": redirect("https://acme.com/robots.txt"), "https://acme.com/robots.txt": FakeResp(503), "http://acme.com/p": "x"})
    assert fetcher(http).get("http://acme.com/p")[1] == "disallowed by robots.txt"
    assert http.calls == ["http://acme.com/robots.txt", "https://acme.com/robots.txt"]


# ------------------------------------------------------------------ end to end through the researcher
@pytest.mark.parametrize("make", [lambda: SeqHttp({ROBOTS: FakeResp(500), "https://acme.com": "<a href='/team'>t</a>", PAGE: TEAM}),
                                  lambda: Boom(requests.exceptions.ConnectTimeout("t"), pages={"https://acme.com": "<a href='/team'>t</a>", PAGE: TEAM})])
def test_research_with_failed_robots_never_fetches_a_company_page_and_is_retried_not_completed(make):
    http = make()
    s = settings(contact_max_pages_per_company=6, contact_time_budget_seconds=1000, contact_max_companies_per_run=5, contact_search_enabled=False)
    state = {}
    r = ContactResearcher(s, PageFetcher(http, "ua", 5, 6, resolver=Dns()), None)
    contacts, status, detail = r.research_company(info(), "2026-11-24")
    assert contacts == [] and status == FAILED
    assert http.calls == [ROBOTS]                                                         # exactly one robots request, zero page requests
    res = r.run({info().company_id: info()}, state, {}, "2026-11-24")
    assert state[info().company_id]["Status"] == FAILED and "Next Refresh Due" not in state[info().company_id]
    assert all(c.endswith("/robots.txt") for c in http.calls)
