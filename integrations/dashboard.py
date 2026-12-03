"""The Dashboard tab: layout, live formulas, formatting and charts.

EVERY number on the Dashboard is a formula over the ``Jobs`` and ``Run History`` tabs - nothing is written by the program as a
value and nothing is typed in by hand, so the Dashboard can never disagree with the database. The grid is produced by pure
functions (no network) so tests can calculate the formulas with a real spreadsheet engine.
"""
from __future__ import annotations

from typing import Any

from gspread.utils import rowcol_to_a1

from integrations import sheet_schema as S
from processing import categories as C

MAX_ROWS = 20000                   # formulas look at this many rows of Jobs / Run History (bounded ranges work in every engine)
COLS = 8                           # the dashboard uses columns A..H
RECENT_RUNS = 14
CONNECTORS = [("jobspy", "JobSpy"), ("ats", "ATS / career boards"), ("career_pages", "Career pages"), ("apify", "Apify")]
APP_STATUSES = ["New", "Saved", "Applied", "Interview", "Offer", "Rejected", "Closed"]

NAVY, SLATE, PALE = (0.12, 0.25, 0.45), (0.35, 0.42, 0.52), (0.94, 0.96, 0.98)


def col_letter(n: int) -> str:
    return rowcol_to_a1(1, n).rstrip("0123456789")


def _jobs(display_header: str, header: list[str] | None = None) -> str:
    """Range of one Jobs column. ``header`` = the real header row (an upgraded v2.0 workbook has a different column order than
    ``S.JOBS_HEADERS``); a column that is missing there falls back to the static layout, as before."""
    hdr = [str(h).strip() for h in header] if header else list(S.JOBS_HEADERS)
    i = (hdr.index(display_header) if display_header in hdr else S.JOBS_HEADERS.index(display_header)) + 1
    L = col_letter(i)
    return f"Jobs!${L}$2:${L}${MAX_ROWS}"


def _run(header: str) -> str:
    i = S.RUN_HEADERS.index(header) + 1
    L = col_letter(i)
    return f"'Run History'!${L}$2:${L}${MAX_ROWS}"


LATEST = "$H$1"                    # the latest run number lives here (label in G1); every "latest run" formula points at it


