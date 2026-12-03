"""Google Sheets as the one and only persistent database - FOUR visible tabs (+ one hidden technical tab).

Dashboard (live formulas) | Jobs (the single master job database; categories are columns + filter views) |
Company Registry | Run History (one compact record per run / connector / source) | [hidden] AI Cache.
The legacy 16-tab workbook is converted by ``integrations/migration.py`` (never automatically).

* Auth: service account, key supplied as Base64 in the root .env (never a file in the project).
* Reads are batched (one ``get_all_values`` per tab), writes are batched (``batch_update`` with many ranges).
* Only CHANGED cells of "All Jobs" are written; the user-owned columns (Application Status, Notes) are never written
  for existing rows, so your manual edits cannot be overwritten.
* Quota / transient errors (HTTP 429, 5xx) are retried with exponential back-off.
* Values are written with ``RAW`` so nothing scraped can ever be interpreted as a formula.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

import gspread
from google.oauth2.service_account import Credentials
from gspread.exceptions import APIError, SpreadsheetNotFound
from gspread.utils import rowcol_to_a1
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from config.settings import Settings
from core.models import MANUAL_COLUMNS, MASTER_COLUMNS, V21_COLUMNS, WRITE_ONCE_COLUMNS, Job
from core.textutil import company_keys, norm_company
from integrations import dashboard as D
from integrations import filter_views as FV
from integrations import sheet_schema as S
from processing.company_verification import REGISTRY_ALIASES

log = logging.getLogger("sheets")
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
# widths are keyed by the DISPLAY header of the Jobs tab
WIDTHS = {"Job ID": 95, "Job Title": 280, "Company": 170, "Function": 140, "Location": 150, "Employment Type": 110,
          "Experience Requirement": 130, "CTC (LPA)": 90, "Monthly Stipend": 100, "Eligibility Category": 200, "Match Score": 80,
          "Verification Flags": 300, "Company Classification": 150, "Source": 110, "Posted Date": 95, "First Seen": 95, "Last Seen": 95,
          "Direct Application URL": 240, "Application Status": 120, "Applied Date": 100, "Follow-up Date": 105, "Personal Notes": 260,
          "Verification Tags": 160, "Job Status": 100, "Match Explanation": 360, "Exclusion Reason": 260, "Job URL": 220,
          "Run Date": 95, "Primary Decision Maker": 170, "Decision Maker Designation": 190, "Decision Maker Email": 210,
          "Decision Maker Phone": 140, "Decision Maker LinkedIn": 220, "Contact Verification": 150, "Additional Contacts": 100,
          "Decision Maker Record ID": 150}
DM_WIDTHS = {"Contact Record ID": 130, "Company Name": 180, "Associated Job IDs": 140, "Person Name": 170, "Designation": 210, "Department": 130,
             "Professional Email": 220, "Business Phone": 140, "LinkedIn URL": 230, "Email Source": 220, "Phone Source": 220, "LinkedIn Source": 220,
             "Email Verification": 120, "Phone Verification": 120, "Confidence": 90, "Last Researched": 110, "Company Website": 200, "Contact Type": 110}
VERIFICATION_CHOICES = ["Verified", "Unverified", "Not Found"]
DATE_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CATEGORY_COLOURS = {"Strong Matches": (0.78, 0.92, 0.80), "Possible Matches": (0.88, 0.95, 0.80), "Paid Internships": (0.80, 0.90, 0.95),
                    "Experience Verification Required": (1.0, 0.95, 0.76), "Company Verification Required": (1.0, 0.95, 0.76),
                    "Salary Verification Required": (1.0, 0.95, 0.76), "Salary Undisclosed": (1.0, 0.95, 0.76),
                    "Location Verification Required": (1.0, 0.95, 0.76), "Excluded": (0.90, 0.90, 0.90)}


class SheetChangedError(RuntimeError):
    """Someone re-ordered/inserted rows while the program was running."""


class MigrationRequired(RuntimeError):
    """The workbook still has the legacy 16-tab layout: it must be migrated (explicitly) before a production run."""


def _retryable(exc: BaseException) -> bool:
    if isinstance(exc, APIError):
        code = getattr(exc.response, "status_code", 0)
        return code in (429, 500, 502, 503, 504)
    return isinstance(exc, (ConnectionError, TimeoutError)) or type(exc).__name__ in ("ConnectionError", "ReadTimeout", "ConnectTimeout")


_retry = retry(retry=retry_if_exception(_retryable), wait=wait_exponential(multiplier=2, min=2, max=60),
               stop=stop_after_attempt(6), reraise=True,
               before_sleep=lambda rs: log.warning("Google API busy/quota (%s); retrying in %.0fs", type(rs.outcome.exception()).__name__, rs.next_action.sleep))


def explain_error(exc: Exception, service_email: str = "") -> str:
    msg = str(exc)
    if isinstance(exc, SpreadsheetNotFound):
        return (f"Spreadsheet not found. Check GOOGLE_SHEET_ID and share the sheet with {service_email or 'the service-account e-mail'} as Editor.")
    if isinstance(exc, APIError):
        code = getattr(exc.response, "status_code", "?")
        if code == 403 and "has not been used" in msg or "disabled" in msg.lower():
            return "The Google Sheets API is not enabled for your Google Cloud project. Enable it (README step 'Enable Google Sheets API')."
        if code == 403:
            return f"Permission denied. Share the spreadsheet with {service_email or 'the service-account e-mail'} as Editor."
        if code == 404:
            return "Spreadsheet not found (HTTP 404). Check GOOGLE_SHEET_ID."
        if code == 429:
            return "Google API quota exceeded (HTTP 429). The run retried and still failed; try again in a few minutes."
    return f"{type(exc).__name__}: {msg[:300]}"


MIGRATION_HINT = ("This workbook still has the old 16-tab layout (an 'All Jobs' tab and no 'Jobs' tab). Nothing was changed. "
                  "Run the migration once, from your own computer: python main.py migrate-sheet   (preview)  and then  "
                  "python main.py migrate-sheet --apply --confirm MIGRATE   (see docs/MIGRATION.md).")


def reg_index(header: list[str]) -> dict[str, int]:
    """canonical registry column name -> column index in this sheet (old header names are understood)."""
    idx: dict[str, int] = {}
    for i, h in enumerate(header):
        h = str(h).strip()
        idx[REGISTRY_ALIASES.get(h, h)] = i
    return idx


class GoogleSheetsStore:
    def __init__(self, settings: Settings, read_only: bool = False, client: Any = None) -> None:
        self.s = settings
        self.read_only = read_only        # dry run: every write method refuses (belt and braces; the pipeline also avoids them)
        if client is None:
            info = settings.service_account_info()
            self.service_email = info.get("client_email", "")
            creds = Credentials.from_service_account_info(info, scopes=SCOPES)
            client = gspread.authorize(creds)
        else:
            self.service_email = "test@example.invalid"
        self.client = client
        self.sh: gspread.Spreadsheet | None = None
        self.ws: dict[str, gspread.Worksheet] = {}
        self._hdr: dict[str, int] = {}            # CANONICAL master column name -> index in the Jobs tab
        self._rows: list[list[str]] = []
        self._ids: list[str] = []
        self._pos: dict[str, int] = {}
        self._run_no: int | None = None

    def _guard(self, what: str) -> None:
        if getattr(self, "read_only", False):
            raise RuntimeError(f"read-only (dry run): refused to {what}")

    def _retry_call(self, fn, *a, **k):
        return _retry(fn)(*a, **k)

    # ------------------------------------------------------------- basics
    def url(self) -> str:
        return f"https://docs.google.com/spreadsheets/d/{self.s.google_sheet_id}/edit"

    @_retry
    def _open(self) -> gspread.Spreadsheet:
        return self.client.open_by_key(self.s.google_sheet_id)

    def connect(self) -> None:
        try:
            self.sh = self._open()
            self._refresh_worksheets()
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(explain_error(exc, self.service_email)) from None

    @_retry
    def _refresh_worksheets(self) -> None:
        assert self.sh
        self.ws = {w.title: w for w in self.sh.worksheets()}

    def is_legacy(self) -> bool:
        if self.sh is None:
            self.connect()
        return S.TAB_JOBS not in self.ws and S.TAB_ALL in self.ws

    # ----------------------------------------------------------- structure
    def _expected(self, full: bool = True) -> dict[str, list[str]]:
        """Headers each tab must have. ``full=False`` = the v2.0.x requirement: a dry run on a workbook that has not been upgraded to
        v2.1.0 yet must still work (the production run adds the new columns / tabs)."""
        if full:
            return {S.TAB_JOBS: S.JOBS_HEADERS, S.TAB_RUNS: S.RUN_HEADERS, S.TAB_REGISTRY: S.NEW_REGISTRY_HEADERS}
        return {S.TAB_JOBS: S.JOBS_HEADERS_V20, S.TAB_RUNS: S.RUN_HEADERS_V20, S.TAB_REGISTRY: S.NEW_REGISTRY_HEADERS}

    def validate_structure(self, check_ai_cache: bool = False) -> list[str]:
        """READ-ONLY check used by dry runs: lists missing tabs / headers instead of repairing them. Writes nothing."""
        if self.sh is None:
            self.connect()
        if self.is_legacy():
            return [MIGRATION_HINT]
        problems: list[str] = []
        missing = [t for t in (S.TAB_JOBS, S.TAB_REGISTRY, S.TAB_RUNS) if t not in self.ws]
        if missing:
            problems.append("Missing tab(s): " + ", ".join(missing))
        for tab, headers in self._expected(full=False).items():
            if tab in missing:
                continue
            first = [str(c).strip() for c in (self._retry_call(self.ws[tab].row_values, 1) or [])]
            if not any(first):
                problems.append(f"Tab '{tab}' has no header row")
                continue
            have = {REGISTRY_ALIASES.get(h, h) for h in first} if tab == S.TAB_REGISTRY else set(first)
            absent = [h for h in headers if h not in have]
            if absent:
                problems.append(f"Tab '{tab}' is missing column(s): {', '.join(absent)}")
        if check_ai_cache and S.TAB_AI_CACHE in self.ws:
            first = [str(c).strip() for c in (self._retry_call(self.ws[S.TAB_AI_CACHE].row_values, 1) or [])]
            absent = [h for h in S.CACHE_HEADERS if h not in first]
            if absent:
                problems.append(f"Tab '{S.TAB_AI_CACHE}' is missing column(s): {', '.join(absent)}")
        return problems

    def prepare(self) -> None:
        """Create any missing live tab / header / dropdown / filter view. Never touches existing data. Refuses to run on a legacy workbook."""
        self._guard("create/repair tabs, headers or formatting")
        if self.sh is None:
            self.connect()
        assert self.sh
        if self.is_legacy():
            raise MigrationRequired(MIGRATION_HINT)
        fresh_default = len(self.ws) == 1 and "Sheet1" in self.ws and not any(self.ws["Sheet1"].row_values(1))
        if fresh_default:
            self._retry_call(self.ws["Sheet1"].update_title, S.TAB_DASHBOARD)
            self._refresh_worksheets()
        plan = self.upgrade_plan()
        if plan["needs_change"] and plan["has_data"]:
            self.backup_before_upgrade()
        created = [t for t in [*S.LIVE_TABS, *S.V21_TABS] if t not in self.ws]
        if created:
            order = [*S.LIVE_TABS, *S.V21_TABS]
            reqs = [{"addSheet": {"properties": {"title": t, "index": order.index(t),
                                                 "gridProperties": {"rowCount": 1000 if t == S.TAB_JOBS else 300,
                                                                    "columnCount": max(len(S.JOBS_HEADERS) if t == S.TAB_JOBS else 26, 12)}}}}
                    for t in created]
            self._retry_call(self.sh.batch_update, {"requests": reqs})
            self._refresh_worksheets()
            log.info("Created tabs: %s", ", ".join(created))
        headers_for = {**self._expected(), S.TAB_AI_CACHE: S.CACHE_HEADERS, S.TAB_DM: S.DM_HEADERS, S.TAB_CONTACT_STATE: S.CONTACT_STATE_HEADERS}
        for tab, headers in headers_for.items():
            w = self.ws[tab]
            first = self._retry_call(w.row_values, 1)
            if not first:
                self._retry_call(w.update, range_name="A1", values=[headers], value_input_option="RAW")
                if tab not in (S.TAB_AI_CACHE, S.TAB_CONTACT_STATE):
                    self._format_tab(tab, w, headers)
            elif tab in (S.TAB_JOBS, S.TAB_REGISTRY, S.TAB_RUNS, S.TAB_DM, S.TAB_CONTACT_STATE):
                have = {REGISTRY_ALIASES.get(h, h) for h in first} if tab == S.TAB_REGISTRY else set(first)
                absent = [h for h in headers if h not in have]
                if absent:                                  # schema upgrade: append new columns, never reorder
                    need = len(first) + len(absent)
                    if w.col_count < need:
                        self._retry_call(w.add_cols, need - w.col_count)
                    self._retry_call(w.update, range_name=rowcol_to_a1(1, len(first) + 1), values=[absent], value_input_option="RAW")
                    log.info("%s: added columns %s", tab, absent)
        if S.TAB_DASHBOARD in created or fresh_default:
            self.apply_dashboard()
        if S.TAB_JOBS in created:
            self.apply_filter_views()
        self.hide_ai_cache()
        if plan["needs_change"]:
            self.apply_v21_layout(upgraded=True)

    # ------------------------------------------------------------ v2.1.0 upgrade
    def upgrade_plan(self) -> dict[str, Any]:
        """READ-ONLY description of the additive v2.1.0 schema change this workbook still needs (nothing is written)."""
        if self.sh is None:
            self.connect()
        self._refresh_worksheets()
        plan: dict[str, Any] = {"missing_tabs": [t for t in S.V21_TABS if t not in self.ws], "missing_columns": {}, "has_data": False}
        for tab, want in ((S.TAB_JOBS, S.JOBS_HEADERS), (S.TAB_RUNS, S.RUN_HEADERS), (S.TAB_DM, S.DM_HEADERS), (S.TAB_CONTACT_STATE, S.CONTACT_STATE_HEADERS)):
            if tab not in self.ws:
                continue
            first = [str(c).strip() for c in (self._retry_call(self.ws[tab].row_values, 1) or [])]
            absent = [h for h in want if h not in first] if any(first) else []
            if absent:
                plan["missing_columns"][tab] = absent
        if S.TAB_JOBS in self.ws:
            plan["has_data"] = len(self._retry_call(self.ws[S.TAB_JOBS].col_values, 1)) > 1
        plan["run_date_exists"] = S.TAB_JOBS in self.ws and "Run Date" in [str(c).strip() for c in (self._retry_call(self.ws[S.TAB_JOBS].row_values, 1) or [])]
        plan["needs_change"] = bool(plan["missing_tabs"] or plan["missing_columns"])
        return plan

    def backup_before_upgrade(self) -> list[str]:
        """Copy Jobs / Company Registry / Run History into HIDDEN tabs of the same workbook before any structural change.
        Idempotent per day (an existing backup tab of the same name is left alone). Nothing is deleted."""
        self._guard("back up the workbook before a schema upgrade")
        stamp = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y%m%d")
        made: list[str] = []
        for tab in (S.TAB_JOBS, S.TAB_REGISTRY, S.TAB_RUNS):
            name = f"Backup {tab} {stamp}"[:99]
            if tab not in self.ws or name in self.ws:
                continue
            copied = self._retry_call(self.sh.duplicate_sheet, self.ws[tab].id, new_sheet_name=name)
            self._refresh_worksheets()
            w = self.ws.get(name) or copied
            self._batch([{"updateSheetProperties": {"properties": {"sheetId": w.id, "hidden": True}, "fields": "hidden"}}], "Hiding a backup tab")
            made.append(name)
        if made:
            log.info("Backed up before the v2.1.0 schema upgrade (hidden tabs): %s", ", ".join(made))
        return made

    def apply_v21_layout(self, upgraded: bool = False) -> None:
        """Cosmetics for the v2.1.0 additions. Idempotent; failures are logged, never fatal."""
        self._guard("format the v2.1.0 columns")
        w = self.ws.get(S.TAB_JOBS)
        if w is None:
            return
        header = [str(h).strip() for h in (self._retry_call(w.row_values, 1) or [])]
        reqs: list[dict[str, Any]] = []
        sid = w.id
        for i, h in enumerate(header):
            if h in S.JOBS_V21_VISIBLE or h == "Run Date":
                reqs.append({"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": i, "endIndex": i + 1},
                                                           "properties": {"hiddenByUser": False, "pixelSize": WIDTHS.get(h, 140)}, "fields": "hiddenByUser,pixelSize"}})
            if h == "Company ID":
                reqs.append({"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": i, "endIndex": i + 1},
                                                           "properties": {"hiddenByUser": True}, "fields": "hiddenByUser"}})
            if h == "Run Date":      # real dates, so Google Sheets sorts and date-filters them correctly
                reqs.append({"repeatCell": {"range": {"sheetId": sid, "startRowIndex": 1, "startColumnIndex": i, "endColumnIndex": i + 1},
                                            "cell": {"userEnteredFormat": {"numberFormat": {"type": "DATE", "pattern": "yyyy-mm-dd"}}},
                                            "fields": "userEnteredFormat.numberFormat"}})
                reqs.append({"updateCells": {"range": {"sheetId": sid, "startRowIndex": 0, "endRowIndex": 1, "startColumnIndex": i, "endColumnIndex": i + 1},
                                             "rows": [{"values": [{"note": "Date (Asia/Kolkata) the system FIRST discovered this job. Written once, never overwritten."}]}],
                                             "fields": "note"}})
        if upgraded and header:
            reqs.append({"setBasicFilter": {"filter": {"range": {"sheetId": sid, "startRowIndex": 0, "startColumnIndex": 0, "endColumnIndex": len(header)}}}})
        self._batch(reqs, "Formatting the v2.1.0 Jobs columns")
        if upgraded:
            self.apply_filter_views()
        dm = self.ws.get(S.TAB_DM)
        cs = self.ws.get(S.TAB_CONTACT_STATE)
        if cs is not None:
            self._batch([{"updateSheetProperties": {"properties": {"sheetId": cs.id, "hidden": True}, "fields": "hidden"}}], "Hiding the Contact Research tab")
        if dm is not None and upgraded:
            self._format_tab(S.TAB_DM, dm, [str(h) for h in (self._retry_call(dm.row_values, 1) or S.DM_HEADERS)])

    # ---------------------------------------------------------------- layout
    def _batch(self, requests: list[dict[str, Any]], what: str) -> bool:
        """Cosmetic batches: failure here must never break a run."""
        if not requests:
            return True
        try:
            self._retry_call(self.sh.batch_update, {"requests": requests})
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("%s skipped (%s)", what, type(exc).__name__)
            return False

    def hide_ai_cache(self) -> None:
        w = self.ws.get(S.TAB_AI_CACHE)
        if w is not None:
            self._batch([{"updateSheetProperties": {"properties": {"sheetId": w.id, "hidden": True}, "fields": "hidden"}}], "Hiding the AI Cache tab")

    def _format_tab(self, tab: str, w: gspread.Worksheet, headers: list[str]) -> None:
        sid, n = w.id, len(headers)
        reqs: list[dict[str, Any]] = [
            {"updateSheetProperties": {"properties": {"sheetId": sid, "gridProperties": {
                "frozenRowCount": 1, "frozenColumnCount": 3 if tab == S.TAB_JOBS else (1 if tab in (S.TAB_REGISTRY, S.TAB_RUNS) else (2 if tab == S.TAB_DM else 0))}},
                "fields": "gridProperties.frozenRowCount,gridProperties.frozenColumnCount"}},
            {"repeatCell": {"range": {"sheetId": sid, "startRowIndex": 0, "endRowIndex": 1},
                            "cell": {"userEnteredFormat": {"textFormat": {"bold": True, "foregroundColor": {"red": 1, "green": 1, "blue": 1}},
                                                           "backgroundColor": {"red": 0.12, "green": 0.25, "blue": 0.45}, "wrapStrategy": "WRAP"}},
                            "fields": "userEnteredFormat(textFormat,backgroundColor,wrapStrategy)"}},
            {"setBasicFilter": {"filter": {"range": {"sheetId": sid, "startRowIndex": 0, "startColumnIndex": 0, "endColumnIndex": n}}}},
        ]
        for i, h in enumerate(headers):
            if tab == S.TAB_JOBS and h in WIDTHS:
                reqs.append({"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": i, "endIndex": i + 1},
                                                           "properties": {"pixelSize": WIDTHS[h]}, "fields": "pixelSize"}})
        if tab == S.TAB_JOBS:
            hidden = [i for i, h in enumerate(headers) if S.canonical(h) in S.JOBS_HIDDEN]
            for i in hidden:
                reqs.append({"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": i, "endIndex": i + 1},
                                                           "properties": {"hiddenByUser": True}, "fields": "hiddenByUser"}})
            col = headers.index("Application Status")
            reqs.append({"setDataValidation": {"range": {"sheetId": sid, "startRowIndex": 1, "startColumnIndex": col, "endColumnIndex": col + 1},
                                               "rule": {"condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": v} for v in S.APPLICATION_STATUS_CHOICES]},
                                                        "showCustomUi": True, "strict": False}}})
            catc = headers.index("Eligibility Category")
            for name, rgb in CATEGORY_COLOURS.items():
                reqs.append({"addConditionalFormatRule": {"index": 0, "rule": {
                    "ranges": [{"sheetId": sid, "startRowIndex": 1, "startColumnIndex": catc, "endColumnIndex": catc + 1}],
                    "booleanRule": {"condition": {"type": "TEXT_EQ", "values": [{"userEnteredValue": name}]},
                                    "format": {"backgroundColor": {"red": rgb[0], "green": rgb[1], "blue": rgb[2]}}}}}})
            notes = {"Application Status": "YOU EDIT THIS. The automation never overwrites it.",
                     "Applied Date": "YOU EDIT THIS. The automation never overwrites it.",
                     "Follow-up Date": "YOU EDIT THIS. The automation never overwrites it.",
                     "Personal Notes": "YOU EDIT THIS. The automation never overwrites it."}
            for h, text in notes.items():
                c = headers.index(h)
                reqs.append({"updateCells": {"range": {"sheetId": sid, "startRowIndex": 0, "endRowIndex": 1, "startColumnIndex": c, "endColumnIndex": c + 1},
                                             "rows": [{"values": [{"note": text}]}], "fields": "note"}})
        if tab == S.TAB_REGISTRY:
            for name, choices in (("Classification", S.CLASSIFICATION_CHOICES), ("Suggested Classification", S.CLASSIFICATION_CHOICES),
                                  ("Verification Status", S.REGISTRY_STATUS_CHOICES)):
                if name in headers:
                    col = headers.index(name)
                    reqs.append({"setDataValidation": {"range": {"sheetId": sid, "startRowIndex": 1, "startColumnIndex": col, "endColumnIndex": col + 1},
                                                       "rule": {"condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": v} for v in choices]},
                                                                "showCustomUi": True, "strict": False}}})
        if tab == S.TAB_DM:
            for i, h in enumerate(headers):
                if h in DM_WIDTHS:
                    reqs.append({"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": i, "endIndex": i + 1},
                                                               "properties": {"pixelSize": DM_WIDTHS[h]}, "fields": "pixelSize"}})
            for name in ("Email Verification", "Phone Verification"):
                if name in headers:
                    col = headers.index(name)
                    reqs.append({"setDataValidation": {"range": {"sheetId": sid, "startRowIndex": 1, "startColumnIndex": col, "endColumnIndex": col + 1},
                                                       "rule": {"condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": v} for v in VERIFICATION_CHOICES]},
                                                                "showCustomUi": True, "strict": False}}})
        if tab == S.TAB_RUNS:
            k = headers.index("Key")
            reqs.append({"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": k, "endIndex": k + 1},
                                                       "properties": {"hiddenByUser": True}, "fields": "hiddenByUser"}})
        self._batch(reqs, f"Formatting of tab '{tab}'")

    def apply_dashboard(self) -> None:
        """(Re)write the Dashboard formulas, formatting and charts. Idempotent: it only ever touches the Dashboard tab."""
        self._guard("write the Dashboard")
        w = self.ws[S.TAB_DASHBOARD]
        jobs_ws = self.ws.get(S.TAB_JOBS)
        jobs_header = [str(h).strip() for h in (self._retry_call(jobs_ws.row_values, 1) or [])] if jobs_ws is not None else []
        rows, lay = D.build_grid(jobs_header or None)      # real Jobs column positions (see filter_views)
        self._retry_call(w.clear)
        self._retry_call(w.update, range_name="A1", values=rows, value_input_option="USER_ENTERED")
        self._batch(D.format_requests(w.id, lay, len(rows)), "Dashboard formatting")
        try:                                           # remove the charts that are already there, then add ours (no duplicates)
            meta = self._retry_call(self.sh.fetch_sheet_metadata, {"fields": "sheets(properties(sheetId),charts(chartId))"})
            old = [c["chartId"] for sh in meta.get("sheets", []) if sh["properties"]["sheetId"] == w.id for c in sh.get("charts", [])]
            self._batch([{"deleteEmbeddedObject": {"objectId": cid}} for cid in old], "Removing old Dashboard charts")
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not list old charts (%s)", type(exc).__name__)
        self._batch(D.chart_requests(w.id, lay), "Dashboard charts")

    def apply_filter_views(self) -> None:
        """(Re)create the named filter views of the Jobs tab (existing ones with the same names are replaced, never duplicated)."""
        self._guard("create filter views")
        w = self.ws[S.TAB_JOBS]
        try:
            meta = self._retry_call(self.sh.fetch_sheet_metadata, {"fields": "sheets(properties(sheetId),filterViews(filterViewId,title))"})
            names = set(FV.ALL_VIEW_TITLES)
            old = [fv["filterViewId"] for sh in meta.get("sheets", []) if sh["properties"]["sheetId"] == w.id
                   for fv in sh.get("filterViews", []) if fv.get("title") in names]
            self._batch([{"deleteFilterView": {"filterId": i}} for i in old], "Removing old filter views")
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not list old filter views (%s)", type(exc).__name__)
        header = [str(h).strip() for h in (self._retry_call(w.row_values, 1) or [])]
        n = max(len(S.JOBS_HEADERS), len(header))
        # formulas are built from the ACTUAL header row: an upgraded v2.0 workbook has the v2.1 columns at the end, not in S.JOBS_HEADERS order
        self._batch(FV.add_requests(w.id, n, header or None), "Filter views")

    def apply_layout(self) -> None:
        """Everything cosmetic and structural, refreshed: tab order, formats, Dashboard, filter views, hidden AI Cache."""
        self._guard("apply the sheet layout")
        if self.sh is None:
            self.connect()
        for tab in (S.TAB_JOBS, S.TAB_REGISTRY, S.TAB_RUNS):
            if tab in self.ws:
                first = self._retry_call(self.ws[tab].row_values, 1)
                self._format_tab(tab, self.ws[tab], [str(h) for h in first])
        order = [{"updateSheetProperties": {"properties": {"sheetId": self.ws[t].id, "index": i}, "fields": "index"}}
                 for i, t in enumerate(S.VISIBLE_TABS) if t in self.ws]
        self._batch(order, "Tab ordering")
        if S.TAB_DASHBOARD in self.ws:
            self.apply_dashboard()
        if S.TAB_JOBS in self.ws:
            self.apply_filter_views()
        self.hide_ai_cache()
        if S.TAB_JOBS in self.ws and S.TAB_DM in self.ws:
            self.apply_v21_layout(upgraded=True)

    # ---------------------------------------------------------------- master
    def load_master(self) -> list[dict[str, str]]:
        w = self.ws[S.TAB_JOBS]
        values = self._retry_call(w.get_all_values)
        if not values:
            self._hdr, self._rows, self._ids, self._pos = {}, [], [], {}
            return []
        header = [S.canonical(h) for h in values[0]]
        self._hdr = {h: i for i, h in enumerate(header) if h}
        width = len(header)
        self._rows = [(r + [""] * (width - len(r)))[:width] for r in values[1:]]
        id_idx = self._hdr["Internal Job ID"]
        self._ids = [r[id_idx] for r in self._rows]
        self._pos = {}
        for i, jid in enumerate(self._ids):
            if jid and jid not in self._pos:
                self._pos[jid] = i
        return [{h: r[i] for h, i in self._hdr.items()} for r in self._rows if r[id_idx]]

    def _verify_unchanged(self) -> None:
        w = self.ws[S.TAB_JOBS]
        id_col = self._hdr["Internal Job ID"] + 1
        current = self._retry_call(w.col_values, id_col)[1:]
        mine = list(self._ids)
        while mine and not mine[-1]:
            mine.pop()
        while current and not current[-1]:
            current.pop()
        if current != mine:
            raise SheetChangedError("Rows in 'Jobs' were re-ordered, inserted or deleted while the run was in progress; "
                                    "nothing was written. Run again.")

    def _flush(self, w: gspread.Worksheet, data: list[dict[str, Any]]) -> None:
        chunk: list[dict[str, Any]] = []
        size = 0
        for item in data:
            item_size = sum(len(str(c)) for row in item["values"] for c in row) + 50
            if chunk and (len(chunk) >= 300 or size + item_size > 1_500_000):
                self._retry_call(w.batch_update, chunk, value_input_option="RAW")
                chunk, size = [], 0
                time.sleep(1.1)
            chunk.append(item)
            size += item_size
        if chunk:
            self._retry_call(w.batch_update, chunk, value_input_option="RAW")

    def save_master(self, jobs: list[Job]) -> dict:
        self._guard("write job records")
        w = self.ws[S.TAB_JOBS]
        if not self._hdr:
            self.load_master()
        if self._rows:
            self._verify_unchanged()
        width = max(self._hdr.values()) + 1 if self._hdr else len(MASTER_COLUMNS)
        order = sorted(self._hdr.items(), key=lambda kv: kv[1])
        data: list[dict[str, Any]] = []
        new_rows: list[list[str]] = []
        changed_rows = 0
        date_cells: list[tuple[int, int, str]] = []        # (sheet row, column index, ISO date): written as real dates (USER_ENTERED)
        once = {self._hdr[c] for c in WRITE_ONCE_COLUMNS if c in self._hdr}
        for j in jobs:
            rec = j.to_record()
            pos = self._pos.get(j.internal_id)
            if pos is None:
                row = [rec.get(h, "") for h, _ in order] + [""] * (width - len(order))
                for idx in once:
                    if DATE_ISO.match(row[idx] or ""):
                        date_cells.append((len(self._rows) + len(new_rows) + 2, idx, row[idx]))
                        row[idx] = ""
                new_rows.append(row)
                continue
            old = self._rows[pos]
            run: list[tuple[int, str]] = []
            row_changed = False
            for h, idx in order:
                if h in WRITE_ONCE_COLUMNS and h in rec:           # Run Date: only ever filled in when empty, never changed
                    if not old[idx] and DATE_ISO.match(rec[h] or ""):
                        date_cells.append((pos + 2, idx, rec[h]))
                        old[idx] = rec[h]
                        row_changed = True
                    if run:
                        self._emit(data, w, pos + 2, run)
                        run = []
                    continue
                if h in MANUAL_COLUMNS or h not in rec:            # YOUR columns are never written for an existing row
                    if run:
                        self._emit(data, w, pos + 2, run)
                        run = []
                    continue
                if rec[h] != old[idx]:
                    if run and run[-1][0] != idx - 1:
                        self._emit(data, w, pos + 2, run)
                        run = []
                    run.append((idx, rec[h]))
                    old[idx] = rec[h]
                    row_changed = True
                elif run:
                    self._emit(data, w, pos + 2, run)
                    run = []
            if run:
                self._emit(data, w, pos + 2, run)
            changed_rows += row_changed
        if new_rows:
            start = len(self._rows) + 2
            need = start + len(new_rows)
            if need > w.row_count:
                self._retry_call(w.add_rows, need - w.row_count + 500)
            for off in range(0, len(new_rows), 200):
                block = new_rows[off: off + 200]
                a1 = f"{rowcol_to_a1(start + off, 1)}:{rowcol_to_a1(start + off + len(block) - 1, width)}"
                data.append({"range": a1, "values": block})
            id_idx = self._hdr["Internal Job ID"]
            for r in new_rows:
                self._pos[r[id_idx]] = len(self._rows)
                self._rows.append(r)
                self._ids.append(r[id_idx])
        for row_no, idx, val in date_cells:                      # keep the cache equal to what the sheet will show
            r = row_no - 2
            if r < len(self._rows):
                self._rows[r][idx] = val
        self._flush(w, data)
        self._flush_dates(w, date_cells)
        return {"rows": len(jobs), "changed": changed_rows, "new": len(new_rows), "ranges": len(data) + len(date_cells)}

    def _flush_dates(self, w: gspread.Worksheet, cells: list[tuple[int, int, str]]) -> None:
        """Run Date values as REAL dates (USER_ENTERED, only strictly YYYY-MM-DD strings ever reach here, so nothing scraped can become a
        formula). With the column's yyyy-mm-dd format Google Sheets then sorts and date-filters correctly."""
        if not cells:
            return
        data: list[dict[str, Any]] = []
        cells = sorted(cells, key=lambda c: (c[1], c[0]))
        i = 0
        while i < len(cells):
            j = i
            while j + 1 < len(cells) and cells[j + 1][1] == cells[i][1] and cells[j + 1][0] == cells[j][0] + 1:
                j += 1
            data.append({"range": f"{rowcol_to_a1(cells[i][0], cells[i][1] + 1)}:{rowcol_to_a1(cells[j][0], cells[j][1] + 1)}",
                         "values": [[c[2]] for c in cells[i:j + 1]]})
            i = j + 1
        chunk: list[dict[str, Any]] = []
        for item in data:
            chunk.append(item)
            if len(chunk) >= 300:
                self._retry_call(w.batch_update, chunk, value_input_option="USER_ENTERED")
                chunk = []
                time.sleep(1.1)
        if chunk:
            self._retry_call(w.batch_update, chunk, value_input_option="USER_ENTERED")

    @staticmethod
    def _emit(data: list, w: gspread.Worksheet, row: int, run: list[tuple[int, str]]) -> None:
        c1, c2 = run[0][0] + 1, run[-1][0] + 1
        data.append({"range": f"{rowcol_to_a1(row, c1)}:{rowcol_to_a1(row, c2)}", "values": [[v for _, v in run]]})

    def mark_reported(self, marks: dict[str, tuple[str, str]]) -> None:
        self._guard("mark jobs as reported")
        w = self.ws[S.TAB_JOBS]
        hi, di = self._hdr.get("Last Reported Hash"), self._hdr.get("Last Reported Date")
        if hi is None or di is None:
            return
        data = []
        for jid, (h, d) in marks.items():
            pos = self._pos.get(jid)
            if pos is None:
                continue
            self._rows[pos][hi], self._rows[pos][di] = h, d
            if di == hi + 1:
                data.append({"range": f"{rowcol_to_a1(pos + 2, hi + 1)}:{rowcol_to_a1(pos + 2, di + 1)}", "values": [[h, d]]})
            else:
                data.append({"range": rowcol_to_a1(pos + 2, hi + 1), "values": [[h]]})
                data.append({"range": rowcol_to_a1(pos + 2, di + 1), "values": [[d]]})
        self._flush(w, data)

    def write_views(self, views: dict) -> None:
        """Legacy hook kept for the pipeline/MemoryStore: the four-tab workbook has FILTER VIEWS, not generated view tabs."""
        self._guard("rewrite the view tabs")
        return None

    # ------------------------------------------------------- registry
    def load_registry_rows(self) -> list[dict[str, str]]:
        values = self._retry_call(self.ws[S.TAB_REGISTRY].get_all_values)
        if len(values) < 2:
            return []
        header = values[0]
        return [{h: (r[i] if i < len(r) else "") for i, h in enumerate(header)} for r in values[1:] if any(r)]

    def add_registry_names(self, names: list[str], today: str, info: dict[str, dict[str, str]] | None = None) -> int:
        """Append companies that are not listed yet (matched on every normalised key, so no duplicates). A suggestion (never
        counted as verified) and any figure the job source reported are kept next to the row as notes."""
        self._guard("add Company Registry rows")
        w = self.ws[S.TAB_REGISTRY]
        values = self._retry_call(w.get_all_values)
        header = values[0] if values else S.NEW_REGISTRY_HEADERS
        idx = reg_index(header)
        have: set[str] = set()
        for r in values[1:]:
            nm = r[idx["Company Name"]] if "Company Name" in idx and idx["Company Name"] < len(r) else ""
            have.update(company_keys(nm))
        rows = []
        for n in names:
            keys = company_keys(n)
            if not keys or any(k in have for k in keys):
                continue
            have.update(keys)
            extra = (info or {}).get(keys[0], {})
            note = "Auto-added: set Classification (and Founding Year / Employee Count for a Startup), then Verification Status = Verified"
            if extra.get("employees"):
                note += f". Job source reported {extra['employees']} employees (unverified)"
            rec = {"Company Name": n, "Normalised Company Name": keys[0], "Verification Status": "Unverified", "Last Updated": today,
                   "Notes": note, "Suggested Classification": extra.get("suggested", "")}
            rows.append([rec.get(h_canon, "") for h_canon in [REGISTRY_ALIASES.get(h, h) for h in header]])
        if rows:
            self._retry_call(w.append_rows, rows, value_input_option="RAW")
        return len(rows)

    # ---------------------------------------------------- run history
    def next_run_number(self) -> int:
        if self._run_no is None:
            vals = self._retry_call(self.ws[S.TAB_RUNS].col_values, 1)[1:]
            nums = [int(float(v)) for v in vals if str(v).strip().replace(".", "", 1).isdigit()]
            self._run_no = max(nums, default=0)
        self._run_no += 1
        return self._run_no

    def append_run_history(self, rows: list[list[str]]) -> None:
        self._guard("append run history")
        if rows:
            self._retry_call(self.ws[S.TAB_RUNS].append_rows, rows, value_input_option="RAW")

    def _history_rows(self) -> list[dict[str, str]]:
        values = self._retry_call(self.ws[S.TAB_RUNS].get_all_values)
        if len(values) < 2:
            return []
        h = values[0]
        return [{c: (r[i] if i < len(r) else "") for i, c in enumerate(h)} for r in values[1:] if any(r)]

    def load_recent_stats(self, limit: int = 600) -> list[list[str]]:
        """Connector records of earlier runs in the layout monitoring expects: [date, time, connector, source, status, jobs]."""
        out = []
        for r in self._history_rows():
            if r.get("Record Type") == "Connector":
                out.append([r.get("Run Date", ""), r.get("Start Time (UTC)", ""), r.get("Source", ""), r.get("Source", ""),
                            r.get("Run Status", "").lower(), r.get("Jobs Fetched", "0")])
        return out[-limit:]

    def load_recent_alerts(self, limit: int = 400) -> list[list[str]]:
        """Alert records in the layout monitoring expects: [timestamp, level, 'alert', message]."""
        out = []
        for r in self._history_rows():
            if r.get("Record Type") == "Alert":
                out.append([f"{r.get('Run Date', '')} {r.get('Start Time (UTC)', '')}".strip(), "WARNING", "alert", r.get("Error Summary", "")])
        return out[-limit:]

    def append_stats(self, rows: list[list[str]]) -> None:
        """Legacy hook: statistics now go to Run History through ``append_run_history``."""
        self._guard("append statistics")
        return None

    def append_logs(self, rows: list[list[str]]) -> None:
        """Only the alert records of the legacy log feed are kept (needed for alert de-duplication); full logs stay in GitHub Actions."""
        self._guard("append alert records")
        alerts = [r for r in rows if len(r) > 3 and r[2] == "alert"]
        if not alerts:
            return
        n = self._run_no or 0
        out = []
        for r in alerts:
            date, _, t = str(r[0]).partition(" ")
            row = [""] * len(S.RUN_HEADERS)
            row[0], row[1], row[3], row[4] = n, "Alert", date, t
            row[S.RUN_HEADERS.index("Error Summary")] = str(r[3])[:300]
            row[S.RUN_HEADERS.index("Key")] = f"{n}|alert:{abs(hash(str(r[3]))) % 10**8}"
            out.append(row)
        self._retry_call(self.ws[S.TAB_RUNS].append_rows, out, value_input_option="RAW")

    # ------------------------------------------------- decision makers
    def _tab_rows(self, tab: str) -> tuple[list[str], list[dict[str, str]]]:
        w = self.ws.get(tab)
        if w is None:
            return [], []
        values = self._retry_call(w.get_all_values)
        if not values:
            return [], []
        header = [str(h).strip() for h in values[0]]
        return header, [{h: (r[i] if i < len(r) else "") for i, h in enumerate(header) if h} for r in values[1:] if any(r)]

    def load_contacts(self) -> list[dict[str, str]]:
        return self._tab_rows(S.TAB_DM)[1]

    def load_contact_state(self) -> list[dict[str, str]]:
        return self._tab_rows(S.TAB_CONTACT_STATE)[1]

    def _upsert(self, tab: str, key_col: str, rows: list[dict[str, str]], what: str) -> dict:
        """Insert new rows and update only OUR columns of existing rows (matched by ``key_col``). Never deletes a row, never touches
        a column it does not own (your own extra columns / notes survive), writes only cells whose value changed."""
        self._guard(what)
        w = self.ws[tab]
        values = self._retry_call(w.get_all_values)
        header = [str(h).strip() for h in values[0]] if values else []
        if not header:
            raise RuntimeError(f"tab '{tab}' has no header row")
        col = {h: i for i, h in enumerate(header) if h}
        pos = {r[col[key_col]]: n for n, r in enumerate(values[1:]) if len(r) > col[key_col] and r[col[key_col]]}
        data: list[dict[str, Any]] = []
        add: list[list[str]] = []
        changed = 0
        for rec in rows:
            k = rec.get(key_col, "")
            if not k:
                continue
            if k in pos:
                n = pos[k]
                old = values[n + 1]
                for h, v in rec.items():
                    i = col.get(h)
                    if i is None:
                        continue
                    cur = old[i] if i < len(old) else ""
                    if str(v) != cur:
                        data.append({"range": rowcol_to_a1(n + 2, i + 1), "values": [[str(v)]]})
                        changed += 1
            else:
                add.append([str(rec.get(h, "")) if h else "" for h in header])
                pos[k] = len(values) - 1 + len(add)
        self._flush(w, data)
        if add:
            need = len(values) + len(add) + 5
            if need > w.row_count:
                self._retry_call(w.add_rows, need - w.row_count + 200)
            self._retry_call(w.append_rows, add, value_input_option="RAW")
        return {"rows": len(rows), "new": len(add), "cells_changed": changed}

    def save_contacts(self, rows: list[dict[str, str]]) -> dict:
        return self._upsert(S.TAB_DM, "Contact Record ID", rows, "write Decision Makers")

    def save_contact_state(self, rows: list[dict[str, str]]) -> dict:
        return self._upsert(S.TAB_CONTACT_STATE, "Company ID", rows, "write Contact Research state")

    # -------------------------------------------------------- AI cache
    def load_ai_cache(self) -> list[dict[str, str]]:
        values = self._retry_call(self.ws[S.TAB_AI_CACHE].get_all_values)
        if len(values) < 2:
            return []
        header = values[0]
        return [{h: (r[i] if i < len(r) else "") for i, h in enumerate(header)} for r in values[1:] if any(r)]

    def save_ai_cache(self, rows: list[list[str]]) -> None:
        """Rewrites only the small hidden cache tab (never touches job data)."""
        self._guard("write the AI cache")
        w = self.ws[S.TAB_AI_CACHE]
        self._retry_call(w.batch_clear, ["A2:E"])
        if rows:
            need = len(rows) + 5
            if need > w.row_count:
                self._retry_call(w.add_rows, need - w.row_count)
            for off in range(0, len(rows), 500):
                self._retry_call(w.update, range_name=f"A{off + 2}", values=rows[off: off + 500], value_input_option="RAW")
