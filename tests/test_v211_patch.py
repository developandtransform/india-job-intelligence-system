"""v2.1.1 patch tests: filter-view columns on upgraded workbooks, time-budget recovery, SSRF protection, request-attempt limit.
Mocked DNS / HTTP / Sheets only - nothing live is contacted."""
from __future__ import annotations

import re

import pytest
from gspread.utils import rowcol_to_a1

from contacts.models import company_id
from contacts.research import COMPLETE, PARTIAL, ContactResearcher, build_queue
from contacts.sources import MAX_REDIRECTS, PageFetcher, UnsafeURL, ip_is_public
from integrations import dashboard as D
from integrations import filter_views as FV
from integrations import sheet_schema as S
from tests.fake_gspread import FakeSpreadsheet
from tests.helpers import settings
from tests.test_v21_contacts import TEAM, TODAY, FakeHttp, FakeResp, info, public_dns
from tests.test_v21_sheets_upgrade import store_for, v20_workbook

# ====================================================================================================== 1. filter views
EXPECTED = {   # view -> the Jobs columns its formula must reference
    "Strong Matches": {"Eligibility Category", "Job Status", "Application Status"},
    "Possible Matches": {"Eligibility Category", "Job Status", "Application Status"},
    "Paid Internships": {"Eligibility Category", "Job Status", "Application Status"},
    "Needs Verification": {"Eligibility Category", "Job Status", "Application Status"},
    "Rejected": {"Eligibility Category", "Application Status"},
    "Closed": {"Job Status", "Application Status"},
    "New Today": {"First Seen", "Eligibility Category"},
    "Discovered Today (Run Date)": {"Run Date"},
    "Last 7 Days (Run Date)": {"Run Date"},
    "Has Decision Maker Email": {"Decision Maker Email"},
    "Has Decision Maker Phone": {"Decision Maker Phone"},
    "Verified Contact": {"Contact Verification"},
}


def letter_to_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def referenced(formula: str, header: list[str]) -> set[str]:
    return {header[letter_to_index(m) - 1] for m in re.findall(r"\$([A-Z]{1,3})2", formula)}


def installed_views(sheet) -> dict[str, str]:
    out = {}
    for f in sheet.filter_views[sheet.by_title("Jobs").id]:
        out[f["title"]] = f["filterSpecs"][0]["filterCriteria"]["condition"]["values"][0]["userEnteredValue"]
    return out


def check_workbook_views(sheet):
    header = [str(h) for h in sheet.by_title("Jobs").row_values(1)]
    views = installed_views(sheet)
    for title, cols in EXPECTED.items():
        assert title in views, title
        assert referenced(views[title], header) == cols, (title, referenced(views[title], header))
    return header, views


def test_upgraded_v20_workbook_filter_formulas_point_at_the_real_columns():
    sheet = v20_workbook(rows=2)
    store_for(sheet).prepare()
    header, views = check_workbook_views(sheet)
    # the original v2.0 order is kept, so these are NOT the static v2.1 positions
    assert header[: len(S.JOBS_HEADERS_V20)] == S.JOBS_HEADERS_V20
    job_status = rowcol_to_a1(1, S.JOBS_HEADERS_V20.index("Job Status") + 1).rstrip("1")
    assert job_status == "X" and f"${job_status}2" in views["Strong Matches"]
    static = rowcol_to_a1(1, S.JOBS_HEADERS.index("Job Status") + 1).rstrip("1")
    assert static != job_status and f"${static}2" not in views["Strong Matches"]
    for col in ("Run Date", "Decision Maker Email", "Contact Verification"):
        want = rowcol_to_a1(1, header.index(col) + 1).rstrip("1")
        assert header.index(col) >= len(S.JOBS_HEADERS_V20)                 # appended at the end
        assert want != rowcol_to_a1(1, S.JOBS_HEADERS.index(col) + 1).rstrip("1")


