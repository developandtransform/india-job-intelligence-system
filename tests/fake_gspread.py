"""In-memory fake of the parts of gspread the project uses. Mocked - proves OUR logic, not Google's API behaviour."""
from __future__ import annotations

import re
from typing import Any


def a1_to_rc(ref: str) -> tuple[int, int]:
    m = re.match(r"^([A-Z]+)(\d*)$", ref)
    col = 0
    for ch in m.group(1):
        col = col * 26 + ord(ch) - 64
    return (int(m.group(2)) if m.group(2) else 1), col


class FakeWorksheet:
    def __init__(self, sheet: "FakeSpreadsheet", title: str, sid: int, values: list[list[str]] | None = None) -> None:
        self.sheet, self.title, self.id = sheet, title, sid
        self.values: list[list[str]] = [list(r) for r in (values or [])]
        self.hidden, self.index, self.row_count, self.col_count = False, 0, 1000, 80
        self.writes: list[tuple[str, Any]] = []

    def get_all_values(self) -> list[list[str]]:
        w = max((len(r) for r in self.values), default=0)
        out = [list(r) + [""] * (w - len(r)) for r in self.values]
        while out and not any(out[-1]):
            out.pop()
        return out

    def row_values(self, n: int) -> list[str]:
        r = list(self.values[n - 1]) if len(self.values) >= n else []
        while r and r[-1] == "":
            r.pop()
        return r

    def col_values(self, c: int) -> list[str]:
        out = [r[c - 1] if c - 1 < len(r) else "" for r in self.values]
        while out and out[-1] == "":
            out.pop()
        return out

    def _put(self, r1: int, c1: int, rows: list[list[Any]]) -> None:
        for i, row in enumerate(rows):
            while len(self.values) < r1 + i:
                self.values.append([])
            tgt = self.values[r1 + i - 1]
            for j, v in enumerate(row):
                while len(tgt) < c1 + j:
                    tgt.append("")
                tgt[c1 + j - 1] = "" if v is None else str(v)

    def update(self, range_name: str = "A1", values: list[list[Any]] | None = None, value_input_option: str | None = None, **kw: Any) -> None:
        self.writes.append(("update", range_name))
        r1, c1 = a1_to_rc(range_name.split(":")[0])
        self._put(r1, c1, values or [])

    def batch_update(self, data: list[dict[str, Any]], value_input_option: str | None = None) -> None:
        for item in data:
            self.update(item["range"], item["values"], value_input_option)

    def append_rows(self, rows: list[list[Any]], value_input_option: str | None = None, **kw: Any) -> None:
        self.writes.append(("append_rows", len(rows)))
        self._put(len(self.get_all_values()) + 1, 1, rows)

    def add_rows(self, n: int) -> None:
        self.row_count += n

    def add_cols(self, n: int) -> None:
        self.col_count += n

    def clear(self) -> None:
        self.writes.append(("clear", None))
        self.values = []

    def batch_clear(self, ranges: list[str]) -> None:
        self.writes.append(("batch_clear", ranges))
        for rg in ranges:
            r1, _ = a1_to_rc(rg.split(":")[0])
            self.values = self.values[: r1 - 1]

    def update_title(self, title: str) -> None:
        self.title = title


class FakeSpreadsheet:
    def __init__(self, tabs: dict[str, list[list[str]]] | None = None) -> None:
        self._next = 1
        self.sheets: list[FakeWorksheet] = []
        self.requests: list[dict[str, Any]] = []
        self.filter_views: dict[int, list[dict[str, Any]]] = {}
        for t, v in (tabs or {}).items():
            self._add(t, v)

    def _add(self, title: str, values: list[list[str]] | None = None, index: int | None = None) -> FakeWorksheet:
        w = FakeWorksheet(self, title, self._next, values)
        self._next += 1
        if index is None or index >= len(self.sheets):
            self.sheets.append(w)
        else:
            self.sheets.insert(index, w)
        return w

    def worksheets(self) -> list[FakeWorksheet]:
        return list(self.sheets)

    def duplicate_sheet(self, source_sheet_id: int, insert_sheet_index: int | None = None, new_sheet_id: int | None = None,
                        new_sheet_name: str | None = None) -> FakeWorksheet:
        src = next(w for w in self.sheets if w.id == source_sheet_id)
        return self._add(new_sheet_name or "Copy of " + src.title, [list(r) for r in src.values])

    def by_title(self, t: str) -> FakeWorksheet:
        return next(w for w in self.sheets if w.title == t)

    def visible_titles(self) -> list[str]:
        return [w.title for w in sorted(self.sheets, key=lambda w: self.sheets.index(w)) if not w.hidden]

    def fetch_sheet_metadata(self, params: dict | None = None) -> dict[str, Any]:
        return {"sheets": [{"properties": {"sheetId": w.id}, "filterViews": [{"filterViewId": f["id"], "title": f["title"]} for f in self.filter_views.get(w.id, [])],
                            "charts": []} for w in self.sheets]}

    def batch_update(self, body: dict[str, Any]) -> dict:
        for req in body["requests"]:
            self.requests.append(req)
            (kind, arg), = req.items()
            if kind == "addSheet":
                p = arg["properties"]
                w = self._add(p["title"], None, p.get("index"))
                gp = p.get("gridProperties", {})
                w.row_count, w.col_count = gp.get("rowCount", 1000), gp.get("columnCount", 26)
            elif kind == "updateSheetProperties":
                p, fields = arg["properties"], arg["fields"]
                w = next(x for x in self.sheets if x.id == p["sheetId"])
                if "hidden" in fields:
                    w.hidden = bool(p.get("hidden"))
                if fields == "index":
                    self.sheets.remove(w)
                    self.sheets.insert(p["index"], w)
            elif kind == "addFilterView":
                f = dict(arg["filter"])
                f["id"] = self._next
                self._next += 1
                self.filter_views.setdefault(f["range"]["sheetId"], []).append(f)
            elif kind == "deleteFilterView":
                for lst in self.filter_views.values():
                    lst[:] = [f for f in lst if f["id"] != arg["filterId"]]
        return {}


class FakeClient:
    def __init__(self, sheet: FakeSpreadsheet) -> None:
        self.sheet = sheet

    def open_by_key(self, key: str) -> FakeSpreadsheet:
        return self.sheet
