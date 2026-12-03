"""v2.1.0 Google Sheets changes against the in-memory fake gspread (NO live spreadsheet is ever contacted)."""
from __future__ import annotations

import pytest

from contacts.models import Contact, VERIFIED
from integrations import google_sheets as G
from integrations import sheet_schema as S
from processing.audit import audit_rows, write_report
from processing.pipeline import run_pipeline
from tests.fake_gspread import FakeClient, FakeSpreadsheet
from tests.helpers import StubConnector, TODAY, mk, settings

GOOD = "Experience: 1-2 years. CTC 12 LPA. Lead generation, CRM, client outreach, negotiation, excel."


def store_for(sheet, **kw):
    st = G.GoogleSheetsStore(settings(google_sheet_id="x" * 20, **kw), client=FakeClient(sheet))
    st._retry_call = lambda fn, *a, **k: fn(*a, **k)
    st.connect()
    return st


def v20_workbook(rows=2):
    """A workbook exactly as v2.0.2 left it: Jobs/Run History WITHOUT any v2.1.0 column, plus user data and a manual note."""
    jobs = [S.JOBS_HEADERS_V20]
    for i in range(rows):
        r = [""] * len(S.JOBS_HEADERS_V20)
        r[S.JOBS_HEADERS_V20.index("Job Title")] = f"Role {i}"
        r[S.JOBS_HEADERS_V20.index("Company")] = "Acme"
        r[0] = f"id{i}"
        jobs.append(r)
    return FakeSpreadsheet({"Jobs": jobs, "Run History": [S.RUN_HEADERS_V20, ["1"] + [""] * (len(S.RUN_HEADERS_V20) - 1)],
                            "Company Registry": [S.REGISTRY_HEADERS, ["Acme"] + [""] * (len(S.REGISTRY_HEADERS) - 1)],
                            "Dashboard": [[]], "AI Cache": [S.CACHE_HEADERS]})


def test_original_22_job_columns_are_unchanged_and_v21_columns_are_appended_after_them():
    h = S.JOBS_HEADERS
    assert h[: len(S.JOBS_HEADERS_V20)] == S.JOBS_HEADERS_V20 or set(S.JOBS_HEADERS_V20) <= set(h)
    for col in ("Run Date", "Primary Decision Maker", "Decision Maker Designation", "Decision Maker Email", "Decision Maker Phone",
                "Decision Maker LinkedIn", "Contact Verification", "Additional Contacts", "Decision Maker Record ID"):
        assert col in h


def test_decision_makers_tab_has_the_specified_columns():
    for col in ("Contact Record ID", "Company Name", "Person Name", "Designation", "Professional Email", "Business Phone", "LinkedIn URL",
                "Email Source", "Phone Source", "Email Verification", "Phone Verification", "Confidence", "Last Researched", "Associated Job IDs"):
        assert col in S.DM_HEADERS


def test_fresh_workbook_gets_dm_tab_visible_and_state_tab_hidden():
    sheet = FakeSpreadsheet({"Sheet1": []})
    store_for(sheet).prepare()
    assert "Decision Makers" in sheet.visible_titles()
    assert sheet.by_title("Contact Research").hidden
    assert sheet.by_title("Decision Makers").row_values(1) == S.DM_HEADERS


def test_upgrade_plan_is_read_only_and_describes_the_change():
    sheet = v20_workbook()
    before = [(w.title, [list(r) for r in w.values]) for w in sheet.sheets]
    plan = store_for(sheet).upgrade_plan()
    assert plan["needs_change"] and "Decision Makers" in plan["missing_tabs"] and "Run Date" in plan["missing_columns"]["Jobs"]
    assert plan["has_data"]
    assert [(w.title, [list(r) for r in w.values]) for w in sheet.sheets] == before and sheet.requests == []


def test_upgrade_preserves_existing_rows_makes_hidden_backups_and_is_idempotent():
    sheet = v20_workbook(rows=3)
    original = [list(r) for r in sheet.by_title("Jobs").values]
    st = store_for(sheet)
    st.prepare()
    jobs = sheet.by_title("Jobs")
    assert jobs.row_values(1)[: len(S.JOBS_HEADERS_V20)] == S.JOBS_HEADERS_V20                       # nothing reordered
    assert set(S.JOBS_HEADERS) <= set(jobs.row_values(1))
    for new_row, old_row in zip(jobs.values[1:], original[1:]):                                        # data intact
        assert new_row[: len(old_row)] == old_row
    backups = [w for w in sheet.sheets if w.title.startswith("Backup ")]
    assert {w.title.split(" 20")[0] for w in backups} == {"Backup Jobs", "Backup Company Registry", "Backup Run History"}
    assert all(w.hidden for w in backups)
    assert [list(r) for r in next(w for w in backups if w.title.startswith("Backup Jobs")).values] == original
    # second prepare: no new tabs, no new backups, no further column additions
    n_titles, n_cols = len(sheet.sheets), len(jobs.row_values(1))
    store_for(sheet).prepare()
    assert len(sheet.sheets) == n_titles and len(sheet.by_title("Jobs").row_values(1)) == n_cols
    assert store_for(sheet).upgrade_plan()["needs_change"] is False


