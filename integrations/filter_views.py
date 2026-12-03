"""Filter views of the Jobs tab (they replace the old category tabs: views, not copies).

Each view is a named Google Sheets *filter view* defined by one custom formula over the Jobs columns, so a view always shows the
live data and can never go stale or duplicate a row. Pure functions: the store turns them into API requests.

v2.1.1: column letters come from the ACTUAL header row of the Jobs tab. An upgraded v2.0 workbook keeps its old column order and has
the v2.1 columns appended at the end, so the static ``S.JOBS_HEADERS`` positions are wrong for it.
"""
from __future__ import annotations

from typing import Any, Callable

from gspread.utils import rowcol_to_a1

from integrations import sheet_schema as S
from processing import categories as C


class MissingColumn(KeyError):
    """A column a view needs is not in the Jobs header row."""


def _letter_lookup(header: list[str] | None) -> Callable[[str], str]:
    hdr = [str(h).strip() for h in (S.JOBS_HEADERS if header is None else header)]

    def L(display_header: str) -> str:
        if display_header not in hdr:
            raise MissingColumn(display_header)
        return rowcol_to_a1(1, hdr.index(display_header) + 1).rstrip("0123456789")
    return L


def _views(L: Callable[[str], str]) -> dict[str, Callable[[], str]]:
    def c(name: str) -> str:
        return f"${L(name)}2"

    def active(inner: str) -> str:
        return f'=AND({inner},{c("Job Status")}="Active",{c("Application Status")}<>"Rejected",{c("Application Status")}<>"Closed")'

    def one_of(cats: tuple[str, ...]) -> str:
        return "OR(" + ",".join(f'{c("Eligibility Category")}="{x}"' for x in cats) + ")"

    run = lambda: c("Run Date")  # noqa: E731
    return {
        "New Today": lambda: f'=AND({c("First Seen")}=TEXT(TODAY(),"yyyy-mm-dd"),{c("Eligibility Category")}<>"{C.EXCLUDED}")',
        "Strong Matches": lambda: active(f'{c("Eligibility Category")}="{C.STRONG}"'),
        "Possible Matches": lambda: active(f'{c("Eligibility Category")}="{C.POSSIBLE}"'),
        "Paid Internships": lambda: active(f'{c("Eligibility Category")}="{C.INTERNSHIP}"'),
        "Needs Verification": lambda: active(one_of(C.VERIFICATION)),
        "Saved": lambda: f'={c("Application Status")}="Saved"',
        "Applied": lambda: f'={c("Application Status")}="Applied"',
        "Interviews": lambda: f'={c("Application Status")}="Interview"',
        "Offers": lambda: f'={c("Application Status")}="Offer"',
        "Discovered Today (Run Date)": lambda: f'=TEXT({run()},"yyyy-mm-dd")=TEXT(TODAY(),"yyyy-mm-dd")',
        "Last 7 Days (Run Date)": lambda: f'=AND({run()}<>"",DATEVALUE(TEXT({run()},"yyyy-mm-dd"))>=TODAY()-7)',
        "Has Decision Maker Email": lambda: f'={c("Decision Maker Email")}<>""',
        "Has Decision Maker Phone": lambda: f'={c("Decision Maker Phone")}<>""',
        "Verified Contact": lambda: f'=REGEXMATCH({c("Contact Verification")},"Verified")',
        "Rejected": lambda: f'=OR({c("Eligibility Category")}="{C.EXCLUDED}",{c("Application Status")}="Rejected")',
        "Closed": lambda: f'=OR({c("Job Status")}="Closed",{c("Application Status")}="Closed")',
    }


ALL_VIEW_TITLES: list[str] = list(_views(_letter_lookup(None)))


def view_formulas(header: list[str] | None = None) -> dict[str, str]:
    """{view title: custom formula} - the formulas address row 2 (the first data row) with absolute columns.

    ``header`` is the real header row of the Jobs tab (what the store passes). A view needing a column that is not in it (for example
    Run Date on a workbook that has not been upgraded yet) is left out instead of being pointed at a wrong column. ``None`` = the
    fresh v2.1 layout (``S.JOBS_HEADERS``)."""
    out: dict[str, str] = {}
    for title, build in _views(_letter_lookup(header)).items():
        try:
            out[title] = build()
        except MissingColumn:
            continue
    return out


def add_requests(sheet_id: int, n_cols: int, header: list[str] | None = None) -> list[dict[str, Any]]:
    out = []
    for title, formula in view_formulas(header).items():
        out.append({"addFilterView": {"filter": {
            "title": title,
            "range": {"sheetId": sheet_id, "startRowIndex": 0, "startColumnIndex": 0, "endColumnIndex": n_cols},
            "filterSpecs": [{"columnIndex": 0, "filterCriteria": {"condition": {"type": "CUSTOM_FORMULA",
                                                                               "values": [{"userEnteredValue": formula}]}}}]}}})
    return out
