"""Migration from the legacy 16-tab workbook: preview, backup, confirmation, merge by stable Job ID, preservation, idempotence, validation."""
import csv
import json
from pathlib import Path

import pytest

from core.models import MASTER_COLUMNS, Job
from integrations import filter_views as FV
from integrations import google_sheets as G
from integrations import sheet_schema as S
from integrations.migration import CONFIRM_WORD, Migrator, build_plan, seed_suggestion_updates
from tests.fake_gspread import FakeClient, FakeSpreadsheet
from tests.helpers import settings

NEW_COLS = {"Applied Date", "Follow-up Date", "Verification Tags"}
LEGACY_MASTER = [c for c in MASTER_COLUMNS if c not in NEW_COLS]          # the 70-column All Jobs of the old workbook


def jrec(i, cat="Experience Verification Required", app="New", notes="", status="Active", title=None, company="Acme"):
    j = Job(internal_id=i, title=title or f"Role {i}", company=company, category=cat, application_status=app, notes=notes, job_status=status,
            source="stub", location="Pune, India", match_score=70)
    rec = j.to_record()
    return [rec[c] for c in LEGACY_MASTER]


def view_row(rec):
    d = dict(zip(LEGACY_MASTER, rec))
    return [d.get(c, "") for c in S.VIEW_COLUMNS]


def legacy_workbook(extra_view_only=False, dup=False, no_id=False) -> dict[str, list[list[str]]]:
    a, b, c, d = jrec("aaa", app="Applied", notes="spoke to HR"), jrec("bbb", cat="Excluded"), jrec("ccc", cat="Company Verification Required"), jrec("ddd")
    allj = [a, b, c, d]
    if dup:
        allj.append(jrec("aaa", notes=""))
    if no_id:
        allj.append(jrec("", title="Orphan"))
    tabs = {"All Jobs": [LEGACY_MASTER, *allj],
            "New Today": [S.VIEW_COLUMNS, view_row(c), view_row(d)],
            "Company Verification Required": [S.VIEW_COLUMNS, view_row(c)],
            "Experience Verification Required": [S.VIEW_COLUMNS, view_row(d)],
            "Rejected and Closed": [S.VIEW_COLUMNS, view_row(b)],
            "Applied": [S.VIEW_COLUMNS, view_row(a)],
            "Strong Matches": [S.VIEW_COLUMNS], "Possible Matches": [S.VIEW_COLUMNS], "Paid Internships": [S.VIEW_COLUMNS],
            "Salary Undisclosed": [S.VIEW_COLUMNS], "Salary Verification Required": [S.VIEW_COLUMNS], "Location Verification Required": [S.VIEW_COLUMNS],
            "Source Statistics": [S.STATS_HEADERS,
                                 ["2026-11-26", "16:29:00", "jobspy", "indeed, linkedin", "partial", "682", "461", "0", "0", "30", "0.0000", "300", "3", "x"],
                                 ["2026-11-26", "16:29:00", "apify", "linkedin, naukri", "ok", "172", "137", "0", "0", "4", "0.0039", "90", "0", "y"],
                                 ["2026-11-26", "16:40:00", "AI", "summary", "ok", "0", "0", "0", "0", "40", "0", "0", "0", "calls=40"]],
            "System Logs": [S.LOG_HEADERS, ["2026-11-26 16:30:00", "WARNING", "alert", "jobspy: finished with 3 error(s)"], ["2026-11-26 16:30:01", "INFO", "x", "noise"]],
            "Company Registry": [S.REGISTRY_HEADERS,
                                 ["Flex", "MNC", "", "", "https://flex.com/about", "Ravi", "checked", "2026-11-20", "Verified"],
                                 ["Flex Ltd", "", "", "", "", "", "dup spelling", "", ""],
                                 ["Deloitte", "", "", "", "", "", "", "", "Unverified"],
                                 ["Tiny Co", "Startup", "2023", "12", "https://tiny.co", "", "", "2026-11-21", "Verified"]],
            "AI Cache": [S.CACHE_HEADERS, ["k1", "function", "{}", "2026-11-20", "2026-12-20"]]}
    if extra_view_only:
        tabs["Salary Undisclosed"].append(view_row(jrec("eee", cat="Salary Undisclosed", app="Saved")))
    return tabs


def make(tabs):
    sheet = FakeSpreadsheet(tabs)
    st = G.GoogleSheetsStore(settings(google_sheet_id="x" * 20), client=FakeClient(sheet))
    st._retry_call = lambda fn, *a, **k: fn(*a, **k)
    st.connect()
    return sheet, st


def snapshot(sheet):
    return {w.title: [list(r) for r in w.values] for w in sheet.sheets}


# ----------------------------------------------------------------------------------------------- plan (pure)
def test_plan_counts_and_unique_jobs():
    plan = build_plan(legacy_workbook(), "2026-11-27")
    assert set(plan.jobs) == {"aaa", "bbb", "ccc", "ddd"} and plan.counts["All Jobs"] == 4
    assert plan.stats["from_views_only"] == 0 and not plan.conflicts