def test_fresh_v21_workbook_filter_formulas_are_correct():
    sheet = FakeSpreadsheet({"Sheet1": []})
    store_for(sheet).prepare()
    header, views = check_workbook_views(sheet)
    assert header == S.JOBS_HEADERS
    assert views == FV.view_formulas(None)


def test_prepare_twice_keeps_views_correct_and_unduplicated():
    sheet = v20_workbook()
    store_for(sheet).prepare()
    store_for(sheet).prepare()
    store_for(sheet).apply_layout()
    check_workbook_views(sheet)
    titles = [f["title"] for f in sheet.filter_views[sheet.by_title("Jobs").id]]
    assert len(titles) == len(set(titles)) == len(FV.ALL_VIEW_TITLES)


def test_setup_sheet_repairs_views_that_v2_1_0_built_with_the_wrong_columns():
    sheet = v20_workbook()
    store_for(sheet).prepare()
    wrong = FV.view_formulas(None)                                  # what v2.1.0 produced on an upgraded workbook (static positions)
    for f in sheet.filter_views[sheet.by_title("Jobs").id]:
        f["filterSpecs"][0]["filterCriteria"]["condition"]["values"][0]["userEnteredValue"] = wrong[f["title"]]
    with pytest.raises(AssertionError):
        check_workbook_views(sheet)
    st = store_for(sheet)
    st.prepare()
    st.apply_layout()                                               # == `python main.py setup-sheet`
    check_workbook_views(sheet)
    titles = [f["title"] for f in sheet.filter_views[sheet.by_title("Jobs").id]]
    assert len(titles) == len(set(titles))


def test_views_needing_missing_columns_are_omitted_not_misdirected():
    v20 = FV.view_formulas(S.JOBS_HEADERS_V20)                   # a workbook that has not been upgraded
    assert "Strong Matches" in v20 and "Closed" in v20 and "Rejected" in v20
    assert not {"Discovered Today (Run Date)", "Last 7 Days (Run Date)", "Has Decision Maker Email", "Verified Contact"} & set(v20)
    for t, f in v20.items():
        assert referenced(f, S.JOBS_HEADERS_V20) <= set(S.JOBS_HEADERS_V20)


def test_dashboard_formulas_also_use_the_real_job_status_column_on_an_upgraded_workbook():
    sheet = v20_workbook()
    store_for(sheet).prepare()
    store_for(sheet).apply_layout()
    header = [str(h) for h in sheet.by_title("Jobs").row_values(1)]
    want = rowcol_to_a1(1, header.index("Job Status") + 1).rstrip("1")
    text = repr(sheet.by_title("Dashboard").values)
    assert f"Jobs!${want}$2:${want}$" in text
    static = rowcol_to_a1(1, S.JOBS_HEADERS.index("Job Status") + 1).rstrip("1")
    assert f"Jobs!${static}$2:" not in text
    assert D.build_grid(None)[0] is not None


# ====================================================================================================== 2. time budget
class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class TickHttp(FakeHttp):
    """Advances the fake clock past the deadline when a given URL is requested."""
    def __init__(self, clock, jump_on, **kw):
        super().__init__(**kw)
        self.clock, self.jump_on = clock, jump_on

    def get(self, url, **kw):
        r = super().get(url, **kw)
        if url.rstrip("/") == self.jump_on:
            self.clock.t += 10_000
        return r


def mk_researcher(http, clock, **kw):
    s = settings(contact_max_pages_per_company=6, contact_time_budget_seconds=100, contact_max_companies_per_run=10, contact_search_enabled=False, **kw)
    return ContactResearcher(s, PageFetcher(http, "ua", 5, 6, resolver=public_dns), None, clock=clock)


