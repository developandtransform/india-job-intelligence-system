"""v2.1.2: LinkedIn is never requested (also via redirects) and a redirect destination's robots.txt is checked BEFORE its page is requested.
Every test asserts the exact HTTP REQUEST SEQUENCE recorded by a mocked client, not just the returned value. Mocked DNS/HTTP only."""
from __future__ import annotations

from urllib.parse import urlparse

import pytest

from contacts.sources import MAX_REDIRECTS, PageFetcher, is_blocked_domain
from tests.test_v21_contacts import FakeResp

PUBLIC = "93.184.216.34"


class SeqHttp:
    """Records every request in order. robots maps 'host' -> robots.txt text or FakeResp (default: 404)."""
    def __init__(self, pages=None, robots=None):
        self.pages, self.robots, self.calls, self.kwargs = pages or {}, robots or {}, [], []

    def get(self, url, **kw):
        self.calls.append(url)
        self.kwargs.append(kw)
        u = urlparse(url)
        if u.path == "/robots.txt" and not u.query:
            r = self.pages.get(url, self.robots.get(u.hostname))
            if r is None:
                return FakeResp(404)
            return r if isinstance(r, FakeResp) else FakeResp(200, r)
        r = self.pages.get(url)
        if r is None:
            return FakeResp(404)
        return r if isinstance(r, FakeResp) else FakeResp(200, r)


def redirect(to, code=302):
    return FakeResp(code, "", {"Location": to})


class Dns:
    def __init__(self, table=None):
        self.table, self.asked = table or {}, []

    def __call__(self, host, port):
        self.asked.append(host)
        return self.table.get(host, [PUBLIC])


def fetcher(http, dns=None):
    return PageFetcher(http, "ua", 5, 5, resolver=dns or Dns())


def only_linkedin(calls):
    return [c for c in calls if is_blocked_domain(urlparse(c).hostname or "")]


# ------------------------------------------------------------------------------------------------ LinkedIn
@pytest.mark.parametrize("target", [
    "https://www.linkedin.com/company/acme/", "https://linkedin.com/company/acme", "https://in.linkedin.com/in/x", "https://UK.LinkedIn.com/in/x",
    "https://WWW.LINKEDIN.COM./company/acme", "http://lnkd.in/abc", "https://deep.sub.linkedin.com/x", "//www.linkedin.com/company/acme/",
    "https://www.linkedin.com:443/company/acme/"])
def test_company_site_redirecting_to_linkedin_makes_zero_linkedin_requests(target):
    http = SeqHttp({"https://acme.com/": redirect(target)})
    dns = Dns()
    html, why = fetcher(http, dns).get("https://acme.com/")
    assert html == "" and why == "LinkedIn is never fetched directly"
    assert http.calls == ["https://acme.com/robots.txt", "https://acme.com/"]            # the redirect itself was the last request
    assert only_linkedin(http.calls) == []
    assert not any(is_blocked_domain(h) for h in dns.asked)                              # not even resolved


def test_direct_linkedin_url_makes_no_request_at_all():
    http = SeqHttp()
    dns = Dns()
    html, why = fetcher(http, dns).get("https://www.linkedin.com/company/acme/")
    assert why == "LinkedIn is never fetched directly" and http.calls == [] and dns.asked == []


def test_lookalike_domains_are_not_mistaken_for_linkedin():
    assert not is_blocked_domain("notlinkedin.com") and not is_blocked_domain("linkedin.com.evil.example") and not is_blocked_domain("acme.com")
    assert is_blocked_domain("linkedin.com") and is_blocked_domain("a.b.linkedin.com") and is_blocked_domain("lnkd.in")
    http = SeqHttp({"https://acme.com/": redirect("https://notlinkedin.com/p"), "https://notlinkedin.com/p": "<html>fine</html>"})
    assert "fine" in fetcher(http).get("https://acme.com/")[0]