def test_job_only_in_a_view_tab_is_recovered_with_its_status():
    plan = build_plan(legacy_workbook(extra_view_only=True), "2026-11-27")
    assert "eee" in plan.jobs and plan.jobs["eee"]["Application Status"] == "Saved" and plan.stats["from_views_only"] == 1
    assert any("eee" in w for w in plan.warnings)


def test_duplicate_rows_are_merged_without_losing_manual_data():
    plan = build_plan(legacy_workbook(dup=True), "2026-11-27")
    assert plan.stats["duplicate_rows"] == 1 and plan.jobs["aaa"]["Application Status"] == "Applied" and plan.jobs["aaa"]["Notes"] == "spoke to HR"


def test_rows_without_an_id_are_reported_not_silently_lost():
    plan = build_plan(legacy_workbook(no_id=True), "2026-11-27")
    assert plan.stats["no_id_rows"] == 1 and any("Orphan" in w for w in plan.warnings)


def test_view_tab_status_is_adopted_when_the_master_is_still_default_and_conflicts_are_reported():
    t = legacy_workbook()
    t["Applied"] = [S.VIEW_COLUMNS, view_row(jrec("ddd", app="Interview")), view_row(jrec("aaa", app="Offer"))]
    plan = build_plan(t, "2026-11-27")
    assert plan.jobs["ddd"]["Application Status"] == "Interview"
    assert plan.jobs["aaa"]["Application Status"] == "Applied" and any("aaa" in c for c in plan.conflicts)      # master wins, conflict listed


def test_registry_is_merged_by_normalised_name_and_keeps_every_field():
    plan = build_plan(legacy_workbook(), "2026-11-27")
    by = {r["Company Name"]: r for r in plan.registry}
    assert len(plan.registry) == 3 and "Flex Ltd" not in by and not plan.blocking
    assert "also listed as: Flex Ltd" in by["Flex"]["Notes"]
    assert by["Flex"]["Classification"] == "MNC" and by["Flex"]["Evidence URL"] == "https://flex.com/about" and "dup spelling" in by["Flex"]["Notes"]
    assert by["Tiny Co"]["Founding Year"] == "2023" and by["Tiny Co"]["Employee Count"] == "12" and by["Tiny Co"]["Verification Status"] == "Verified"
    assert by["Flex"]["Normalised Company Name"] == "flex"


def test_seed_suggestion_is_added_but_never_as_a_classification():
    plan = build_plan(legacy_workbook(), "2026-11-27")
    d = next(r for r in plan.registry if r["Company Name"] == "Deloitte")
    assert d["Suggested Classification"] and d["Classification"] == "" and d["Verification Status"] == "Unverified"


def test_run_history_is_built_from_source_statistics_and_alerts():
    plan = build_plan(legacy_workbook(), "2026-11-27")
    h = S.RUN_HEADERS
    types = [r[h.index("Record Type")] for r in plan.run_rows]
    assert types[0] == "Run" and types.count("Run") == 1 and types.count("Alert") == 1 and types.count("Connector") == 3
    run = dict(zip(h, plan.run_rows[0]))
    assert run["Jobs Fetched"] == "854" and run["New Jobs"] == "598" and run["Run ID"].startswith("legacy-")


# ----------------------------------------------------------------------------------------------- applying
def test_preview_changes_nothing():
    sheet, st = make(legacy_workbook())
    before = snapshot(sheet)
    reqs = len(sheet.requests)
    plan, _ = Migrator(st).preview("2026-11-27")
    assert plan.jobs and snapshot(sheet) == before and len(sheet.requests) == reqs


def test_apply_without_the_confirmation_word_is_refused(tmp_path):
    sheet, st = make(legacy_workbook())
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    before = snapshot(sheet)
    for bad in ("", "yes", "migrate"):
        with pytest.raises(PermissionError):
            m.apply(plan, values, bad)
    assert snapshot(sheet) == before and list(tmp_path.iterdir()) == []