def build_grid(jobs_header: list[str] | None = None) -> tuple[list[list[str]], dict[str, Any]]:
    """Return (rows, layout). ``rows`` is the full A1:H<n> grid of strings (formulas start with '='); ``layout`` lists the rows
    that are section headers / label rows / value rows / tables so the formatter and the charts know where things are."""
    cat, jobstat, appst = (_jobs(h, jobs_header) for h in ("Eligibility Category", "Job Status", "Application Status"))
    ids, score = _jobs("Job ID", jobs_header), _jobs("Match Score", jobs_header)
    run_no, key, rtype = _run("Run #"), _run("Key"), _run("Record Type")
    rows: list[list[str]] = []
    lay: dict[str, Any] = {"sections": [], "labels": [], "values": [], "tables": {}}

    def add(cells: list[str] | None = None) -> int:
        rows.append((cells or []) + [""] * (COLS - len(cells or [])))
        return len(rows)

    def nxt() -> int:
        return len(rows) + 1

    def lookup(header: str, run_key: str, default: str = "0") -> str:
        return f'IFERROR(INDEX({_run(header)},MATCH({LATEST}&"|{run_key}",{key},0)),{default})'

    def run_field(header: str, default: str = "0") -> str:
        return "=" + lookup(header, "Run", default)

    def active(c: str) -> str:
        return f'=COUNTIFS({cat},"{c}",{jobstat},"Active")'

    add(["India Job Intelligence - Dashboard", "", "", "", "", "", "Latest run #",
         f'=IFERROR(MAXIFS({run_no},{rtype},"Run"),0)'])
    lay["title"] = 1
    add(["Every number is a live formula over the Jobs and Run History tabs. Work in Jobs and use its filter views (Data > Filter views)."])
    lay["subtitle"] = 2
    add()
    # ---- job discovery
    lay["sections"].append(add(["JOB DISCOVERY"]))
    lay["labels"].append(add(["Jobs fetched (latest run)", "Unique jobs (latest run)", "New jobs discovered", "Jobs updated",
                              "Total unique jobs stored", "Active jobs", "Historical (closed) jobs"]))
    v = nxt()
    lay["values"].append(add([run_field("Jobs Fetched"), run_field("Unique Jobs"), run_field("New Jobs"), run_field("Updated Jobs"),
                              f"=COUNTA({ids})", f'=COUNTIF({jobstat},"Active")', f"=E{v}-F{v}"]))
    add()
    # ---- eligibility
    lay["sections"].append(add(["ELIGIBILITY (active jobs)"]))
    cats = [C.STRONG, C.POSSIBLE, C.INTERNSHIP, C.EXPERIENCE_VERIFY, C.COMPANY_VERIFY, C.SALARY_VERIFY, C.SALARY_UNDISCLOSED,
            C.LOCATION_VERIFY]
    lay["elig_labels"] = add(["Strong Matches", "Possible Matches", "Paid Internships", "Experience Verification Required",
                              "Company Verification Required", "Salary Verification Required", "Salary Undisclosed",
                              "Location Verification Required"])
    lay["labels"].append(lay["elig_labels"])
    lay["elig_values"] = nxt()
    lay["values"].append(add([active(c) for c in cats]))
    ev = lay["elig_values"]
    lay["labels"].append(add(["Needs verification (all kinds)", "Rejected jobs (rules)", "Active jobs scoring 80+"]))
    lay["values"].append(add([f"=SUM(D{ev}:H{ev})", f'=COUNTIF({cat},"{C.EXCLUDED}")',
                              f'=COUNTIFS({score},">=80",{cat},"<>{C.EXCLUDED}",{jobstat},"Active")']))
    add()
    # ---- application tracking
    lay["sections"].append(add(["APPLICATION TRACKING"]))
    lay["app_labels"] = add(APP_STATUSES)
    lay["labels"].append(lay["app_labels"])
    lay["app_values"] = nxt()
    lay["values"].append(add([f'=COUNTIF({appst},"{a}")' for a in APP_STATUSES]))
    add()
    # ---- system health
    lay["sections"].append(add(["SYSTEM HEALTH (latest run)"]))
    lay["labels"].append(add(["Run date", "Run status", "Last successful run (UTC)", "E-mail delivery", "Apify spend (USD)",
                              "Source errors to look at", "Alerts e-mailed"]))
    last_ok = f'IFERROR(MAXIFS({run_no},{rtype},"Run",{_run("Run Status")},"<>Failed"),0)'
    lay["values"].append(add([
        run_field("Run Date", '"-"'), run_field("Run Status", '"-"'),
        f'=IFERROR(INDEX({_run("Completion Time (UTC)")},MATCH({last_ok}&"|Run",{key},0)),"-")',
        run_field("Email Status", '"-"'), run_field("Apify Spend (USD)"),
        f'=IFERROR(SUMIFS({_run("Errors")},{run_no},{LATEST},{rtype},"Connector"),0)',
        f'=COUNTIFS({run_no},{LATEST},{rtype},"Alert")']))
    add()
    lay["sections"].append(add(["SOURCE HEALTH (latest run)"]))
    lay["tables"]["sources_header"] = add(["Source", "Status", "Jobs", "Errors", "Details"])
    lay["labels"].append(lay["tables"]["sources_header"])
    first = nxt()
    for name, label in CONNECTORS:
        add([label, "=" + lookup("Run Status", name, '"not run"'), "=" + lookup("Jobs Fetched", name), "=" + lookup("Errors", name),
             f'=IFERROR(INDEX({_run("Error Summary")},MATCH({LATEST}&"|{name}",{key},0))&"","")'])
    lay["tables"]["sources"] = (first, len(rows))
    add()
    # ---- recent runs (oldest first so the chart reads left to right)
    lay["sections"].append(add(["RECENT RUNS"]))
    lay["tables"]["runs_header"] = add(["Run #", "Date", "Status", "Jobs fetched", "New jobs", "Updated jobs", "Strong", "Possible"])
    lay["labels"].append(lay["tables"]["runs_header"])
    first = nxt()
    for k in range(RECENT_RUNS):
        n = f"IF({LATEST}-{RECENT_RUNS - 1 - k}>0,{LATEST}-{RECENT_RUNS - 1 - k},\"\")"
        r = nxt()
        def pick(h: str, d: str = '""') -> str:
            return f'=IF($A{r}="","",IFERROR(INDEX({_run(h)},MATCH($A{r}&"|Run",{key},0)),{d}))'
        add([f"={n}", pick("Run Date"), pick("Run Status"), pick("Jobs Fetched", "0"), pick("New Jobs", "0"),
             pick("Updated Jobs", "0"), pick("Strong Matches", "0"), pick("Possible Matches", "0")])
    lay["tables"]["runs"] = (first, len(rows))
    return rows, lay