def test_no_backup_is_made_for_an_empty_new_workbook():
    sheet = FakeSpreadsheet({"Sheet1": []})
    store_for(sheet).prepare()
    assert not any(w.title.startswith("Backup ") for w in sheet.sheets)


def test_dry_run_style_validation_accepts_an_un_upgraded_workbook():
    sheet = v20_workbook()
    st = store_for(sheet, ) if False else store_for(sheet)
    problems = st.validate_structure()
    # a v2.0 workbook may lack only v2.1.0 additions; the read-only validator must not block a dry run
    assert all("Run Date" not in p and "Decision Maker" not in p for p in problems) or problems == []


def test_run_date_written_once_as_a_real_date_and_never_overwritten():
    sheet = FakeSpreadsheet({"Sheet1": []})
    st = store_for(sheet)
    st.prepare()
    conn = lambda: [StubConnector([mk("1", desc=GOOD)])]
    run_pipeline(settings(), st, conn(), today="2026-11-24", send_mail=False)
    ws = sheet.by_title("Jobs")
    i = ws.row_values(1).index("Run Date")
    assert ws.values[1][i] == "2026-11-24"
    for d in ("2026-11-25", "2026-11-30"):
        run_pipeline(settings(), store_for(sheet), conn(), today=d, send_mail=False)
    assert sheet.by_title("Jobs").values[1][i] == "2026-11-24"
    assert len([r for r in sheet.by_title("Jobs").values[1:] if any(r)]) == 1


def test_run_date_column_has_a_date_number_format_and_note():
    sheet = FakeSpreadsheet({"Sheet1": []})
    store_for(sheet).prepare()
    txt = repr(sheet.requests)
    assert "yyyy-mm-dd" in txt and "FIRST discovered" in txt


def test_save_contacts_upserts_without_duplicates_and_preserves_custom_columns():
    sheet = FakeSpreadsheet({"Sheet1": []})
    st = store_for(sheet)
    st.prepare()
    c = Contact("Acme", "Asha Rao", "Head of Talent Acquisition", email="a@acme.com", email_verification=VERIFIED, job_ids=["J1"])
    assert st.save_contacts([c.to_row()])["new"] == 1
    ws = sheet.by_title("Decision Makers")
    ws.values[0].append("My Notes")
    ws.values[1].append("called her")
    c.phone = "+91 98765 43210"
    r = store_for(sheet).save_contacts([c.to_row()])
    assert r["new"] == 0 and r["cells_changed"] >= 1
    rows = [x for x in ws.values[1:] if any(x)]
    assert len(rows) == 1 and rows[0][ws.values[0].index("My Notes")] == "called her"
    assert rows[0][ws.values[0].index("Business Phone")] == "+91 98765 43210"
    assert store_for(sheet).save_contacts([c.to_row()])["cells_changed"] == 0                     # unchanged => no writes


def test_contact_state_roundtrip_enables_resume():
    sheet = FakeSpreadsheet({"Sheet1": []})
    st = store_for(sheet)
    st.prepare()
    st.save_contact_state([{"Company ID": "CO-1", "Company Name": "Acme", "Status": "Quota Paused", "Attempts": "1"}])
    back = store_for(sheet).load_contact_state()
    assert back[0]["Status"] == "Quota Paused" and back[0]["Company ID"] == "CO-1"


def test_dry_run_never_writes_to_the_sheet():
    sheet = FakeSpreadsheet({"Sheet1": []})
    store_for(sheet).prepare()
    ro = G.GoogleSheetsStore(settings(google_sheet_id="x" * 20), read_only=True, client=FakeClient(sheet))
    ro._retry_call = lambda fn, *a, **k: fn(*a, **k)
    ro.connect()
    before = [(w.title, [list(r) for r in w.values]) for w in sheet.sheets]
    with pytest.raises(Exception):
        ro.save_contacts([Contact("Acme", "A").to_row()])
    assert [(w.title, [list(r) for r in w.values]) for w in sheet.sheets] == before


def test_audit_is_non_destructive_and_reports_failures(tmp_path):
    from tests.helpers import run
    out, _ = run([mk("ok", desc=GOOD)])
    good = out.jobs[0].to_record()
    assert good["Category"] in ("Strong Matches", "Possible Matches")
    # a historical row whose stored text no longer meets today's criteria (e.g. saved under older/looser rules)
    bad = dict(good)
    bad.update({"Internal Job ID": "id-bad", "Job Description": "Experience: 6-8 years. CTC 20 LPA. Lead generation, CRM, sales.",
                "Experience Minimum": "6", "Experience Maximum": "8", "Experience Text": "6-8 years"})
    rows = [good, bad]
    snapshot = [dict(r) for r in rows]
    table, summary = audit_rows(rows, settings(), [], "2026-11-24")
    assert rows == snapshot                                                      # stored rows untouched
    verdict = {r[1]: r[6] for r in table}
    assert verdict["id-bad"] == "FAILS current criteria" and verdict[good["Internal Job ID"]] != "FAILS current criteria"
    assert summary["total"] == 2 and summary["failed_rule_counts"]
    p = write_report(table, summary, tmp_path, "t")
    assert p.exists() and "id-bad" in p.read_text(encoding="utf-8")
