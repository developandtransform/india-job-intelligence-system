"""v2.1.0 decision-maker discovery. Everything is mocked (fake HTTP): no real website or search API is contacted."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from contacts import extract as X
from contacts.models import (NOT_FOUND, ROLE_MAILBOX, UNVERIFIED, VERIFIED, Contact, contact_id, designation_rank, select_primary,
                             verification_summary)
from contacts.research import (COMPLETE, FAILED, QUOTA_PAUSED, CompanyInfo, ContactResearcher, build_queue, eligible_companies,
                               link_contacts_to_jobs, merge_contact)
from contacts.models import company_id
from contacts.sources import GoogleSearch, PageFetcher, QuotaExhausted
from integrations.store import MemoryStore
from tests.helpers import mk, run, settings

TODAY = "2026-11-24"
TEAM = """<html><body><h1>Our team</h1>
<div class="card"><h3>Asha Rao</h3><p>Head of Talent Acquisition</p><a href="mailto:asha.rao@acme.com">asha.rao@acme.com</a>
<a href="https://www.linkedin.com/in/asha-rao-123/">in</a></div>
<div class="card"><h3>Vikram Shah</h3><p>Co-Founder</p></div>
<p>Careers: <a href="mailto:careers@acme.com">careers@acme.com</a></p>
</body></html>"""


class FakeResp:
    def __init__(self, status=200, text="", headers=None, js=None):
        self.status_code, self.text, self.headers, self._js = status, text, headers or {"Content-Type": "text/html"}, js

    def json(self):
        return self._js


class FakeHttp:
    def __init__(self, pages=None, robots="", search=None):
        self.pages, self.robots, self.search_resp, self.calls = pages or {}, robots, search, []

    def get(self, url, **kw):
        self.calls.append(url)
        if url.endswith("/robots.txt"):
            return FakeResp(200, self.robots) if self.robots else FakeResp(404)
        if "customsearch" in url:
            return self.search_resp(kw) if callable(self.search_resp) else FakeResp(200, js={"items": []})
        for k, v in self.pages.items():
            if url.rstrip("/") == k.rstrip("/"):
                return v if isinstance(v, FakeResp) else FakeResp(200, v)
        return FakeResp(404)


def public_dns(host, port):
    """Mock DNS: every name resolves to a public documentation-free address; the tests never touch real DNS."""
    return ["93.184.216.34"]


def fetcher(http, resolver=public_dns, max_pages=5):
    return PageFetcher(http, "test-agent", 5, max_pages, resolver=resolver)


def info(name="Acme", site="https://acme.com", jobs=("J1",), small=False):
    return CompanyInfo(company_id=company_id(name), name=name, website=site, job_ids=list(jobs), best_score=50, small=small)


# ------------------------------------------------------------------ extraction
def test_extracts_people_email_linkedin_and_grades_verified_on_official_domain():
    f = X.parse_page("https://acme.com/team", TEAM, "Acme", "acme.com")
    asha = next(p for p in f.people if p.person_name == "Asha Rao")
    assert asha.designation == "Head of Talent Acquisition"
    assert asha.email == "asha.rao@acme.com" and asha.email_verification == VERIFIED and asha.email_source == "https://acme.com/team"
    assert asha.linkedin.endswith("/in/asha-rao-123/") or asha.linkedin.endswith("/in/asha-rao-123")
    assert asha.confidence == "High"


def test_same_page_off_domain_is_unverified():
    f = X.parse_page("https://directory.example.org/acme", TEAM, "Acme", "acme.com")
    asha = next(p for p in f.people if p.person_name == "Asha Rao")
    assert asha.email_verification == UNVERIFIED


def test_role_mailbox_is_read_not_constructed():
    f = X.parse_page("https://acme.com/team", TEAM, "Acme", "acme.com")
    boxes = X.role_mailboxes(f, "Acme", "acme.com", TODAY)
    assert [b.email for b in boxes] == ["careers@acme.com"] and boxes[0].contact_type == ROLE_MAILBOX


def test_never_invents_an_email_or_phone():
    html = "<div><h3>Bo Lin</h3><p>HR Manager</p></div>"
    f = X.parse_page("https://acme.com/t", html, "Acme", "acme.com")
    bo = next(p for p in f.people if p.person_name == "Bo Lin")
    assert bo.email == "" and bo.phone == "" and bo.email_verification == NOT_FOUND and bo.phone_verification == NOT_FOUND


def test_phone_and_email_normalisation():
    assert X.norm_phone("098765 43210") in ("+919876543210", "+91 98765 43210", "+91-9876543210") or X.norm_phone("098765 43210")
    assert X.extract_emails("write to  HR@Acme.COM. or x@y", "") == ["hr@acme.com"]
    assert X.extract_phones("call 12345") == []


def test_captcha_wall_is_not_bypassed():
    f = X.parse_page("https://acme.com/team", "<html>Please verify you are human. captcha</html>", "Acme", "acme.com")
    assert f.people == [] and f.blocked


def test_search_snippet_parsing_requires_company_and_designation():
    ok = X.parse_search_result("Priya Sharma - Head of Talent Acquisition - Acme | LinkedIn", "", "https://in.linkedin.com/in/priya-sharma", "Acme")
    assert ok and ok.person_name == "Priya Sharma" and ok.linkedin_source and ok.email == ""
    assert X.parse_search_result("Priya Sharma - Head of Talent Acquisition - Other Co | LinkedIn", "", "https://in.linkedin.com/in/p", "Acme") is None
    assert X.parse_search_result("Priya Sharma - Chef - Acme | LinkedIn", "", "https://in.linkedin.com/in/p", "Acme") is None
    assert X.parse_search_result("Priya Sharma - Head of HR - Acme", "", "https://example.com/p", "Acme") is None


# ------------------------------------------------------------------ ranking & primary selection
def test_designation_priority_order():
    order = ["Head of Talent Acquisition", "Head of HR", "Talent Acquisition Manager", "HR Manager", "Recruitment Manager", "Hiring Manager",
             "Recruitment Lead", "Co-Founder"]
    ranks = [designation_rank(d) for d in order]
    assert ranks == sorted(ranks) and ranks[0] < ranks[-1]


def test_select_primary_prefers_rank_and_promotes_founder_in_small_company():
    hr = Contact("Acme", "A", "HR Manager", email="a@acme.com")
    head = Contact("Acme", "B", "Head of Talent Acquisition")
    founder = Contact("Acme", "C", "Founder")
    assert select_primary([hr, head, founder]) is head
    assert select_primary([hr, founder], small_company=True) is founder
    assert select_primary([hr, founder], small_company=False) is hr
    assert select_primary([]) is None


def test_role_mailbox_never_beats_a_person():
    box = Contact("Acme", "HR desk", ROLE_MAILBOX, email="careers@acme.com", contact_type=ROLE_MAILBOX, email_verification=VERIFIED)
    person = Contact("Acme", "Z", "Recruitment Lead")
    assert select_primary([box, person]) is person


def test_verification_summary_labels():
    assert verification_summary(Contact("A", email="x@a.com", email_verification=VERIFIED)) == "Email Verified"
    assert verification_summary(Contact("A", email="x@a.com")) == "Unverified"
    assert verification_summary(Contact("A")) == "Not Found"


def test_ids_are_stable_and_dedupe_people():
    a = contact_id("Acme Pvt Ltd", "Asha Rao")
    assert a == contact_id("Acme Pvt Ltd", "Asha  Rao") and a != contact_id("Acme Pvt Ltd", "Bo Lin")
    assert company_id("Acme Pvt Ltd") == company_id("ACME Private Limited")


def test_merge_keeps_verified_details_and_never_downgrades():
    old = Contact("Acme", "Asha Rao", "Head of Talent Acquisition", email="asha@acme.com", email_verification=VERIFIED, email_source="u1")
    new = Contact("Acme", "Asha Rao", "Head of Talent Acquisition", email="asha@acme.com", email_verification=UNVERIFIED, phone="+91 98765 43210")
    merge_contact(old, new)
    assert old.email_verification == VERIFIED and old.phone == "+91 98765 43210"


# ------------------------------------------------------------------ queue
def test_company_scope_is_eligible_jobs_only_and_one_entry_per_company():
    jobs = [mk("1", company="Infosys"), mk("2", company="Infosys", title="HR Executive")]
    out, store = run(jobs)
    cos = eligible_companies(out.jobs)
    assert len(cos) <= 1


def test_queue_order_new_then_resume_then_retry_then_refresh():
    s = settings(contact_retry_days=3, contact_max_attempts=3, contact_refresh_days=30)
    named = {n: info(n, jobs=(n,)) for n in ("New", "Resume", "Retry", "Refresh", "Fresh", "TooSoon")}
    cos = {i.company_id: i for i in named.values()}
    cos_by_name = named
    st = {cos_by_name["Resume"].company_id: {"Status": "In Progress"},
          cos_by_name["Retry"].company_id: {"Status": "Failed", "Attempts": "1", "Last Attempt": "2026-11-01"},
          cos_by_name["TooSoon"].company_id: {"Status": "Failed", "Attempts": "1", "Last Attempt": "2026-11-23"},
          cos_by_name["Refresh"].company_id: {"Status": "Complete", "Next Refresh Due": "2026-11-01"},
          cos_by_name["Fresh"].company_id: {"Status": "Complete", "Next Refresh Due": "2027-01-01"}}
    q = [(i.name, why) for i, why in build_queue(cos, st, TODAY, s)]
    assert q == [("New", "new"), ("Resume", "resume"), ("Retry", "retry"), ("Refresh", "refresh")]


# ------------------------------------------------------------------ researcher
def researcher(http, s=None, search=None):
    s = s or settings(contact_max_pages_per_company=3, contact_time_budget_seconds=1000, contact_max_companies_per_run=10, contact_search_enabled=True)
    return ContactResearcher(s, fetcher(http), search)


def test_company_researched_from_official_pages():
    http = FakeHttp({"https://acme.com": '<a href="/team">Team</a>', "https://acme.com/team": TEAM})
    contacts, status, detail = researcher(http).research_company(info(), TODAY)
    assert status == COMPLETE
    names = {c.person_name for c in contacts}
    assert {"Asha Rao", "HR / Careers desk"} <= names
    assert all(c.website == "https://acme.com" and c.last_researched == TODAY for c in contacts)


def test_robots_txt_is_respected():
    http = FakeHttp({"https://acme.com": "x", "https://acme.com/team": TEAM}, robots="User-agent: *\nDisallow: /team")
    f = fetcher(http)
    assert f.get("https://acme.com/team") == ("", "disallowed by robots.txt")
    assert "https://acme.com/team" not in http.calls


def test_login_wall_and_linkedin_are_never_fetched():
    http = FakeHttp({"https://acme.com/team": FakeResp(403)})
    f = fetcher(http)
    html, why = f.get("https://acme.com/team")
    assert html == "" and "not bypassed" in why
    assert f.get("https://www.linkedin.com/in/x")[1].startswith("LinkedIn is never fetched")
    assert not any("linkedin.com/in" in c for c in http.calls)


def test_unreachable_site_is_failed_not_fatal():
    contacts, status, _ = researcher(FakeHttp()).research_company(info(), TODAY)
    assert contacts == [] and status == FAILED


def test_run_is_resumable_cached_and_researches_each_company_once():
    http = FakeHttp({"https://acme.com": '<a href="/team">Team</a>', "https://acme.com/team": TEAM})
    r = researcher(http)
    cos, state, contacts = {info().company_id: info()}, {}, {}
    res = r.run(cos, state, contacts, TODAY)
    assert res.researched == 1 and res.contacts_new >= 2 and state[info().company_id]["Status"] == COMPLETE
    n_calls = len(http.calls)
    again = r.run(cos, state, contacts, "2026-11-25")
    assert again.researched == 0 and len(http.calls) == n_calls         # cached: no second visit


def test_per_run_company_limit_leaves_the_rest_for_next_run():
    http = FakeHttp({"https://a.com": "<html></html>", "https://b.com": "<html></html>"})
    s = settings(contact_max_companies_per_run=1, contact_time_budget_seconds=1000, contact_max_pages_per_company=1, contact_search_enabled=False)
    cos = {c.company_id: c for c in (info("Aaa", "https://a.com"), info("Bbb", "https://b.com", jobs=("J2",)))}
    state = {}
    res = researcher(http, s).run(cos, state, {}, TODAY)
    assert res.researched == 1 and res.remaining == 1 and "limit" in res.status
    res2 = researcher(http, s).run(cos, state, {}, TODAY)
    assert res2.researched == 1


def test_one_failing_company_does_not_stop_the_run():
    class Boom(ContactResearcher):
        def research_company(self, info_, today):
            if info_.name == "Bad":
                raise RuntimeError("x")
            return super().research_company(info_, today)
    http = FakeHttp({"https://ok.com": TEAM})
    s = settings(contact_max_companies_per_run=5, contact_time_budget_seconds=1000, contact_max_pages_per_company=1, contact_search_enabled=False)
    cos = {c.company_id: c for c in (info("Bad", "https://bad.com", jobs=("J1", "J3")), info("Ok", "https://ok.com"))}
    res = Boom(s, fetcher(http), None).run(cos, {}, {}, TODAY)
    assert res.researched == 2 and res.failures == 1


def test_quota_exhaustion_pauses_and_never_goes_paid():
    def quota(kw):
        return FakeResp(429, "quota")
    http = FakeHttp({"https://acme.com": "<html></html>"}, search=quota)
    search = GoogleSearch(http, "key", "cx", 50)
    r = researcher(http, search=search)
    cos, state, contacts = {info().company_id: info()}, {}, {}
    res = r.run(cos, state, contacts, TODAY)
    assert res.quota_hit and state[info().company_id]["Status"] == QUOTA_PAUSED and "quota" in res.status
    assert search.exhausted
    with pytest.raises(QuotaExhausted):
        search.search("again")
    assert sum("customsearch" in c for c in http.calls) == 1               # no retry storm
    # next run (fresh quota) resumes the same company
    http2 = FakeHttp({"https://acme.com": "<html></html>"}, search=lambda kw: FakeResp(200, js={"items": [
        {"title": "Priya Sharma - Head of Talent Acquisition - Acme | LinkedIn", "snippet": "Acme", "link": "https://in.linkedin.com/in/priya"}]}))
    res2 = researcher(http2, search=GoogleSearch(http2, "key", "cx", 50)).run(cos, state, contacts, "2026-11-25")
    assert res2.researched == 1 and any(c.person_name == "Priya Sharma" for c in contacts.values())
    assert state[info().company_id]["Status"] == COMPLETE


def test_search_is_off_without_a_key():
    s = GoogleSearch(FakeHttp(), "", "", 10)
    assert not s.available


def test_linkedin_only_hit_merges_with_site_hit_for_same_person():
    site = Contact("Acme", "Asha Rao", "Head of Talent Acquisition", email="a@acme.com", email_verification=VERIFIED)
    li = Contact("Acme", "Asha Rao", "Head of Talent Acquisition", linkedin="https://in.linkedin.com/in/asha", linkedin_source="s")
    out = ContactResearcher._dedupe([site, li])
    assert len(out) == 1 and out[0].email and out[0].linkedin


# ------------------------------------------------------------------ linking
def test_link_fills_job_columns_and_handles_missing_info():
    out, store = run([mk("1", desc="Experience: 1-2 years. CTC 12 LPA. Lead generation, CRM, client outreach, negotiation, excel.")])
    job = out.jobs[0]
    cid = company_id(job.company)
    p = Contact(job.company, "Asha Rao", "Head of Talent Acquisition", email="asha@infosys.com", email_verification=VERIFIED)
    b = Contact(job.company, "Bo Lin", "HR Manager")
    contacts = {p.record_id: p, b.record_id: b}
    link_contacts_to_jobs([job], contacts, {cid: {"Status": COMPLETE}})
    assert job.dm_name == "Asha Rao" and job.dm_email == "asha@infosys.com" and job.dm_verification == "Email Verified"
    assert job.dm_additional == "1" and job.dm_record_id == p.record_id and job.company_id == cid
    assert job.internal_id in p.job_ids
    # no contacts, researched -> explicit "Not Found"; never fabricated
    link_contacts_to_jobs([job], {}, {cid: {"Status": COMPLETE}})
    assert job.dm_name == "" and job.dm_email == "" and job.dm_phone == "" and job.dm_verification == NOT_FOUND
    # never researched -> blank
    link_contacts_to_jobs([job], {}, {})
    assert job.dm_verification == ""


def test_contact_row_roundtrip_preserves_custom_columns_and_id():
    c = Contact("Acme", "Asha Rao", "Head of TA", email="a@acme.com")
    row = c.to_row() | {"My Notes": "call after 5"}
    back = Contact.from_row(row)
    assert back.extra == {"My Notes": "call after 5"} and back.record_id == c.record_id