def test_deadline_in_the_middle_of_a_company_gives_partial_not_complete_and_the_next_run_resumes_it():
    clock = Clock()
    pages = {"https://acme.com": '<a href="/team">Team</a>', "https://acme.com/team": TEAM}
    http = TickHttp(clock, "https://acme.com", pages=pages)               # budget expires right after the home page
    r = mk_researcher(http, clock)
    cos, state, contacts = {info().company_id: info()}, {}, {}
    res = r.run(cos, state, contacts, TODAY)
    st = state[info().company_id]
    assert st["Status"] == PARTIAL and res.time_up
    assert "Next Refresh Due" not in st and "Last Researched" not in st       # never treated as done
    assert st["Attempts"] == "0"                                              # a time-out is not a failure
    assert [w for _, w in build_queue(cos, state, "2026-11-25", r.s)] == ["resume"]   # not scheduled for 90 days
    assert [w for _, w in build_queue(cos, state, "2027-12-31", r.s)] == ["resume"]
    # next run: fresh budget (clock moves on, no more jumps) -> it is resumed first and completed
    clock.t += 50_000
    http2 = FakeHttp(pages=pages)
    res2 = mk_researcher(http2, clock).run(cos, state, contacts, "2026-11-25")
    st = state[info().company_id]
    assert res2.researched == 1 and st["Status"] == COMPLETE
    assert st["Next Refresh Due"] == "2027-02-23" and any(c.person_name == "Asha Rao" for c in contacts.values())


def test_deadline_before_the_search_step_is_partial():
    clock = Clock()
    pages = {"https://acme.com": "<html></html>"}
    http = TickHttp(clock, "https://acme.com/team", pages=pages)
    s = settings(contact_max_pages_per_company=12, contact_time_budget_seconds=100, contact_max_companies_per_run=10, contact_search_enabled=True)
    from contacts.sources import GoogleSearch
    search = GoogleSearch(http, "k", "cx", 10)
    r = ContactResearcher(s, PageFetcher(http, "ua", 5, 12, resolver=public_dns), search, clock=clock)
    found, status, detail = r.research_company(info(), TODAY) if False else (None, None, None)
    r._deadline = clock() + 100
    http.jump_on = "https://acme.com/careers"                                  # budget expires after the 2nd page request
    found, status, detail = r.research_company(info(), TODAY)
    assert status == PARTIAL and detail["searches"] == 0


def test_a_normal_completion_still_completes():
    clock = Clock()
    http = FakeHttp(pages={"https://acme.com": '<a href="/team">t</a>', "https://acme.com/team": TEAM})
    cos, state = {info().company_id: info()}, {}
    mk_researcher(http, clock).run(cos, state, {}, TODAY)
    assert state[info().company_id]["Status"] == COMPLETE and state[info().company_id]["Next Refresh Due"]


# ====================================================================================================== 3. request-attempt limit
def test_max_pages_is_a_hard_limit_on_request_attempts_even_when_every_page_fails():
    http = FakeHttp()                                                       # everything 404s
    s = settings(contact_max_pages_per_company=3, contact_time_budget_seconds=100, contact_max_companies_per_run=5, contact_search_enabled=False)
    r = ContactResearcher(s, PageFetcher(http, "ua", 5, 3, resolver=public_dns), None, clock=Clock())
    r.run({info().company_id: info()}, {}, {}, TODAY)
    page_requests = [c for c in http.calls if not c.endswith("/robots.txt")]
    assert len(page_requests) == 3                                         # home + 2 candidates, not up to 2x
    http2 = FakeHttp()
    s2 = settings(contact_max_pages_per_company=1, contact_time_budget_seconds=100, contact_max_companies_per_run=5, contact_search_enabled=False)
    ContactResearcher(s2, PageFetcher(http2, "ua", 5, 1, resolver=public_dns), None, clock=Clock()).run({info().company_id: info()}, {}, {}, TODAY)
    assert len([c for c in http2.calls if not c.endswith("/robots.txt")]) == 1


# ====================================================================================================== 4. SSRF
@pytest.mark.parametrize("addr", ["127.0.0.1", "127.1.2.3", "10.0.0.5", "172.16.9.9", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0",
                                  "224.0.0.1", "240.0.0.1", "255.255.255.255", "192.0.2.1", "198.18.0.1", "::1", "::", "fe80::1", "fc00::1",
                                  "fd12:3456::1", "ff02::1", "::ffff:127.0.0.1", "::ffff:10.0.0.1", "::ffff:169.254.169.254", "2002:7f00:1::",
                                  "64:ff9b::7f00:1", "not-an-ip"])
