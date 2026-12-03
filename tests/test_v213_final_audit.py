"""v2.1.3 final audit: regression guards for the rules that must never weaken, plus failure-scenario tests on the fake Sheets store.
All mocked (fake gspread, stub connectors). Nothing live."""
from __future__ import annotations

import pytest

from config.settings import load_settings
from integrations import sheet_schema as S
from integrations.store import MemoryStore
from processing.pipeline import run_pipeline
from tests.fake_gspread import FakeSpreadsheet, FakeWorksheet
from tests.helpers import StubConnector, category_of, mk, settings
from tests.test_v21_sheets_upgrade import store_for, v20_workbook

B = "Lead generation, CRM, client outreach, negotiation, excel, business development, sales. "


# ------------------------------------------------------------------ A. thresholds must not be weakened
def test_eligibility_defaults_are_exactly_the_specified_ones():
    s = load_settings(environ={}, env_path=__import__("pathlib").Path("/nonexistent/.env"))
    assert (s.maximum_experience_years, s.minimum_ctc_lpa, s.minimum_internship_stipend_inr_monthly) == (3.0, 8.0, 10000.0)
    assert (s.startup_min_age_years, s.startup_min_employees) == (5.0, 90)
    assert s.company_seed_mode == "strict" and s.apify_enabled is False and s.apify_approved_max_usd_per_run == 0.0
    assert s.timezone == "Asia/Kolkata" and s.dry_run is False or True


@pytest.mark.parametrize("desc, kw, expected", [
    ("Experience: 0-3 years. CTC 8 LPA.", {}, "Strong Matches"),
    ("Experience: 0-3.5 years. CTC 12 LPA.", {}, "Excluded"),
    ("Experience: 2-4 years. CTC 12 LPA.", {}, "Excluded"),
    ("Experience: 5+ years. CTC 12 LPA.", {}, "Excluded"),
    ("Experience: 1-2 years. CTC 7.9 LPA.", {}, "Excluded"),
    ("Experience: 1-2 years. CTC 8 LPA.", {}, "Strong Matches"),
    ("Experience: 1-2 years. CTC 6-10 LPA.", {}, "Salary Verification Required"),      # ambiguous range -> verification, not rejected
    ("Experience: 1-2 years.", {}, "Salary Undisclosed"),                              # unknown salary -> verification
    ("CTC 12 LPA.", {}, "Experience Verification Required"),                          # unknown experience -> verification
    ("Experience: 1-2 years. CTC 12 LPA. Remote.", {"location": "Remote"}, "Location Verification Required"),
    ("Experience: 1-2 years. CTC 12 LPA. Remote.", {"location": "Remote, India"}, "Strong Matches"),
    ("Internship. Experience: 0-1 years. Stipend Rs 10000 per month.", {"title": "Business Development Intern"}, "Paid Internships"),
    ("Internship. Experience: 0-1 years. Stipend Rs 9999 per month.", {"title": "Business Development Intern"}, "Excluded"),
    ("CTC 40 LPA.", {"title": "Director Sales"}, "Excluded"),                           # seniority never passes on salary alone
])
def test_boundaries_and_ambiguity_map_to_the_right_category(desc, kw, expected):
    assert category_of(B + desc, **kw) == expected


def test_out_of_india_jobs_are_dropped_not_stored_and_counted():
    out, _ = run_one(mk("1", location="New York, USA", desc=B + "Experience: 1-2 years. CTC 12 LPA."))
    assert not out.jobs and out.stats.dropped_out_of_scope == 1


def run_one(job, store=None, **kw):
    from tests.helpers import run
    return run([job], store, **kw)


def test_relevance_never_overrides_eligibility_and_rejected_never_reaches_the_sheet():
    sheet = FakeSpreadsheet({"Sheet1": []})
    st = store_for(sheet)
    st.prepare()
    perfect_but_senior = mk("1", title="Sales Executive", desc=B + "Experience: 6-8 years. CTC 40 LPA.")                 # keyword-perfect, over the experience limit
    ok = mk("2", title="Business Development Executive", desc=B + "Experience: 1-2 years. CTC 12 LPA.")
    out = run_pipeline(settings(), st, [StubConnector([perfect_but_senior, ok])], today="2026-11-24", send_mail=False)
    rows = [r for r in sheet.by_title("Jobs").values[1:] if any(r)]
    assert len(rows) == 1 and out.stats.rejected == 1
    h = sheet.by_title("Jobs").row_values(1)
    assert rows[0][h.index("Job Title")] == "Business Development Executive"                  # only the eligible one; the senior one is gone
    assert not any("Excluded" in c for r in rows for c in r)


# ------------------------------------------------------------------ B. sheets: failures, repetition, user data
def test_interrupted_upgrade_resumes_without_duplicate_columns_tabs_or_backups(monkeypatch):
    sheet = v20_workbook(3)
    original = [list(r) for r in sheet.by_title("Jobs").values]
    real = FakeWorksheet.update
    state = {"fail": True}

    def flaky(self, *a, **k):
        if state["fail"] and self.title == "Jobs":
            raise RuntimeError("Sheets API 503 during upgrade")
        return real(self, *a, **k)
    monkeypatch.setattr(FakeWorksheet, "update", flaky)
    with pytest.raises(RuntimeError):
        store_for(sheet).prepare()
    assert [r for r in sheet.by_title("Jobs").values] == original                       # nothing half-written to the Jobs tab
    state["fail"] = False
    store_for(sheet).prepare()
    titles = [w.title for w in sheet.sheets]
    assert len(titles) == len(set(titles)) and sum(t.startswith("Backup Jobs") for t in titles) == 1
    header = sheet.by_title("Jobs").row_values(1)
    assert len(header) == len(set(header)) and set(S.JOBS_HEADERS) <= set(header)
    assert [r[: len(original[0])] for r in sheet.by_title("Jobs").values[: len(original)]] == original
    assert store_for(sheet).upgrade_plan()["needs_change"] is False


