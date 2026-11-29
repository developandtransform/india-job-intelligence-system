"""Filter views of the Jobs tab (they replace the old category tabs: views, not copies).

Each view is a named Google Sheets *filter view* defined by one custom formula over the Jobs columns, so a view always shows the
live data and can never go stale or duplicate a row. Pure functions: the store turns them into API requests.
"""
from __future__ import annotations

from typing import Any

from gspread.utils import rowcol_to_a1

from integrations import sheet_schema as S
from processing import categories as C


def _L(display_header: str) -> str:
    return rowcol_to_a1(1, S.JOBS_HEADERS.index(display_header) + 1).rstrip("0123456789")


def view_formulas() -> dict[str, str]:
    """{view title: custom formula} - the formulas address row 2 (the first data row) with absolute columns."""
    cat, app, job, seen = (f"${_L('Eligibility Category')}2", f"${_L('Application Status')}2", f"${_L('Job Status')}2", f"${_L('First Seen')}2")

    def active(inner: str) -> str:
        return f'=AND({inner},{job}="Active",{app}<>"Rejected",{app}<>"Closed")'

    def one_of(cats: tuple[str, ...]) -> str:
        return "OR(" + ",".join(f'{cat}="{c}"' for c in cats) + ")"

    return {
        "New Today": f'=AND({seen}=TEXT(TODAY(),"yyyy-mm-dd"),{cat}<>"{C.EXCLUDED}")',
        "Strong Matches": active(f'{cat}="{C.STRONG}"'),
        "Possible Matches": active(f'{cat}="{C.POSSIBLE}"'),
        "Paid Internships": active(f'{cat}="{C.INTERNSHIP}"'),
        "Needs Verification": active(one_of(C.VERIFICATION)),
        "Saved": f'={app}="Saved"',
        "Applied": f'={app}="Applied"',
        "Interviews": f'={app}="Interview"',
        "Offers": f'={app}="Offer"',
        "Rejected": f'=OR({cat}="{C.EXCLUDED}",{app}="Rejected")',
        "Closed": f'=OR({job}="Closed",{app}="Closed")',
    }


def add_requests(sheet_id: int, n_cols: int) -> list[dict[str, Any]]:
    out = []
    for title, formula in view_formulas().items():
        out.append({"addFilterView": {"filter": {
            "title": title,
            "range": {"sheetId": sheet_id, "startRowIndex": 0, "startColumnIndex": 0, "endColumnIndex": n_cols},
            "filterSpecs": [{"columnIndex": 0, "filterCriteria": {"condition": {"type": "CUSTOM_FORMULA",
                                                                               "values": [{"userEnteredValue": formula}]}}}]}}})
    return out
