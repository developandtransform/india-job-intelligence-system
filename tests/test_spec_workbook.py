"""Four-tab workbook, filter views, dropdowns, hidden AI cache, manual-field preservation, Run History, Dashboard formulas.
Mocked Google API (tests/fake_gspread.py) - proves OUR logic, not Google's behaviour."""
import shutil
import subprocess
from pathlib import Path

import pytest

from core.models import MANUAL_COLUMNS, Job
from integrations import dashboard as D
from integrations import filter_views as FV
from integrations import google_sheets as G
from integrations import sheet_schema as S
from processing.pipeline import run_pipeline
from tests.fake_gspread import FakeClient, FakeSpreadsheet
from tests.helpers import StubConnector, TODAY, mk, settings

GOOD = "Experience: 1-2 years. CTC 10 LPA. Own lead generation and client outreach for enterprise accounts. " * 2


def store_for(sheet: FakeSpreadsheet, **kw) -> G.GoogleSheetsStore:
    st = G.GoogleSheetsStore(settings(google_sheet_id="x" * 20, **kw), client=FakeClient(sheet))
    st._retry_call = lambda fn, *a, **k: fn(*a, **k)
    st.connect()
    return st


def fresh() -> tuple[FakeSpreadsheet, G.GoogleSheetsStore]:
    sheet = FakeSpreadsheet({"Sheet1": []})
    st = store_for(sheet)
    st.prepare()
    return sheet, st


# ------------------------------------------------------------------------------------------------------ structure
def test_fresh_workbook_has_the_four_tabs_plus_decision_makers_and_two_hidden_technical_tabs():
    # v2.1.0: the four-tab layout + the visible "Decision Makers" tab; "AI Cache" and "Contact Research" are hidden
    sheet, st = fresh()
    assert sorted(w.title for w in sheet.sheets if not w.hidden) == sorted(S.ALL_VISIBLE_TABS)
    assert sheet.by_title("AI Cache").hidden and sheet.by_title("Contact Research").hidden and len(sheet.sheets) == 7
    assert sheet.by_title("Jobs").row_values(1) == S.JOBS_HEADERS
    assert sheet.by_title("Company Registry").row_values(1) == S.NEW_REGISTRY_HEADERS
    assert sheet.by_title("Run History").row_values(1) == S.RUN_HEADERS


def test_jobs_tab_has_the_requested_visible_columns_in_order():
    want = ["Job ID", "Job Title", "Company", "Function", "Location", "Employment Type", "Experience Requirement", "CTC (LPA)", "Monthly Stipend",
            "Eligibility Category", "Match Score", "Verification Flags", "Company Classification", "Source", "Posted Date", "First Seen", "Last Seen",
            "Direct Application URL", "Application Status", "Applied Date", "Follow-up Date", "Personal Notes"]
    assert S.JOBS_HEADERS[:22] == want
    assert len(S.JOBS_HEADERS) == len(set(S.JOBS_HEADERS)) == 83                  # no technical column was dropped (73 original + 10 added in v2.1.0)


def test_all_eleven_filter_views_exist_and_are_views_not_tabs():
    sheet, _ = fresh()
    titles = [f["title"] for f in sheet.filter_views[sheet.by_title("Jobs").id]]
    assert titles == list(FV.view_formulas())
    assert titles[:5] == ["New Today", "Strong Matches", "Possible Matches", "Paid Internships", "Needs Verification"]
    assert {"Discovered Today (Run Date)", "Has Decision Maker Email", "Has Decision Maker Phone", "Verified Contact"} <= set(titles)
    assert "Strong Matches" not in [w.title for w in sheet.sheets]


def test_reapplying_the_layout_replaces_views_it_never_duplicates_them():
    sheet, st = fresh()
    st.apply_layout()
    st.apply_layout()
    assert len(sheet.filter_views[sheet.by_title("Jobs").id]) == len(FV.view_formulas())