def test_robots_txt_redirecting_to_linkedin_never_requests_linkedin_and_the_site_is_off_limits():
    http = SeqHttp({"https://acme.com/robots.txt": redirect("https://www.linkedin.com/robots.txt"), "https://acme.com/team": "<html>x</html>"})
    html, why = fetcher(http).get("https://acme.com/team")
    assert html == "" and why == "disallowed by robots.txt"
    assert http.calls == ["https://acme.com/robots.txt"]                                 # no LinkedIn request, and no page request


# ------------------------------------------------------------------------------------------------ robots before the destination page
def test_redirect_to_public_host_whose_robots_disallows_the_path_never_requests_the_destination_page():
    http = SeqHttp({"https://acme.com/": redirect("https://other.com/private/page"), "https://other.com/private/page": "<html>secret</html>"},
                   robots={"other.com": "User-agent: *\nDisallow: /private"})
    html, why = fetcher(http).get("https://acme.com/")
    assert html == "" and why == "disallowed by robots.txt"
    assert http.calls == ["https://acme.com/robots.txt", "https://acme.com/", "https://other.com/robots.txt"]
    assert "https://other.com/private/page" not in http.calls


def test_redirect_to_public_host_that_permits_the_path_is_fetched_after_its_robots_check():
    http = SeqHttp({"https://acme.com/": redirect("https://other.com/open/page"), "https://other.com/open/page": "<html>welcome</html>"},
                   robots={"other.com": "User-agent: *\nDisallow: /private"})
    html, why = fetcher(http).get("https://acme.com/")
    assert "welcome" in html and why == ""
    assert http.calls == ["https://acme.com/robots.txt", "https://acme.com/", "https://other.com/robots.txt", "https://other.com/open/page"]
    assert all(kw.get("allow_redirects") is False for kw in http.kwargs)


def test_destination_without_robots_txt_is_allowed_but_still_looked_up_first():
    http = SeqHttp({"https://acme.com/": redirect("https://other.com/p"), "https://other.com/p": "<html>ok</html>"})
    assert fetcher(http).get("https://acme.com/")[1] == ""
    assert http.calls.index("https://other.com/robots.txt") < http.calls.index("https://other.com/p")


def test_origin_robots_disallow_means_not_even_the_first_page_is_requested():
    http = SeqHttp({"https://acme.com/team": "<html>x</html>"}, robots={"acme.com": "User-agent: *\nDisallow: /team"})
    assert fetcher(http).get("https://acme.com/team")[1] == "disallowed by robots.txt"
    assert http.calls == ["https://acme.com/robots.txt"]


def test_every_hop_of_a_redirect_chain_has_its_robots_checked_before_its_page_request():
    http = SeqHttp({"https://a.com/": redirect("https://b.com/x"), "https://b.com/x": redirect("https://c.com/y"),
                    "https://c.com/y": redirect("https://d.com/z"), "https://d.com/z": "<html>end</html>"})
    html, why = fetcher(http).get("https://a.com/")
    assert "end" in html and why == ""
    assert http.calls == ["https://a.com/robots.txt", "https://a.com/", "https://b.com/robots.txt", "https://b.com/x",
                          "https://c.com/robots.txt", "https://c.com/y", "https://d.com/robots.txt", "https://d.com/z"]


def test_chain_stops_before_the_page_of_the_first_hop_whose_robots_disallows():
    http = SeqHttp({"https://a.com/": redirect("https://b.com/x"), "https://b.com/x": redirect("https://c.com/y"),
                    "https://c.com/y": redirect("https://d.com/z"), "https://d.com/z": "<html>end</html>"},
                   robots={"c.com": "User-agent: *\nDisallow: /"})
    html, why = fetcher(http).get("https://a.com/")
    assert html == "" and why == "disallowed by robots.txt"
    assert http.calls == ["https://a.com/robots.txt", "https://a.com/", "https://b.com/robots.txt", "https://b.com/x", "https://c.com/robots.txt"]