def test_full_migration_end_to_end(tmp_path):
    tabs = legacy_workbook(extra_view_only=True, dup=True)
    sheet, st = make(tabs)
    legacy_before = {t: [list(r) for r in v] for t, v in snapshot(sheet).items() if t in S.LEGACY_TABS}
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    assert m.apply(plan, values, CONFIRM_WORD) == []                                    # validation found no problem
    visible = sorted(w.title for w in sheet.sheets if not w.hidden)
    assert visible == sorted(S.VISIBLE_TABS)                                            # exactly four visible tabs
    assert sheet.by_title("AI Cache").hidden and all(sheet.by_title(t).hidden for t in S.LEGACY_TABS if t in snapshot(sheet))
    # nothing deleted, legacy tab contents byte-for-byte unchanged
    assert {t: v for t, v in snapshot(sheet).items() if t in S.LEGACY_TABS} == legacy_before
    jobs = G.GoogleSheetsStore  # noqa: F841
    ws = sheet.by_title("Jobs")
    h = ws.row_values(1)
    rows = {r[h.index("Job ID")]: dict(zip(h, r)) for r in ws.get_all_values()[1:]}
    assert set(rows) == {"aaa", "bbb", "ccc", "ddd", "eee"}
    assert rows["aaa"]["Application Status"] == "Applied" and rows["aaa"]["Personal Notes"] == "spoke to HR"
    assert rows["eee"]["Application Status"] == "Saved"
    reg = sheet.by_title("Company Registry").get_all_values()
    assert reg[0] == S.NEW_REGISTRY_HEADERS and len(reg) == 4
    assert sheet.by_title("AI Cache").get_all_values()[1][0] == "k1"                     # cache preserved
    assert any(r[1] == "Run" for r in sheet.by_title("Run History").get_all_values()[1:])
    assert len(sheet.filter_views[sheet.by_title("Jobs").id]) == len(FV.view_formulas())


def test_backup_is_written_first_with_checksums(tmp_path):
    sheet, st = make(legacy_workbook())
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    m.apply(plan, values, CONFIRM_WORD)
    folder = next(d for d in tmp_path.iterdir() if d.name.startswith("sheet-backup-"))
    man = json.loads((folder / "manifest.json").read_text())
    assert man["All Jobs"]["rows_including_header"] == 5 and len(man["All Jobs"]["sha256"]) == 64
    assert len(man) == len(values)
    with (folder / "All Jobs.csv").open(encoding="utf-8") as f:
        assert len(list(csv.reader(f))) == 5


def test_if_the_backup_cannot_be_written_nothing_is_changed(tmp_path):
    sheet, st = make(legacy_workbook())
    blocker = tmp_path / "file"
    blocker.write_text("x")
    m = Migrator(st, blocker)                                                           # a FILE where a folder is needed
    plan, values = m.preview("2026-11-27")
    before = snapshot(sheet)
    with pytest.raises(Exception):
        m.apply(plan, values, CONFIRM_WORD)
    assert snapshot(sheet) == before and not any(w.hidden for w in sheet.sheets)


def test_running_the_migration_twice_is_idempotent(tmp_path):
    sheet, st = make(legacy_workbook(dup=True))
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    assert m.apply(plan, values, CONFIRM_WORD) == []
    first = {t: [list(r) for r in v] for t, v in snapshot(sheet).items()}
    st2 = G.GoogleSheetsStore(settings(google_sheet_id="x" * 20), client=FakeClient(sheet))
    st2._retry_call = lambda fn, *a, **k: fn(*a, **k)
    st2.connect()
    m2 = Migrator(st2, tmp_path)
    plan2, values2 = m2.preview("2026-11-27")
    assert plan2.jobs_to_add == [] and plan2.run_rows == [] and not plan2.registry_changed
    assert m2.apply(plan2, values2, CONFIRM_WORD) == []
    second = snapshot(sheet)
    for t in ("Jobs", "Company Registry", "Run History", "AI Cache"):
        assert second[t] == first[t], t
    assert len(sheet.filter_views[sheet.by_title("Jobs").id]) == len(FV.view_formulas())


def test_rerun_adopts_a_status_you_set_in_a_legacy_tab_but_never_overwrites_the_new_jobs_tab(tmp_path):
    sheet, st = make(legacy_workbook())
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    m.apply(plan, values, CONFIRM_WORD)
    ws = sheet.by_title("Jobs")
    h = ws.row_values(1)
    ids = ws.col_values(1)
    row = ids.index("ddd")
    ws.values[row][h.index("Application Status")] = "Saved"                              # you worked in the NEW tab afterwards
    ws.values[row][h.index("Personal Notes")] = "my new note"
    st2 = G.GoogleSheetsStore(settings(google_sheet_id="x" * 20), client=FakeClient(sheet))
    st2._retry_call = lambda fn, *a, **k: fn(*a, **k)
    st2.connect()
    m2 = Migrator(st2, tmp_path)
    p2, v2 = m2.preview("2026-11-27")
    m2.apply(p2, v2, CONFIRM_WORD)
    r = dict(zip(h, sheet.by_title("Jobs").values[row]))
    assert r["Application Status"] == "Saved" and r["Personal Notes"] == "my new note"


def test_validation_detects_a_lost_job():
    plan = build_plan(legacy_workbook(), "2026-11-27")
    from integrations.migration import validate
    rows = [S.JOBS_HEADERS] + [[plan.jobs[i].get(S.canonical(c), "") for c in S.JOBS_HEADERS] for i in list(plan.jobs)[:-1]]
    probs = validate(plan, rows, [S.NEW_REGISTRY_HEADERS], [S.RUN_HEADERS])
    assert any("missing from Jobs" in p for p in probs)