def test_filter_view_formulas_point_at_the_right_columns():
    f = FV.view_formulas()
    cat = S.JOBS_HEADERS.index("Eligibility Category") + 1
    letter = D.col_letter(cat)
    assert f"${letter}2=\"Strong Matches\"" in f["Strong Matches"]
    assert f"${D.col_letter(S.JOBS_HEADERS.index('Application Status') + 1)}2=\"Applied\"" in f["Applied"]
    assert "Excluded" in f["Rejected"] and "Closed" in f["Closed"]
    assert all(v.startswith("=") for v in f.values())


def test_application_status_dropdown_and_notes_are_configured():
    sheet, _ = fresh()
    rules = [r["setDataValidation"] for r in sheet.requests if "setDataValidation" in r]
    status_col = S.JOBS_HEADERS.index("Application Status")
    rule = next(r for r in rules if r["range"]["startColumnIndex"] == status_col)
    vals = [v["userEnteredValue"] for v in rule["rule"]["condition"]["values"]]
    assert vals == ["New", "Saved", "Applied", "Interview", "Rejected", "Offer", "Closed"] or set(vals) == {"New", "Saved", "Applied", "Interview", "Offer", "Rejected", "Closed"}


def test_technical_columns_are_hidden_not_deleted():
    sheet, _ = fresh()
    hidden = {r["updateDimensionProperties"]["range"]["startIndex"] for r in sheet.requests
              if "updateDimensionProperties" in r and r["updateDimensionProperties"]["properties"].get("hiddenByUser")}
    assert S.JOBS_HEADERS.index("Content Hash") in hidden and S.JOBS_HEADERS.index("Job Title") not in hidden
    assert S.JOBS_HEADERS.index("Application Status") not in hidden


def test_legacy_workbook_is_refused_not_silently_recreated():
    sheet = FakeSpreadsheet({"All Jobs": [["Internal Job ID"]], "Company Registry": [S.REGISTRY_HEADERS]})
    st = store_for(sheet)
    assert st.is_legacy()
    with pytest.raises(G.MigrationRequired, match="migrate-sheet"):
        st.prepare()
    assert [w.title for w in sheet.sheets] == ["All Jobs", "Company Registry"]            # nothing was created
    assert "migrate-sheet" in st.validate_structure()[0]


def test_running_prepare_twice_changes_nothing_the_second_time():
    sheet, st = fresh()
    n = len(sheet.requests)
    st.prepare()
    assert len(sheet.requests) - n <= 1                                                    # only the (idempotent) hide of AI Cache


# ------------------------------------------------------------------------------------------------ manual data
def test_manual_columns_survive_every_run_and_are_never_overwritten():
    sheet, st = fresh()
    conn = lambda: [StubConnector([mk("1", desc=GOOD)])]
    run_pipeline(settings(), st, conn(), today=TODAY, send_mail=False)
    ws = sheet.by_title("Jobs")
    header = ws.row_values(1)
    row = ws.values[1]
    vals = {"Application Status": "Interview", "Applied Date": "2026-11-20", "Follow-up Date": "2026-12-01", "Personal Notes": "call Friday"}
    for h, v in vals.items():
        row[header.index(h)] = v
    for d in ("2026-11-25", "2026-11-26", "2026-11-27"):
        st2 = store_for(sheet)
        run_pipeline(settings(), st2, conn(), today=d, send_mail=False)
    row = sheet.by_title("Jobs").values[1]
    assert {h: row[header.index(h)] for h in vals} == vals
    assert len([r for r in sheet.by_title("Jobs").values[1:] if any(r)]) == 1             # still one row: no duplicate job


def test_a_job_exists_once_under_its_stable_id():
    sheet, st = fresh()
    for d in ("2026-11-24", "2026-11-25"):
        run_pipeline(settings(), store_for(sheet), [StubConnector([mk("1", desc=GOOD), mk("1", desc=GOOD)])], today=d, send_mail=False)
    ids = sheet.by_title("Jobs").col_values(1)[1:]
    assert len(ids) == len(set(ids)) == 1


def test_manual_columns_are_declared_in_one_place():
    assert MANUAL_COLUMNS == ["Application Status", "Notes", "Applied Date", "Follow-up Date"]