def test_non_public_addresses_are_refused(addr):
    assert ip_is_public(addr) is False


@pytest.mark.parametrize("addr", ["93.184.216.34", "8.8.8.8", "2606:2800:220:1:248:1893:25c8:1946", "::ffff:8.8.8.8"])
def test_public_addresses_are_allowed(addr):
    assert ip_is_public(addr) is True


def dns(mapping):
    def r(host, port):
        if host not in mapping:
            raise OSError("NXDOMAIN")
        return mapping[host]
    return r


def pf(http, mapping=None):
    return PageFetcher(http, "ua", 5, 5, resolver=dns(mapping) if mapping is not None else public_dns)


@pytest.mark.parametrize("url", [
    "http://localhost/", "https://LOCALHOST:443/x", "http://foo.localhost/", "http://127.0.0.1/", "http://127.0.0.1:8080/", "http://[::1]/",
    "http://10.1.2.3/", "http://192.168.0.10/admin", "http://172.20.0.1/", "http://169.254.169.254/latest/meta-data/",
    "http://[fe80::1]/", "http://[fd00::1]/", "http://[::ffff:127.0.0.1]/", "http://0.0.0.0/", "http://metadata.google.internal/",
    "http://printer.local/", "http://db.internal/", "ftp://example.com/", "file:///etc/passwd", "gopher://example.com/", "http://",
    "http://user:pass@example.com/", "http://example.com:22/", "http://example.com:6379/", "http://2130706433/",
])
def test_unsafe_urls_never_reach_the_network(url):
    http = FakeHttp()
    f = pf(http, {"example.com": ["93.184.216.34"], "2130706433": ["127.0.0.1"]})
    html, why = f.get(url)
    assert html == "" and why.startswith("blocked")
    assert http.calls == [] and url in f.blocked


def test_hostname_resolving_to_a_private_address_is_refused_before_any_request():
    http = FakeHttp({"https://evil.example/": "secret"})
    f = pf(http, {"evil.example": ["10.0.0.7"]})
    html, why = f.get("https://evil.example/")
    assert html == "" and "non-public" in why and http.calls == []          # not even robots.txt was requested


def test_one_private_answer_among_public_ones_rejects_the_host_and_ipv6_is_checked():
    http = FakeHttp()
    assert pf(http, {"mixed.example": ["93.184.216.34", "192.168.1.5"]}).get("https://mixed.example/")[1].startswith("blocked")
    assert pf(http, {"v6.example": ["93.184.216.34", "fd00::5"]}).get("https://v6.example/")[1].startswith("blocked")
    assert pf(http, {"v6b.example": ["::ffff:169.254.169.254"]}).get("https://v6b.example/")[1].startswith("blocked")
    assert http.calls == []


def test_dns_failure_is_refused_not_retried_blindly():
    http = FakeHttp()
    html, why = pf(http, {}).get("https://nx.example/")
    assert html == "" and "DNS" in why and http.calls == []


def test_redirect_from_public_host_to_private_ip_is_blocked_and_never_requested():
    http = FakeHttp({"https://acme.com/": FakeResp(302, "", {"Location": "http://169.254.169.254/latest/meta-data/"})})
    f = pf(http)
    html, why = f.get("https://acme.com/")
    assert html == "" and why.startswith("blocked")
    assert not any("169.254" in c for c in http.calls)


@pytest.mark.parametrize("loc", ["http://127.0.0.1:8000/admin", "http://localhost/", "//10.0.0.1/x", "http://[::1]/", "http://intranet.corp/x",
                                 "file:///etc/passwd", "http://internal.example/x"])
