"""Company-level contact research: ONE queue, one research per company (not per job), cached, resumable, quota-aware.

Queue order
  1  companies never researched (most eligible jobs first)
  2  companies whose research was interrupted / paused by a quota / only partly done
  3  failed companies, once CONTACT_RETRY_DAYS have passed (up to CONTACT_MAX_ATTEMPTS in a row)
  4  completed companies whose data is older than CONTACT_REFRESH_DAYS
State is kept per company in the hidden 'Contact Research' tab, so a run that ends early (time budget, quota, crash) simply
continues from the same queue next time. Free sources only; no AI call is made here (so no AI quota is spent).
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import date, timedelta

from config.settings import Settings
from contacts import extract as X
from contacts.models import (HIGH, MEDIUM, NOT_FOUND, ROLE_MAILBOX, UNVERIFIED, VERIFIED, Contact, company_id, select_primary,
                             verification_summary)
from contacts.sources import GoogleSearch, PageFetcher, QuotaExhausted, scrub
from core.models import Job
from core.textutil import norm_company
from processing import categories as C

log = logging.getLogger("contacts")
PENDING, IN_PROGRESS, COMPLETE, PARTIAL, FAILED, NO_WEBSITE, QUOTA_PAUSED = (
    "Pending", "In Progress", "Complete", "Partial", "Failed", "No Website", "Quota Paused")
RESUMABLE = (IN_PROGRESS, PARTIAL, QUOTA_PAUSED)
SMALL_CLASSES = ("startup", "sme")


@dataclass
class CompanyInfo:
    company_id: str
    name: str
    website: str = ""
    job_ids: list[str] = field(default_factory=list)
    best_score: int = 0
    small: bool = False


@dataclass
class ResearchResult:
    researched: int = 0
    contacts_new: int = 0
    emails_verified: int = 0
    phones_verified: int = 0
    failures: int = 0
    quota_hit: bool = False
    queued: int = 0
    remaining: int = 0
    time_up: bool = False
    status: str = "not run"
    notes: list[str] = field(default_factory=list)


def eligible_companies(jobs: list[Job], scope: str = "qualifying") -> dict[str, CompanyInfo]:
    """Companies behind at least one eligible job (Strong / Possible / Paid Internship). scope='stored' widens it to every stored,
    non-rejected, not-closed job. Rejected jobs never create research work."""
    out: dict[str, CompanyInfo] = {}
    for j in jobs:
        if not j.company or j.category == C.EXCLUDED or j.job_status == "Closed":
            continue
        if scope == "qualifying" and not C.is_qualifying(j.category):
            continue
        cid = company_id(j.company)
        info = out.setdefault(cid, CompanyInfo(cid, j.company))
        info.job_ids.append(j.internal_id)
        info.best_score = max(info.best_score, j.match_score)
        info.website = info.website or j.company_website
        low = (j.company_classification or "").lower()
        info.small = info.small or any(k in low for k in SMALL_CLASSES)
    return out


def _d(s: str) -> date | None:
    try:
        return date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


def build_queue(companies: dict[str, CompanyInfo], state: dict[str, dict], today: str, s: Settings) -> list[tuple[CompanyInfo, str]]:
    t = date.fromisoformat(today)
    buckets: list[list[tuple[int, CompanyInfo, str]]] = [[], [], [], []]
    for cid, info in companies.items():
        st = state.get(cid)
        prio = -len(info.job_ids) * 1000 - info.best_score
        if st is None or st.get("Status", "") in ("", PENDING):
            buckets[0].append((prio, info, "new"))
            continue
        status = st.get("Status", "")
        if status in RESUMABLE:
            buckets[1].append((prio, info, "resume"))
        elif status in (FAILED, NO_WEBSITE):
            last = _d(st.get("Last Attempt", ""))
            attempts = int(float(st.get("Attempts") or 0))
            if attempts < s.contact_max_attempts and (last is None or (t - last).days >= s.contact_retry_days):
                buckets[2].append((prio, info, "retry"))
            elif (_d(st.get("Next Refresh Due", "")) or t) <= t and attempts >= s.contact_max_attempts:
                buckets[3].append((prio, info, "refresh"))
        else:
            due = _d(st.get("Next Refresh Due", "")) or (( _d(st.get("Last Researched", "")) or t) + timedelta(days=s.contact_refresh_days))
            if due <= t:
                buckets[3].append((prio, info, "refresh"))
    return [(i, why) for b in buckets for _, i, why in sorted(b, key=lambda x: x[0])]


def merge_contact(old: Contact, new: Contact) -> bool:
    """Fill blanks and upgrade verification; never delete or downgrade. Returns True when anything changed."""
    changed = False
    for attr in ("designation", "department", "linkedin", "linkedin_source", "website"):
        if not getattr(old, attr) and getattr(new, attr):
            setattr(old, attr, getattr(new, attr))
            changed = True
    for val, src, ver in (("email", "email_source", "email_verification"), ("phone", "phone_source", "phone_verification")):
        if new and getattr(new, val):
            if not getattr(old, val) or (getattr(old, ver) != VERIFIED and getattr(new, ver) == VERIFIED):
                if getattr(old, val) != getattr(new, val) or getattr(old, ver) != getattr(new, ver):
                    setattr(old, val, getattr(new, val))
                    setattr(old, src, getattr(new, src))
                    setattr(old, ver, getattr(new, ver))
                    changed = True
    rank = {HIGH: 0, MEDIUM: 1}
    if rank.get(new.confidence, 2) < rank.get(old.confidence, 2):
        old.confidence, changed = new.confidence, True
    return changed


class ContactResearcher:
    def __init__(self, settings: Settings, fetcher: PageFetcher | None, search: GoogleSearch | None, clock=time.monotonic) -> None:
        self.s, self.fetcher, self.search, self.clock = settings, fetcher, search, clock
        self._deadline = float("inf")                      # run() sets the real per-run deadline

    # -------------------------------------------------------------- one company
    def research_company(self, info: CompanyInfo, today: str) -> tuple[list[Contact], str, dict]:
        """-> (contacts found, status, details). Never raises for a site problem; a quota stop yields status Quota Paused."""
        found: list[Contact] = []
        detail = {"pages": 0, "searches": 0, "error": ""}
        website = info.website if info.website.startswith("http") else ("https://" + info.website if info.website else "")
        domain = X.site_domain(website) if website else ""
        pages_ok = 0
        interrupted = False                    # the TIME BUDGET stopped the required research before it was finished
        max_req = max(1, int(self.s.contact_max_pages_per_company))
        if website and self.fetcher:
            requests_made = 1                  # CONTACT_MAX_PAGES_PER_COMPANY is a limit on page REQUEST ATTEMPTS (home page included),
            home, why = self.fetcher.get(website)   # successful or not; robots.txt lookups are separate and cached per host
            detail["error"] = why
            urls = self.fetcher.candidate_urls(website, home)
            pages: list[tuple[str, str]] = [(website, home)] if home else []
            for u in urls:
                if u.rstrip("/") == website.rstrip("/"):
                    continue
                if requests_made >= max_req:
                    break                      # the configured limit is reached: this is a normal end, not an interruption
                if self.clock() > self._deadline:
                    interrupted = True
                    break
                requests_made += 1
                html, _ = self.fetcher.get(u)
                if html:
                    pages.append((u, html))
            for u, html in pages:
                pages_ok += 1
                f = X.parse_page(u, html, info.name, domain)
                found += f.people
                found += X.role_mailboxes(f, info.name, domain, today)
            detail["pages"] = pages_ok
            detail["requests"] = requests_made
        status = COMPLETE
        if self.search and self.s.contact_search_enabled and self.search.available:
            if self.clock() > self._deadline:
                interrupted = True             # the search step is part of the required research and has not run
            else:
                try:
                    found += self._search_people(info, today, detail)
                except QuotaExhausted as exc:
                    status = QUOTA_PAUSED
                    detail["error"] = scrub(exc, self._secrets())
        elif self.s.contact_search_enabled and not (self.search and self.search.key):
            detail["search"] = "off (no GOOGLE_CSE_API_KEY / GOOGLE_CSE_ID)"
        if status != QUOTA_PAUSED and interrupted:
            status = PARTIAL                   # resumable: never Complete, never given a Next Refresh Due
            detail["interrupted"] = True
            detail["error"] = "time budget reached before research finished; resumes next run"
        elif not website and not found and status != QUOTA_PAUSED:
            status = NO_WEBSITE
        elif website and pages_ok == 0 and not found and status != QUOTA_PAUSED:
            status = FAILED
        for c in found:
            c.website, c.last_researched = website, today
        return self._dedupe(found), status, detail

    def _secrets(self) -> tuple[str, ...]:
        return tuple(x for x in (getattr(self.s, "google_cse_api_key", ""), getattr(self.s, "google_cse_id", ""),
                                 getattr(self.search, "key", "") if self.search else "") if x)

    def _search_people(self, info: CompanyInfo, today: str, detail: dict) -> list[Contact]:
        out: list[Contact] = []
        queries = ['site:linkedin.com/in "%s" ("Head of Talent Acquisition" OR "Talent Acquisition Manager" OR "HR Manager" OR "Recruitment Manager" OR "Head of HR")' % info.name]
        if info.small:
            queries.append('site:linkedin.com/in "%s" (Founder OR "Co-Founder" OR Director)' % info.name)
        for q in queries:
            detail["searches"] += 1
            for r in self.search.search(q):
                c = X.parse_search_result(r["title"], r["snippet"], r["link"], info.name)
                if c:
                    c.last_researched = today
                    out.append(c)
        return out

    @staticmethod
    def _dedupe(cs: list[Contact]) -> list[Contact]:
        by: dict[str, Contact] = {}
        for c in cs:
            key = c.record_id
            if key not in by:
                by[key] = c
            else:
                merge_contact(by[key], c)
        # a LinkedIn-only hit and a website hit for the same person (same normalised name) are one person
        names: dict[str, Contact] = {}
        for c in list(by.values()):
            if c.contact_type != "Person":
                continue
            k = norm_company(c.person_name)
            if k in names:
                merge_contact(names[k], c)
                by.pop(c.record_id, None)
            else:
                names[k] = c
        return list(by.values())

    # ---------------------------------------------------------------- the run
    def run(self, companies: dict[str, CompanyInfo], state: dict[str, dict], contacts: dict[str, Contact], today: str) -> ResearchResult:
        res = ResearchResult()
        queue = build_queue(companies, state, today, self.s)
        res.queued = len(queue)
        self._deadline = self.clock() + self.s.contact_time_budget_seconds
        t = date.fromisoformat(today)
        done = 0
        for info, why in queue:
            if done >= self.s.contact_max_companies_per_run:
                break
            if self.clock() > self._deadline:
                res.time_up = True
                break
            if self.search and self.search.exhausted and not (self.fetcher and info.website):
                continue                                   # nothing it could do without the exhausted search quota
            st = state.setdefault(info.company_id, {})
            attempts = int(float(st.get("Attempts") or 0))
            try:
                found, status, detail = self.research_company(info, today)
            except Exception as exc:  # noqa: BLE001 - one company never stops the run
                found, status, detail = [], FAILED, {"pages": 0, "searches": 0, "error": f"{type(exc).__name__}: {scrub(exc, self._secrets())[:120]}"}
            done += 1
            res.researched += 1
            new_here = 0
            for c in found:
                cur = contacts.get(c.record_id)
                if cur is None:
                    contacts[c.record_id] = c
                    new_here += 1
                    res.contacts_new += 1
                else:
                    merge_contact(cur, c)
                    cur.last_researched = today
            if status in (FAILED, NO_WEBSITE):
                res.failures += 1
            if status == QUOTA_PAUSED:
                res.quota_hit = True
            if status == PARTIAL:
                res.time_up = True             # the budget ran out in the middle of this company: it resumes first next run
            ok_status = status in (COMPLETE,)
            total = sum(1 for c in contacts.values() if c.company_id == info.company_id)
            st.update({"Company ID": info.company_id, "Company Name": info.name, "Website": info.website, "Status": status,
                       "Eligible Jobs": str(len(info.job_ids)), "Contacts Found": str(total),
                       "Attempts": "0" if ok_status else str(attempts if status == PARTIAL else attempts + 1), "Last Attempt": today,
                       "Pages Checked": str(detail.get("pages", 0)), "Searches Used": str(detail.get("searches", 0)),
                       "Last Error": scrub(detail.get("error", ""), self._secrets())[:200], "Notes": detail.get("search", "")})
            if ok_status:
                st["Last Researched"] = today
                st["Next Refresh Due"] = (t + timedelta(days=self.s.contact_refresh_days)).isoformat()
            if res.quota_hit and self.search and self.search.exhausted:
                res.notes.append("free search quota exhausted: remaining companies resume on the next run")
        res.remaining = max(0, res.queued - res.researched)
        res.emails_verified = sum(1 for c in contacts.values() if c.email_verification == VERIFIED)
        res.phones_verified = sum(1 for c in contacts.values() if c.phone_verification == VERIFIED)
        res.status = ("quota paused" if res.quota_hit else "time budget reached" if res.time_up else
                      "queue not finished (per-run company limit)" if res.remaining else "queue complete")
        return res


def link_contacts_to_jobs(jobs: list[Job], contacts: dict[str, Contact], state: dict[str, dict]) -> dict[str, int]:
    """Fill Company ID and the Primary Decision Maker columns of every stored, non-rejected job from the cached company contacts,
    and refresh each contact's Associated Job IDs. Pure; no research, no network. Rejected rows are only given a Company ID."""
    by_company: dict[str, list[Contact]] = {}
    for c in contacts.values():
        by_company.setdefault(c.company_id, []).append(c)
        c.job_ids = []
    changed = 0
    for j in jobs:
        if not j.company:
            continue
        cid = company_id(j.company)
        j.company_id = cid
        if j.category == C.EXCLUDED:
            continue
        cs = by_company.get(cid, [])
        before = (j.dm_record_id, j.dm_email, j.dm_phone, j.dm_verification, j.dm_additional)
        if not cs:
            researched = (state.get(cid) or {}).get("Status") in (COMPLETE, NO_WEBSITE, FAILED)
            j.dm_name = j.dm_designation = j.dm_email = j.dm_phone = j.dm_linkedin = j.dm_record_id = j.dm_additional = ""
            j.dm_verification = NOT_FOUND if researched and (state.get(cid) or {}).get("Status") == COMPLETE else ""
        else:
            small = any(k in (j.company_classification or "").lower() for k in SMALL_CLASSES)
            p = select_primary(cs, j, small)
            j.dm_name = "" if p.contact_type == ROLE_MAILBOX else p.person_name
            j.dm_designation = p.designation
            j.dm_email, j.dm_phone, j.dm_linkedin = p.email, p.phone, p.linkedin
            j.dm_verification = verification_summary(p)
            j.dm_additional = str(len(cs) - 1)
            j.dm_record_id = p.record_id
            for c in cs:
                c.job_ids.append(j.internal_id)
        changed += before != (j.dm_record_id, j.dm_email, j.dm_phone, j.dm_verification, j.dm_additional)
    return {"jobs_updated": changed}