def test_nothing_to_migrate_is_explained():
    sheet, st = make({"Sheet1": []})
    with pytest.raises(RuntimeError, match="nothing to migrate"):
        Migrator(st).preview("2026-11-27")


def test_seed_suggestions_command_fills_only_empty_cells():
    rows = [S.NEW_REGISTRY_HEADERS, ["Deloitte", "deloitte", "", "", "", "", "Unverified", "", "", "", ""],
            ["Deloitte2", "", "MNC", "", "", "", "Verified", "", "", "", ""], ["Unknown Xyz", "", "", "", "", "", "", "", "", "", ""]]
    ups = seed_suggestion_updates(rows)
    assert len(ups) == 1 and ups[0][0] == 2 and ups[0][2]


# ====================================================================================== registry safety patch (v2.0.1)
from integrations.migration import MigrationBlocked  # noqa: E402

REG_HDR = S.REGISTRY_HEADERS          # legacy: Company, Classification, Founded Year, Employee Count, Evidence / Source URL, Verified By, Notes, Last Updated, Verification Status


def reg_wb(rows, header=None):
    t = legacy_workbook()
    t["Company Registry"] = [header or REG_HDR, *rows]
    return t


def only_blocking(plan):
    return " || ".join(plan.blocking)


@pytest.mark.parametrize("col,a,b", [
    ("Classification", "MNC", "Startup"), ("Founded Year", "2010", "2015"), ("Employee Count", "500", "50"),
    ("Evidence / Source URL", "https://a.example/x", "https://b.example/y"), ("Verified By", "Ravi", "Asha"),
    ("Verification Status", "Verified", "Unverified")])
def test_conflicting_values_between_name_variants_block_the_migration(col, a, b):
    base = ["Flex", "", "", "", "", "", "", "", ""]
    dup = ["Flex Ltd", "", "", "", "", "", "", "", ""]
    i = REG_HDR.index(col)
    base[i], dup[i] = a, b
    plan = build_plan(reg_wb([base, dup]), "2026-11-27")
    msg = only_blocking(plan)
    assert plan.blocking and S.REGISTRY_HEADERS and a in msg and b in msg
    assert {"Founded Year": "Founding Year", "Evidence / Source URL": "Evidence URL"}.get(col, col) in msg and "Flex" in msg and "rows 2, 3" in msg


def test_a_blocked_plan_changes_nothing_and_writes_no_backup(tmp_path):
    base = ["Flex", "MNC", "", "", "", "", "", "", ""]
    dup = ["FLEX (India)", "Startup", "", "", "", "", "", "", ""]
    sheet, st = make(reg_wb([base, dup]))
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    before = snapshot(sheet)
    assert plan.blocking and "BLOCKING" in "\n".join(plan.summary())
    with pytest.raises(MigrationBlocked) as exc:
        m.apply(plan, values, CONFIRM_WORD)                       # even with the right confirmation word
    assert exc.value.problems == plan.blocking
    assert snapshot(sheet) == before and list(tmp_path.iterdir()) == [] and not any(w.hidden for w in sheet.sheets)


def test_the_first_row_is_never_silently_chosen():
    plan = build_plan(reg_wb([["Flex", "MNC", "", "", "", "", "", "", ""], ["Flex Ltd", "Startup", "", "", "", "", "", "", ""]]), "2026-11-27")
    assert any("'Classification' conflicts" in b and "MNC" in b and "Startup" in b for b in plan.blocking)


def test_identical_or_complementary_duplicates_merge_without_loss_or_block():
    rows = [["Flex", "MNC", "", "", "https://flex.com", "", "first", "2026-11-01", ""],
            ["flex ltd", "mnc", "1990", "20000", "", "Ravi", "second", "2026-11-20", "Verified"]]
    plan = build_plan(reg_wb(rows), "2026-11-27")
    assert not plan.blocking and len(plan.registry) == 1
    r = plan.registry[0]
    assert (r["Classification"], r["Founding Year"], r["Employee Count"], r["Evidence URL"], r["Verified By"], r["Verification Status"]) == \
        ("MNC", "1990", "20000", "https://flex.com", "Ravi", "Verified")
    assert "first" in r["Notes"] and "second" in r["Notes"] and "also listed as: flex ltd" in r["Notes"]
    assert r["Last Updated"] == "2026-11-20" and "earlier Last Updated: 2026-11-01" in r["Notes"]       # later date kept, earlier preserved


def test_three_way_duplicates_report_every_conflicting_pair():
    rows = [["Flex", "MNC", "", "", "", "", "", "", ""], ["Flex Ltd", "", "2010", "", "", "", "", "", ""], ["Flex India", "", "2012", "", "", "", "", "", ""]]
    plan = build_plan(reg_wb(rows), "2026-11-27")
    assert len(plan.blocking) == 1 and "rows 2, 3, 4" in plan.blocking[0] and "'2010'" in plan.blocking[0] and "'2012'" in plan.blocking[0]