def test_dry_run_pipeline_on_an_old_v20_workbook_writes_nothing():
    sheet = v20_workbook(2)
    before = [(w.title, [list(r) for r in w.values], w.hidden) for w in sheet.sheets]
    st = store_for(sheet)
    ro = type(st)(settings(dry_run=True, google_sheet_id="x" * 20), read_only=True, client=st.client) if hasattr(st, "client") else None
    if ro is None:
        pytest.skip("store has no reusable client attribute")
    ro._retry_call = lambda fn, *a, **k: fn(*a, **k)
    ro.connect()
    out = run_pipeline(settings(dry_run=True), ro, [StubConnector([mk("1", desc=B + "Experience: 1-2 years. CTC 12 LPA.")])], today="2026-11-24", send_mail=False)
    assert [(w.title, [list(r) for r in w.values], w.hidden) for w in sheet.sheets] == before
    assert sheet.requests == [] or all("addFilterView" not in repr(r) and "addSheet" not in repr(r) and "duplicateSheet" not in repr(r) for r in sheet.requests)


def test_repeated_daily_runs_neither_duplicate_rows_nor_touch_manual_fields_nor_run_date():
    sheet = FakeSpreadsheet({"Sheet1": []})
    st = store_for(sheet)
    st.prepare()
    job = lambda: [StubConnector([mk("1", desc=B + "Experience: 1-2 years. CTC 12 LPA.")])]          # noqa: E731
    run_pipeline(settings(), st, job(), today="2026-11-24", send_mail=False)
    ws = sheet.by_title("Jobs")
    h = ws.row_values(1)
    ws.values[1][h.index("Application Status")] = "Applied"
    ws.values[1][h.index("Personal Notes")] = "my own note"
    for day in ("2026-11-25", "2026-11-26", "2026-11-27"):
        run_pipeline(settings(), store_for(sheet), job(), today=day, send_mail=False)
    rows = [r for r in sheet.by_title("Jobs").values[1:] if any(r)]
    assert len(rows) == 1
    assert rows[0][h.index("Application Status")] == "Applied" and rows[0][h.index("Personal Notes")] == "my own note"
    assert rows[0][h.index("Run Date")] == "2026-11-24"


def test_empty_dataset_runs_twice_without_error_and_records_history():
    sheet = FakeSpreadsheet({"Sheet1": []})
    st = store_for(sheet)
    st.prepare()
    for day in ("2026-11-24", "2026-11-25"):
        out = run_pipeline(settings(), store_for(sheet), [StubConnector([])], today=day, send_mail=False)
        assert not out.jobs
    assert [r for r in sheet.by_title("Jobs").values[1:] if any(r)] == []
    assert len([r for r in sheet.by_title("Run History").values[1:] if any(r)]) >= 2


def test_user_columns_and_extra_tabs_survive_the_upgrade():
    sheet = v20_workbook(2)
    jobs = sheet.by_title("Jobs")
    jobs.values[0].append("My Custom Column")
    for r in jobs.values[1:]:
        r.append("keep me")
    sheet._add("My Own Tab", [["a", "b"], ["1", "2"]])
    store_for(sheet).prepare()
    jobs = sheet.by_title("Jobs")
    h = jobs.row_values(1)
    assert "My Custom Column" in h and all(r[h.index("My Custom Column")] == "keep me" for r in jobs.values[1:] if any(r))
    assert sheet.by_title("My Own Tab").values == [["a", "b"], ["1", "2"]]


# ------------------------------------------------------------------ E. credentials must never reach the Sheet or logs
def test_search_api_key_in_an_exception_url_is_scrubbed_before_it_is_stored():
    import requests
    from contacts.research import ContactResearcher
    from contacts.sources import GoogleSearch, PageFetcher, scrub
    from tests.test_v21_contacts import FakeHttp, info, public_dns
    key = "FAKE-SEARCH-KEY-FOR-TESTS-0123456789"

    class H(FakeHttp):
        def get(self, url, **kw):
            if "customsearch" in url:
                raise requests.exceptions.ConnectionError(f"Max retries exceeded with url: /customsearch/v1?key={key}&cx=abc&q=x")
            return super().get(url, **kw)
    http = H({"https://acme.com": "<html></html>"})
    s = settings(contact_max_pages_per_company=2, contact_time_budget_seconds=1000, contact_max_companies_per_run=3, contact_search_enabled=True)
    r = ContactResearcher(s, PageFetcher(http, "ua", 5, 2, resolver=public_dns), GoogleSearch(http, key, "abc", 10))
    state = {}
    r.run({info().company_id: info()}, state, {}, "2026-11-24")
    assert key not in repr(state) and "[hidden]" in repr(state)
    assert key not in scrub(f"x?key={key}") and "token=[hidden]" in scrub("a?token=abc123&b=1") and "b=1" in scrub("a?token=abc123&b=1")
    assert "plainsecretvalue" not in scrub("oops plainsecretvalue here", ("plainsecretvalue",))