def test_redirects_to_unsafe_destinations_are_blocked(loc):
    http = FakeHttp({"https://acme.com/": FakeResp(301, "", {"Location": loc})})
    f = pf(http, {"acme.com": ["93.184.216.34"], "internal.example": ["10.9.9.9"]})
    html, why = f.get("https://acme.com/")
    assert html == "" and why.startswith("blocked")
    assert http.calls == ["https://acme.com/robots.txt", "https://acme.com/"]


def test_redirect_to_a_host_that_resolves_internally_is_blocked():
    http = FakeHttp({"https://acme.com/": FakeResp(302, "", {"Location": "https://sneaky.example/"})})
    f = pf(http, {"acme.com": ["93.184.216.34"], "sneaky.example": ["192.168.0.9"]})
    assert f.get("https://acme.com/")[1].startswith("blocked")
    assert not any("sneaky" in c for c in http.calls)


def test_public_to_public_redirect_is_followed_after_validation_and_redirects_are_not_automatic():
    seen = []

    class H(FakeHttp):
        def get(self, url, **kw):
            seen.append(kw.get("allow_redirects"))
            return super().get(url, **kw)
    http = H({"http://acme.com/": FakeResp(301, "", {"Location": "https://www.acme.com/home"}), "https://www.acme.com/home": "<html>ok</html>"})
    html, why = pf(http).get("http://acme.com/")
    assert "ok" in html and why == ""
    assert seen and all(v is False for v in seen)                             # requests never follows redirects on its own


def test_redirect_loops_are_limited():
    pages = {f"https://acme.com/r{i}": FakeResp(302, "", {"Location": f"https://acme.com/r{i + 1}"}) for i in range(20)}
    http = FakeHttp(pages)
    html, why = pf(http).get("https://acme.com/r0")
    assert html == "" and "redirect" in why
    assert len([c for c in http.calls if "/r" in c and "robots" not in c]) == MAX_REDIRECTS + 1


def test_robots_txt_request_is_protected_too():
    # (a) robots.txt itself redirects to a private address: never requested, site is treated as off-limits
    class Redir(FakeHttp):
        def get(self, url, **kw):
            if url == "https://acme.com/robots.txt":
                self.calls.append(url)
                return FakeResp(302, "", {"Location": "http://169.254.169.254/robots.txt"})
            return super().get(url, **kw)
    http = Redir({"https://acme.com/team": TEAM})
    f = pf(http)
    html, why = f.get("https://acme.com/team")
    assert html == "" and "robots" in why
    assert not any("169.254" in c for c in http.calls) and "https://acme.com/team" not in http.calls
    # (b) the redirect target host has its own robots.txt that must be honoured (and is itself validated)
    class R(FakeHttp):
        def get(self, url, **kw):
            if url == "https://other.com/robots.txt":
                self.calls.append(url)
                return FakeResp(200, "User-agent: *\nDisallow: /p")
            return super().get(url, **kw)
    h3 = R({"https://acme.com/": FakeResp(301, "", {"Location": "https://other.com/p"}), "https://other.com/p": "<html>x</html>"})
    html, why = pf(h3).get("https://acme.com/")
    assert html == "" and "robots" in why


def test_check_url_raises_unsafeurl_for_direct_callers():
    f = pf(FakeHttp())
    with pytest.raises(UnsafeURL):
        f.check_url("http://127.0.0.1/")
    f.check_url("https://acme.com/")


def test_hostile_company_website_from_job_data_cannot_reach_internal_hosts_through_the_researcher():
    http = FakeHttp()
    s = settings(contact_max_pages_per_company=4, contact_time_budget_seconds=100, contact_max_companies_per_run=5, contact_search_enabled=False)
    bad = info("Evil Corp", "http://169.254.169.254/latest/meta-data/")
    local = info("Local Corp", "http://localhost:8080", jobs=("J2",))
    r = ContactResearcher(s, PageFetcher(http, "ua", 5, 4, resolver=public_dns), None, clock=Clock())
    state = {}
    r.run({bad.company_id: bad, local.company_id: local}, state, {}, TODAY)
    assert http.calls == []
    assert state[bad.company_id]["Status"] in ("Failed", "No Website")