def test_a_row_with_data_but_no_usable_name_blocks_instead_of_vanishing():
    plan = build_plan(reg_wb([["", "MNC", "1999", "", "", "", "important", "", "Verified"], ["Ltd", "Startup", "", "", "", "", "", "", ""]]), "2026-11-27")
    assert len(plan.blocking) == 2 and all("no usable company name" in b for b in plan.blocking) and "row 2" in plan.blocking[0]


def test_resolving_the_conflict_in_the_sheet_unblocks_the_migration(tmp_path):
    sheet, st = make(reg_wb([["Flex", "MNC", "", "", "", "", "", "", ""], ["Flex Ltd", "Startup", "", "", "", "", "", "", ""]]))
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    assert plan.blocking
    sheet.by_title("Company Registry").values[2][1] = "MNC"            # you fix the row in the sheet
    plan, values = m.preview("2026-11-27")
    assert not plan.blocking and m.apply(plan, values, CONFIRM_WORD) == []


CUSTOM = REG_HDR + ["Sector", "My Priority"]


def test_custom_registry_columns_are_preserved_in_the_new_registry(tmp_path):
    rows = [["Flex", "MNC", "", "", "", "", "", "", "Verified", "Electronics", "high"],
            ["Tiny Co", "Startup", "2023", "12", "https://tiny.co", "", "", "2026-11-21", "Verified", "", "low"]]
    sheet, st = make(reg_wb(rows, CUSTOM))
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    assert not plan.blocking and plan.registry_columns == S.NEW_REGISTRY_HEADERS + ["Sector", "My Priority"] and plan.registry_changed
    assert "Sector, My Priority" in "\n".join(plan.summary())
    assert m.apply(plan, values, CONFIRM_WORD) == []
    reg = sheet.by_title("Company Registry").get_all_values()
    h = reg[0]
    assert h == S.NEW_REGISTRY_HEADERS + ["Sector", "My Priority"]
    got = {r[h.index("Company Name")]: r for r in reg[1:]}
    assert got["Flex"][h.index("Sector")] == "Electronics" and got["Flex"][h.index("My Priority")] == "high" and got["Tiny Co"][h.index("My Priority")] == "low"
    # the daily program still works with the extra columns (and does not touch them)
    st2 = G.GoogleSheetsStore(settings(google_sheet_id="x" * 20), client=FakeClient(sheet))
    st2._retry_call = lambda fn, *a, **k: fn(*a, **k)
    st2.connect()
    assert st2.add_registry_names(["Brand New Ltd"], "2026-11-27") == 1
    reg = sheet.by_title("Company Registry").get_all_values()
    assert reg[0][-2:] == ["Sector", "My Priority"] and reg[1][h.index("Sector")] == "Electronics" and reg[-1][0] == "Brand New Ltd"


def test_custom_columns_migration_is_idempotent(tmp_path):
    sheet, st = make(reg_wb([["Flex", "MNC", "", "", "", "", "", "", "Verified", "Electronics", "high"]], CUSTOM))
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    m.apply(plan, values, CONFIRM_WORD)
    first = snapshot(sheet)["Company Registry"]
    st2 = G.GoogleSheetsStore(settings(google_sheet_id="x" * 20), client=FakeClient(sheet))
    st2._retry_call = lambda fn, *a, **k: fn(*a, **k)
    st2.connect()
    plan2, values2 = Migrator(st2, tmp_path).preview("2026-11-27")
    assert not plan2.registry_changed and not plan2.blocking
    Migrator(st2, tmp_path).apply(plan2, values2, CONFIRM_WORD)
    assert snapshot(sheet)["Company Registry"] == first


def test_conflicting_custom_column_values_also_block():
    rows = [["Flex", "", "", "", "", "", "", "", "", "Electronics", ""], ["Flex Ltd", "", "", "", "", "", "", "", "", "Software", ""]]
    plan = build_plan(reg_wb(rows, CUSTOM), "2026-11-27")
    assert len(plan.blocking) == 1 and "'Sector' conflicts" in plan.blocking[0]


def test_duplicate_column_headers_and_headerless_data_block():
    plan = build_plan(reg_wb([["Flex", "MNC", "", "", "", "", "", "", "", "x"]], REG_HDR + ["Company Name"]), "2026-11-27")
    assert any("'Company Name' twice" in b for b in plan.blocking)
    plan = build_plan(reg_wb([["Flex", "MNC", "", "", "", "", "", "", "", "stray note"]], REG_HDR + [""]), "2026-11-27")
    assert any("without a header" in b and "row 2" in b for b in plan.blocking)