# ----------------------------------------------------------------------------------------------------------- formatting
def _rgb(t: tuple[float, float, float]) -> dict[str, float]:
    return {"red": t[0], "green": t[1], "blue": t[2]}


def format_requests(sheet_id: int, lay: dict[str, Any], n_rows: int) -> list[dict[str, Any]]:
    """Sheets API requests that style the Dashboard (cards, headers, widths). Cosmetic: callers treat failure as non-fatal."""
    def rng(r0: int, r1: int, c0: int = 0, c1: int = COLS) -> dict[str, Any]:
        return {"sheetId": sheet_id, "startRowIndex": r0 - 1, "endRowIndex": r1, "startColumnIndex": c0, "endColumnIndex": c1}

    def fmt(r: dict, cell: dict, fields: str) -> dict:
        return {"repeatCell": {"range": r, "cell": {"userEnteredFormat": cell}, "fields": f"userEnteredFormat({fields})"}}

    reqs: list[dict[str, Any]] = [
        {"updateSheetProperties": {"properties": {"sheetId": sheet_id, "gridProperties": {"hideGridlines": True, "frozenRowCount": 2}},
                                   "fields": "gridProperties.hideGridlines,gridProperties.frozenRowCount"}},
        {"updateDimensionProperties": {"range": {"sheetId": sheet_id, "dimension": "COLUMNS", "startIndex": 0, "endIndex": COLS},
                                       "properties": {"pixelSize": 165}, "fields": "pixelSize"}},
        {"mergeCells": {"range": rng(1, 1, 0, 6), "mergeType": "MERGE_ALL"}},
        {"mergeCells": {"range": rng(2, 2, 0, 8), "mergeType": "MERGE_ALL"}},
        fmt(rng(1, 1, 0, 6), {"textFormat": {"bold": True, "fontSize": 18, "foregroundColor": _rgb(NAVY)}}, "textFormat"),
        fmt(rng(1, 1, 6, 8), {"textFormat": {"fontSize": 9, "foregroundColor": _rgb(SLATE)}, "horizontalAlignment": "RIGHT"}, "textFormat,horizontalAlignment"),
        fmt(rng(2, 2, 0, 8), {"textFormat": {"italic": True, "fontSize": 9, "foregroundColor": _rgb(SLATE)}}, "textFormat"),
    ]
    for r in lay["sections"]:
        reqs.append(fmt(rng(r, r), {"backgroundColor": _rgb(NAVY), "textFormat": {"bold": True, "foregroundColor": {"red": 1, "green": 1, "blue": 1}}},
                        "backgroundColor,textFormat"))
    for r in lay["labels"]:
        reqs.append(fmt(rng(r, r), {"backgroundColor": _rgb(PALE), "wrapStrategy": "WRAP", "verticalAlignment": "MIDDLE",
                                    "horizontalAlignment": "CENTER", "textFormat": {"fontSize": 9, "foregroundColor": _rgb(SLATE), "bold": True}},
                        "backgroundColor,wrapStrategy,verticalAlignment,horizontalAlignment,textFormat"))
    for r in lay["values"]:
        reqs.append(fmt(rng(r, r), {"horizontalAlignment": "CENTER", "verticalAlignment": "MIDDLE", "textFormat": {"bold": True, "fontSize": 16}},
                        "horizontalAlignment,verticalAlignment,textFormat"))
        reqs.append({"updateDimensionProperties": {"range": {"sheetId": sheet_id, "dimension": "ROWS", "startIndex": r - 1, "endIndex": r},
                                                   "properties": {"pixelSize": 38}, "fields": "pixelSize"}})
    # the health block shows text, not big numbers
    for r in lay["values"][-1:]:
        reqs.append(fmt(rng(r, r), {"textFormat": {"bold": True, "fontSize": 10}, "wrapStrategy": "WRAP"}, "textFormat,wrapStrategy"))
    for k in ("sources", "runs"):
        a, b = lay["tables"][k]
        reqs.append(fmt(rng(a, b), {"horizontalAlignment": "LEFT", "textFormat": {"fontSize": 10}}, "horizontalAlignment,textFormat"))
    return reqs