# -------------------------------------------------------------------------------------------------- run history
def test_run_history_gets_one_run_row_first_then_connector_and_source_rows():
    sheet, st = fresh()
    out = run_pipeline(settings(), st, [StubConnector([mk("1", desc=GOOD)], name="jobspy")], today=TODAY, send_mail=False)
    rows = sheet.by_title("Run History").get_all_values()
    h = rows[0]
    typ = [r[h.index("Record Type")] for r in rows[1:]]
    assert typ[0] == "Run" and "Connector" in typ
    run = dict(zip(h, rows[1]))
    assert run["Run #"] == "1" and run["Jobs Fetched"] == "1" and run["New Jobs"] == "1" and run["Key"] == "1|Run"
    assert run["Run Status"] in ("Success", "Partial") and run["Email Count"] == "1"
    run_pipeline(settings(), store_for(sheet), [StubConnector([mk("1", desc=GOOD)], name="jobspy")], today="2026-11-25", send_mail=False)
    nums = {r[0] for r in sheet.by_title("Run History").get_all_values()[1:]}
    assert nums == {"1", "2"}


def test_run_history_is_compact_no_log_dump():
    sheet, st = fresh()
    run_pipeline(settings(), st, [StubConnector([mk("1", desc=GOOD)])], today=TODAY, send_mail=False)
    assert len(sheet.by_title("Run History").get_all_values()) < 12


def test_alert_dedup_memory_round_trips_through_run_history():
    sheet, st = fresh()
    st.next_run_number()
    st.append_logs([["2026-11-26 10:00:00", "WARNING", "alert", "jobspy: finished with 3 error(s)"], ["2026-11-26 10:00:01", "INFO", "x", "noise"]])
    alerts = store_for(sheet).load_recent_alerts()
    assert len(alerts) == 1 and alerts[0][2] == "alert" and "jobspy" in alerts[0][3]


def test_monitoring_history_is_rebuilt_from_connector_records():
    sheet, st = fresh()
    run_pipeline(settings(), st, [StubConnector([mk("1", desc=GOOD)], name="jobspy")], today=TODAY, send_mail=False)
    rows = store_for(sheet).load_recent_stats()
    assert any(r[2] == "jobspy" and r[0] == TODAY and r[4] in ("ok", "failed", "partial") for r in rows)


# ---------------------------------------------------------------------------------------------------- registry
def test_registry_dedupes_spellings_and_understands_old_headers():
    sheet = FakeSpreadsheet({"Jobs": [S.JOBS_HEADERS], "Run History": [S.RUN_HEADERS], "Dashboard": [[]], "AI Cache": [S.CACHE_HEADERS],
                             "Company Registry": [S.REGISTRY_HEADERS, ["Flex", "MNC", "", "", "", "", "", "Verified"]]})
    st = store_for(sheet)
    n = st.add_registry_names(["Flex (India)", "Brand New Co"], "2026-11-27", {"brand new co": {"suggested": "Startup"}})
    assert n == 1
    rows = sheet.by_title("Company Registry").get_all_values()
    assert [r[0] for r in rows[1:]] == ["Flex", "Brand New Co"]


# -------------------------------------------------------------------------------------------------- dashboard
def test_dashboard_has_no_hardcoded_numbers():
    rows, lay = D.build_grid()
    values = [c for r in rows[3:] for c in r if c and not c.startswith("=")]
    assert all(not v.replace(".", "").isdigit() for v in values)
    for r in lay["values"]:
        assert all(c.startswith("=") for c in rows[r - 1][:7] if c)


@pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice not installed")
def test_dashboard_formulas_calculate_correctly_in_a_real_spreadsheet_engine(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    d = wb.active
    d.title = "Dashboard"
    rows, lay = D.build_grid()
    for i, r in enumerate(rows, 1):
        for j, v in enumerate(r, 1):
            if v:
                d.cell(i, j).value = v.replace("MAXIFS(", "_xlfn.MAXIFS(")
    jw = wb.create_sheet("Jobs")
    jw.append(S.JOBS_HEADERS)
    H = {h: i for i, h in enumerate(S.JOBS_HEADERS)}

    def job(i, cat, status="Active", app="New", score=70):
        r = [""] * len(S.JOBS_HEADERS)
        r[H["Job ID"]], r[H["Eligibility Category"]], r[H["Job Status"]], r[H["Application Status"]], r[H["Match Score"]] = f"id{i}", cat, status, app, score
        jw.append(r)
    job(1, "Strong Matches", score=90); job(2, "Strong Matches", app="Applied"); job(3, "Possible Matches"); job(4, "Excluded")
    job(5, "Experience Verification Required"); job(6, "Company Verification Required", status="Closed"); job(7, "Paid Internships", app="Saved")
    rw = wb.create_sheet("Run History")
    rw.append(S.RUN_HEADERS)
    R = {h: i for i, h in enumerate(S.RUN_HEADERS)}

    def run(n, typ, src, **kw):
        r = [""] * len(S.RUN_HEADERS)
        r[0], r[1], r[R["Source"]], r[R["Key"]] = n, typ, src, f"{n}|{'Run' if typ == 'Run' else src}"
        for k, v in kw.items():
            r[R[k]] = v
        rw.append(r)
    run(1, "Run", "", **{"Run Date": "2026-11-25", "Run Status": "Success", "Jobs Fetched": 500, "New Jobs": 400, "Completion Time (UTC)": "2026-11-25 10:00:00", "Email Status": "sent"})
    run(2, "Run", "", **{"Run Date": "2026-11-26", "Run Status": "Partial", "Jobs Fetched": 1017, "Unique Jobs": 900, "New Jobs": 597, "Updated Jobs": 12,
                         "Email Status": "sent", "Apify Spend (USD)": 0.0039, "Completion Time (UTC)": "2026-11-26 16:29:00"})
    run(2, "Connector", "jobspy", **{"Run Status": "Partial", "Jobs Fetched": 682, "Errors": 3, "Error Summary": "linkedin 429"})
    run(2, "Source", "jobspy:linkedin", **{"Errors": 3})                       # a sub-source must NOT be double counted in "errors"
    run(2, "Alert", "alert:x")
    src = tmp_path / "t.xlsx"
    wb.save(src)
    subprocess.run(["soffice", "--headless", "--convert-to", "xlsx:Calc MS Excel 2007 XML", "--outdir", str(tmp_path / "out"), str(src)],
                   check=True, capture_output=True, timeout=180)
    out = openpyxl.load_workbook(tmp_path / "out" / "t.xlsx", data_only=True)["Dashboard"]
    v = lambda r, c: out.cell(r, c).value
    assert v(1, 8) == 2                                                                  # latest run
    assert [v(lay["values"][0], c) for c in range(1, 8)] == [1017, 900, 597, 12, 7, 6, 1]
    ev = lay["elig_values"]
    assert [v(ev, c) for c in range(1, 9)] == [2, 1, 1, 1, 0, 0, 0, 0]                    # Active only: the Closed company-verify job is not counted
    assert v(ev + 2, 1) == 1 and v(ev + 2, 2) == 1                                        # needs verification, rejected
    av = lay["app_values"]
    assert [v(av, c) for c in range(1, 8)] == [5, 1, 1, 0, 0, 0, 0]                       # New, Saved, Applied, ...
    health = lay["values"][-1]
    assert v(health, 1) == "2026-11-26" and v(health, 2) == "Partial" and v(health, 4) == "sent" and v(health, 6) == 3 and v(health, 7) == 1
    first, last = lay["tables"]["sources"]
    assert v(first, 1) == "JobSpy" and v(first, 2) == "Partial" and v(first, 3) == 682 and v(first, 4) == 3
    assert v(first + 1, 2) == "not run"
    ra, rb = lay["tables"]["runs"]
    assert (v(rb, 1), v(rb, 2), v(rb, 4)) == (2, "2026-11-26", 1017) and (v(rb - 1, 1), v(rb - 1, 4)) == (1, 500)