def test_validation_detects_a_registry_value_lost_after_writing():
    from integrations.migration import validate
    plan = build_plan(reg_wb([["Flex", "MNC", "1990", "", "", "", "", "", "Verified", "Electronics", ""]], CUSTOM), "2026-11-27")
    cols = plan.registry_columns
    good = [cols, [plan.registry[0].get(c, "") for c in cols]]
    jobs = [S.JOBS_HEADERS] + [[plan.jobs[i].get(S.canonical(c), "") for c in S.JOBS_HEADERS] for i in plan.jobs]
    runs = [S.RUN_HEADERS] + plan.run_rows
    assert validate(plan, jobs, good, runs) == []
    bad = [cols, [("" if c == "Sector" else plan.registry[0].get(c, "")) for c in cols]]
    assert any("registry row" in p for p in validate(plan, jobs, bad, runs))


def test_no_populated_registry_value_is_silently_discarded_on_a_realistic_registry(tmp_path):
    """Every populated cell of every legacy registry row must be found in the new registry (or the plan must be blocked)."""
    rows = [["Flex", "MNC", "", "", "https://flex.com/about", "Ravi", "checked", "2026-11-20", "Verified", "Electronics", "high"],
            ["Flex Ltd", "", "1990", "", "", "", "dup", "", "", "", ""], ["Tiny Co", "Startup", "2023", "12", "https://tiny.co", "", "", "2026-11-21", "Verified", "", ""],
            ["Deloitte", "", "", "", "", "", "", "", "", "Consulting", "mid"]]
    t = reg_wb(rows, CUSTOM)
    sheet, st = make(t)
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    assert not plan.blocking and m.apply(plan, values, CONFIRM_WORD) == []
    new = sheet.by_title("Company Registry").get_all_values()
    h = new[0]
    alias = {"Company": "Company Name", "Founded Year": "Founding Year", "Evidence / Source URL": "Evidence URL"}
    from core.textutil import company_keys
    by = {k: dict(zip(h, r)) for r in new[1:] for k in company_keys(r[h.index("Company Name")])}
    for old in rows:
        legacy = dict(zip(CUSTOM, old))
        target = by[company_keys(legacy["Company"])[0]]
        for col, val in legacy.items():
            col = alias.get(col, col)
            if val and col != "Company Name":
                assert val in target[col] or (col == "Notes" and val in target["Notes"]), (legacy["Company"], col, val)
        if legacy["Company"] != target["Company Name"]:
            assert legacy["Company"] in target["Notes"]                   # the other spelling is kept too


def test_an_interrupted_migration_is_completed_by_running_it_again(tmp_path):
    """Jobs tab exists with only some jobs; Dashboard and Run History were never created: re-running --apply finishes the job."""
    t = legacy_workbook()
    t["Jobs"] = [S.JOBS_HEADERS]
    full = build_plan(t, "2026-11-27")
    for jid in ("aaa", "ddd"):
        t["Jobs"].append([full.jobs[jid].get(S.canonical(c), "") for c in S.JOBS_HEADERS])
    sheet, st = make(t)
    assert not st.is_legacy()                                    # this is why `check` / the daily run must not be used in this state
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    assert sorted(plan.jobs_to_add) == ["bbb", "ccc"]
    assert m.apply(plan, values, CONFIRM_WORD) == []
    ids = sheet.by_title("Jobs").col_values(1)[1:]
    assert sorted(ids) == ["aaa", "bbb", "ccc", "ddd"] and sorted(w.title for w in sheet.sheets if not w.hidden) == sorted(S.VISIBLE_TABS)


# ====================================================================================== v2.0.2: registry write atomicity / recovery
from integrations.migration import JOURNAL_NAME, RESTORE_WORD, _trim, registry_fingerprint  # noqa: E402

REALISTIC = [["Flex", "MNC", "", "", "https://flex.com/about", "Ravi", "checked", "2026-11-20", "Verified", "Electronics", "high"],
             ["Flex Ltd", "", "1990", "", "", "", "dup", "", "", "", ""],
             ["Tiny Co", "Startup", "2023", "12", "https://tiny.co", "", "", "2026-11-21", "Verified", "", "low"],
             ["Deloitte", "", "", "", "", "", "", "", "", "Consulting", "mid"]]


def fresh_store(sheet):
    st = G.GoogleSheetsStore(settings(google_sheet_id="x" * 20), client=FakeClient(sheet))
    st._retry_call = lambda fn, *a, **k: fn(*a, **k)
    st.connect()
    return st


def inject(sheet, wipe_first):
    """Make the Company Registry write fail. wipe_first=True reproduces the reviewed failure point exactly: the old values are gone
    (as after a successful clear) and the write of the new values never completes."""
    ws = sheet.by_title("Company Registry")
    real = ws.update

    def boom(range_name="A1", values=None, **kw):
        if values and len(values) > 2:                          # the big registry write
            if wipe_first:
                ws.values = []
            raise ConnectionError("connection lost during the registry write")
        return real(range_name, values, **kw)
    ws.update = boom
    return ws, real


def journal(tmp_path):
    return json.loads((tmp_path / JOURNAL_NAME).read_text(encoding="utf-8"))