def chart_requests(sheet_id: int, lay: dict[str, Any]) -> list[dict[str, Any]]:
    """Three small charts to the right of the cards: eligibility mix, application pipeline, jobs per run."""
    def src(r0: int, r1: int, c0: int, c1: int) -> dict[str, Any]:
        return {"sourceRange": {"sources": [{"sheetId": sheet_id, "startRowIndex": r0 - 1, "endRowIndex": r1, "startColumnIndex": c0, "endColumnIndex": c1}]}}

    def anchor(row: int, col: int = 9) -> dict[str, Any]:
        return {"overlayPosition": {"anchorCell": {"sheetId": sheet_id, "rowIndex": row, "columnIndex": col},
                                    "widthPixels": 520, "heightPixels": 260}}

    el, ev = lay["elig_labels"], lay["elig_values"]
    al, av = lay["app_labels"], lay["app_values"]
    ra, rb = lay["tables"]["runs"]
    return [
        {"addChart": {"chart": {"spec": {"title": "Active jobs by eligibility category", "basicChart": {
            "chartType": "BAR", "legendPosition": "NO_LEGEND", "headerCount": 0,
            "domains": [{"domain": {"sourceRange": src(el, el, 0, 8)["sourceRange"]}}],
            "series": [{"series": src(ev, ev, 0, 8), "targetAxis": "BOTTOM_AXIS"}]}}, "position": anchor(3)}}},
        {"addChart": {"chart": {"spec": {"title": "Application pipeline", "basicChart": {
            "chartType": "COLUMN", "legendPosition": "NO_LEGEND", "headerCount": 0,
            "domains": [{"domain": {"sourceRange": src(al, al, 0, 7)["sourceRange"]}}],
            "series": [{"series": src(av, av, 0, 7), "targetAxis": "LEFT_AXIS"}]}}, "position": anchor(17)}}},
        {"addChart": {"chart": {"spec": {"title": "Jobs fetched and new jobs per run", "basicChart": {
            "chartType": "LINE", "legendPosition": "BOTTOM_LEGEND", "headerCount": 0,
            "domains": [{"domain": {"sourceRange": src(ra, rb, 1, 2)["sourceRange"]}}],
            "series": [{"series": src(ra, rb, 3, 4), "targetAxis": "LEFT_AXIS"}, {"series": src(ra, rb, 4, 5), "targetAxis": "LEFT_AXIS"}]}},
            "position": anchor(31)}}},
    ]