@pytest.mark.parametrize("bad, dns_table", [("http://169.254.169.254/latest/meta-data/", {}), ("http://127.0.0.1:80/", {}), ("https://int.example/p", {"int.example": ["10.0.0.9"]}),
                                          ("https://v6.example/p", {"v6.example": ["fd00::1"]}), ("https://www.linkedin.com/company/acme/", {})])
def test_chain_hop_to_unsafe_destination_is_never_requested_nor_its_robots(bad, dns_table):
    http = SeqHttp({"https://a.com/": redirect("https://b.com/x"), "https://b.com/x": redirect(bad)})
    html, why = fetcher(http, Dns(dns_table)).get("https://a.com/")
    assert html == ""
    host = urlparse(bad).hostname
    assert http.calls == ["https://a.com/robots.txt", "https://a.com/", "https://b.com/robots.txt", "https://b.com/x"]
    assert not any(host in c for c in http.calls)


def test_redirect_loop_still_limited_and_each_hop_looked_up_once():
    pages = {f"https://acme.com/r{i}": redirect(f"https://acme.com/r{i + 1}") for i in range(20)}
    http = SeqHttp(pages)
    html, why = fetcher(http).get("https://acme.com/r0")
    assert html == "" and "redirect" in why
    assert http.calls.count("https://acme.com/robots.txt") == 1                           # cached per host
    assert len([c for c in http.calls if c.rsplit("/", 1)[-1].startswith("r") and c.rsplit("/", 1)[-1][1:].isdigit()]) == MAX_REDIRECTS + 1


# ------------------------------------------------------------------------------------------------ robots.txt redirect policy
def test_robots_redirecting_to_a_private_ip_never_requests_the_destination():
    http = SeqHttp({"https://acme.com/robots.txt": redirect("http://169.254.169.254/robots.txt"), "https://acme.com/team": "<html>x</html>"})
    html, why = fetcher(http).get("https://acme.com/team")
    assert html == "" and why == "disallowed by robots.txt"
    assert http.calls == ["https://acme.com/robots.txt"]


def test_robots_redirecting_to_another_public_host_is_refused_without_a_recursive_robots_lookup():
    http = SeqHttp({"https://acme.com/robots.txt": redirect("https://cdn.example.net/acme-robots.txt"), "https://acme.com/team": "<html>x</html>"})
    html, why = fetcher(http).get("https://acme.com/team")
    assert html == "" and why == "disallowed by robots.txt"
    assert http.calls == ["https://acme.com/robots.txt"]                                  # destination and ITS robots.txt: never requested


def test_robots_redirect_within_the_same_host_is_followed_and_honoured():
    http = SeqHttp({"http://acme.com/robots.txt": redirect("https://acme.com/robots.txt"), "http://acme.com/open": "<html>fine</html>"},
                   robots={"acme.com": "User-agent: *\nDisallow: /closed"})
    html, why = fetcher(http).get("http://acme.com/open")
    assert why == "" and "fine" in html
    assert http.calls == ["http://acme.com/robots.txt", "https://acme.com/robots.txt", "http://acme.com/open"]
    http2 = SeqHttp({"http://acme.com/robots.txt": redirect("https://acme.com/robots.txt"), "http://acme.com/closed": "<html>no</html>"},
                    robots={"acme.com": "User-agent: *\nDisallow: /closed"})
    assert fetcher(http2).get("http://acme.com/closed")[1] == "disallowed by robots.txt"
    assert "http://acme.com/closed" not in http2.calls


def test_robots_redirect_loop_is_bounded():
    http = SeqHttp({"https://acme.com/robots.txt": redirect("https://acme.com/robots.txt")})
    html, why = fetcher(http).get("https://acme.com/team")
    assert why == "disallowed by robots.txt" and len(http.calls) == MAX_REDIRECTS + 1