def backup_folders(tmp_path):
    return sorted(d for d in tmp_path.iterdir() if d.name.startswith("sheet-backup-"))


def test_registry_is_overwritten_in_one_request_and_never_cleared(tmp_path):
    sheet, st = make(reg_wb(REALISTIC, CUSTOM))
    ws = sheet.by_title("Company Registry")
    ws.writes.clear()
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    assert m.apply(plan, values, CONFIRM_WORD) == []
    assert not any(w[0] == "clear" for w in ws.writes)                                   # no clear step exists any more
    big = [w for w in ws.writes if w[0] == "update"]
    assert len(big) == 1 and big[0][1] == "A1"                                           # exactly one write for the whole registry
    # the 4 old rows became 3 companies: the leftover old row was overwritten with blanks, not left behind with misaligned columns
    vals = ws.values
    assert len(_trim(vals)) == 4 and all(c == "" for c in vals[4])
    assert journal(tmp_path)["phase"] == "complete"


def test_a_failure_before_the_registry_write_lands_leaves_the_original_untouched_and_rerun_completes(tmp_path):
    sheet, st = make(reg_wb(REALISTIC, CUSTOM))
    original = [list(r) for r in sheet.by_title("Company Registry").values]
    ws, real = inject(sheet, wipe_first=False)
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    with pytest.raises(ConnectionError):
        m.apply(plan, values, CONFIRM_WORD)
    assert sheet.by_title("Company Registry").values == original                         # untouched
    assert journal(tmp_path)["phase"] == "registry_write_started"
    ws.update = real                                                                      # network is back
    m2 = Migrator(fresh_store(sheet), tmp_path)
    plan2, values2 = m2.preview("2026-11-27")
    assert not plan2.blocking and plan2.live_registry_rows == 4                          # recognised as the ORIGINAL registry
    assert m2.apply(plan2, values2, CONFIRM_WORD) == [] and journal(tmp_path)["phase"] == "complete"


def test_failure_immediately_after_the_registry_is_cleared_is_never_mistaken_for_the_original(tmp_path):
    """The reviewed failure point: old registry values gone, new values never written."""
    sheet, st = make(reg_wb(REALISTIC, CUSTOM))
    original = [list(r) for r in sheet.by_title("Company Registry").values]
    ws, real = inject(sheet, wipe_first=True)
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    with pytest.raises(ConnectionError):
        m.apply(plan, values, CONFIRM_WORD)
    assert _trim(sheet.by_title("Company Registry").values) == []                         # the registry really is empty now
    ws.update = real
    folders = backup_folders(tmp_path)
    assert len(folders) == 1

    # --- a rerun does NOT treat the empty registry as the original
    m2 = Migrator(fresh_store(sheet), tmp_path)
    plan2, values2 = m2.preview("2026-11-27")
    assert plan2.blocking and "matching neither the original (4 rows) nor the migrated version" in plan2.blocking[0]
    assert "--restore-registry" in plan2.blocking[0] and str(folders[0]) in plan2.blocking[0]
    assert "BLOCKING" in "\n".join(plan2.summary())
    with pytest.raises(MigrationBlocked):
        m2.apply(plan2, values2, CONFIRM_WORD)
    assert _trim(sheet.by_title("Company Registry").values) == [] and len(backup_folders(tmp_path)) == 1    # nothing written, no new backup

    # --- recovery from the verified backup: preview changes nothing, a wrong word is refused
    info = m2.restore_registry(folders[0])
    assert info == {"backup_rows": 4, "live_rows_now": 0, "restored": False} and _trim(sheet.by_title("Company Registry").values) == []
    with pytest.raises(PermissionError):
        m2.restore_registry(folders[0], "restore")
    assert _trim(sheet.by_title("Company Registry").values) == []
    info = m2.restore_registry(folders[0], RESTORE_WORD)
    assert info["restored"] and _trim(sheet.by_title("Company Registry").values) == _trim(original)    # exactly the original, every cell
    assert journal(tmp_path)["phase"] == "registry_restored"

    # --- and the migration can now be completed, with every populated value carried over
    m3 = Migrator(fresh_store(sheet), tmp_path)
    plan3, values3 = m3.preview("2026-11-27")
    assert not plan3.blocking and plan3.live_registry_fingerprint == journal(tmp_path)["registry"]["original_fingerprint"]
    assert m3.apply(plan3, values3, CONFIRM_WORD) == []
    new = sheet.by_title("Company Registry").get_all_values()
    h = new[0]
    by = {r[h.index("Company Name")]: dict(zip(h, r)) for r in new[1:]}
    assert by["Flex"]["Sector"] == "Electronics" and by["Flex"]["Founding Year"] == "1990" and by["Tiny Co"]["My Priority"] == "low" and len(by) == 3


def test_a_partially_written_registry_is_not_the_original_either(tmp_path):
    sheet, st = make(reg_wb(REALISTIC, CUSTOM))
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    assert m.apply(plan, values, CONFIRM_WORD) == []
    # pretend the journal still says "write started" and the live registry holds only the header and the first company
    j = journal(tmp_path)
    j["phase"] = "registry_write_started"
    (tmp_path / JOURNAL_NAME).write_text(json.dumps(j), encoding="utf-8")
    ws = sheet.by_title("Company Registry")
    ws.values = [ws.values[0], ws.values[1]]
    plan2, _ = Migrator(fresh_store(sheet), tmp_path).preview("2026-11-27")
    assert plan2.blocking and "matching neither the original" in plan2.blocking[0]


def test_a_registry_equal_to_the_planned_version_is_recognised_and_the_rerun_finishes(tmp_path):
    """Crash AFTER the registry write: the registry is the migrated one; a rerun must accept it and complete the remaining steps."""
    sheet, st = make(reg_wb(REALISTIC, CUSTOM))
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    m.apply(plan, values, CONFIRM_WORD)
    j = journal(tmp_path)
    j["phase"] = "registry_written"                                       # as if the process died right after the registry write
    (tmp_path / JOURNAL_NAME).write_text(json.dumps(j), encoding="utf-8")
    plan2, values2 = Migrator(fresh_store(sheet), tmp_path).preview("2026-11-27")
    assert not plan2.blocking and not plan2.registry_changed
    assert Migrator(fresh_store(sheet), tmp_path).apply(plan2, values2, CONFIRM_WORD) == []


def test_without_a_journal_an_empty_registry_is_refused_unless_you_say_it_was_really_empty(tmp_path):
    sheet, st = make(reg_wb([]))                                          # registry with a header and no companies, jobs present
    plan, _ = Migrator(st, tmp_path).preview("2026-11-27")
    assert plan.blocking and "no company rows although the workbook holds jobs" in plan.blocking[0]
    plan, values = Migrator(st, tmp_path).preview("2026-11-27", accept_empty_registry=True)
    assert not plan.blocking and Migrator(st, tmp_path).apply(plan, values, CONFIRM_WORD) == []


def test_a_journal_of_another_spreadsheet_is_ignored(tmp_path):
    (tmp_path / JOURNAL_NAME).write_text(json.dumps({"phase": "registry_write_started", "sheet_id": "someone-else",
                                                     "registry": {"original_fingerprint": "x", "planned_fingerprint": "y"}}), encoding="utf-8")
    sheet, st = make(reg_wb(REALISTIC, CUSTOM))
    plan, _ = Migrator(st, tmp_path).preview("2026-11-27")
    assert not plan.blocking


def test_restore_refuses_a_backup_whose_checksum_does_not_match(tmp_path):
    sheet, st = make(reg_wb(REALISTIC, CUSTOM))
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    m.apply(plan, values, CONFIRM_WORD)
    folder = backup_folders(tmp_path)[0]
    f = folder / "Company Registry.csv"
    f.write_text(f.read_text(encoding="utf-8") + "tampered,row\n", encoding="utf-8")
    before = [list(r) for r in sheet.by_title("Company Registry").values]
    with pytest.raises(RuntimeError, match="checksum"):
        m.restore_registry(folder, RESTORE_WORD)
    assert sheet.by_title("Company Registry").values == before
    with pytest.raises(OSError):
        m.restore_registry(tmp_path / "does-not-exist", RESTORE_WORD)


def test_restore_reads_back_and_fails_loudly_if_the_write_did_not_land(tmp_path):
    sheet, st = make(reg_wb(REALISTIC, CUSTOM))
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    m.apply(plan, values, CONFIRM_WORD)
    folder = backup_folders(tmp_path)[0]
    sheet.by_title("Company Registry").update = lambda *a, **k: None                       # a write that silently does nothing
    with pytest.raises(RuntimeError, match="read back"):
        m.restore_registry(folder, RESTORE_WORD)


def test_fingerprint_is_order_independent_and_detects_any_missing_cell():
    a, b = {"Company Name": "A", "Classification": "MNC"}, {"Company Name": "B", "Founding Year": "2001"}
    assert registry_fingerprint([a, b]) == registry_fingerprint([b, a])
    assert registry_fingerprint([a, b]) != registry_fingerprint([a]) != registry_fingerprint([])
    assert registry_fingerprint([a, {**b, "Founding Year": "2002"}]) != registry_fingerprint([a, b])


def test_conflict_blocking_custom_columns_and_validation_still_apply_with_the_journal(tmp_path):
    sheet, st = make(reg_wb([["Flex", "MNC", "", "", "", "", "", "", ""], ["Flex Ltd", "Startup", "", "", "", "", "", "", ""]]))
    m = Migrator(st, tmp_path)
    plan, values = m.preview("2026-11-27")
    with pytest.raises(MigrationBlocked):
        m.apply(plan, values, CONFIRM_WORD)
    assert not (tmp_path / JOURNAL_NAME).exists() and list(tmp_path.iterdir()) == []         # blocked before anything, including the journal
