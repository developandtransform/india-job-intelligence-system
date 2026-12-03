"""Storage interface used by the pipeline. Google Sheets is the real backend; ``MemoryStore`` is used by tests/demo."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Protocol

from core.models import MANUAL_COLUMNS, MASTER_COLUMNS, WRITE_ONCE_COLUMNS, Job
from core.textutil import company_keys, norm_company
from integrations import sheet_schema as S


class Store(Protocol):
    def prepare(self) -> None: ...
    def load_master(self) -> list[dict[str, str]]: ...
    def save_master(self, jobs: list[Job]) -> dict: ...
    def write_views(self, views: dict[str, list[list[str]]]) -> None: ...
    def load_registry_rows(self) -> list[dict[str, str]]: ...
    def add_registry_names(self, names: list[str], today: str, info: dict | None = None) -> int: ...
    def next_run_number(self) -> int: ...
    def append_run_history(self, rows: list[list[str]]) -> None: ...
    def validate_structure(self, check_ai_cache: bool = False) -> list[str]: ...
    def load_recent_stats(self, limit: int = 600) -> list[list[str]]: ...
    def load_recent_alerts(self, limit: int = 400) -> list[list[str]]: ...
    def load_ai_cache(self) -> list[dict[str, str]]: ...
    def save_ai_cache(self, rows: list[list[str]]) -> None: ...
    def append_stats(self, rows: list[list[str]]) -> None: ...
    def append_logs(self, rows: list[list[str]]) -> None: ...
    def mark_reported(self, marks: dict[str, tuple[str, str]]) -> None: ...
    def url(self) -> str: ...
    def load_contacts(self) -> list[dict[str, str]]: ...
    def save_contacts(self, rows: list[dict[str, str]]) -> dict: ...
    def load_contact_state(self) -> list[dict[str, str]]: ...
    def save_contact_state(self, rows: list[dict[str, str]]) -> dict: ...


class MemoryStore:
    """In-memory stand-in with the same semantics as the Google Sheets store (incl. 'user' columns survive)."""

    def __init__(self, registry_rows: list[dict[str, str]] | None = None) -> None:
        self.master: dict[str, dict[str, str]] = {}
        self.views: dict[str, list[list[str]]] = {}
        self.stats: list[list[str]] = []
        self.logs: list[list[str]] = []
        self.registry: list[dict[str, str]] = registry_rows or []
        self.ai_cache: list[list[str]] = []
        self.run_history: list[list[str]] = []
        self.contacts: dict[str, dict[str, str]] = {}
        self.contact_state: dict[str, dict[str, str]] = {}
        self._run_no = 0
        self.writes = 0

    def prepare(self) -> None:
        return None

    def load_master(self) -> list[dict[str, str]]:
        return [dict(r) for r in self.master.values()]

    def save_master(self, jobs: list[Job]) -> dict:
        changed = 0
        for j in jobs:
            rec = j.to_record()
            old = self.master.get(j.internal_id)
            if old:                       # user-owned columns are never overwritten by the program
                for c in MANUAL_COLUMNS:
                    rec[c] = old.get(c, rec[c])
                for c in WRITE_ONCE_COLUMNS:  # Run Date: once set, never changed
                    if old.get(c):
                        rec[c] = old[c]
            if old != rec:
                changed += 1
            self.master[j.internal_id] = rec
        self.writes += 1
        return {"rows": len(jobs), "changed": changed}

    def write_views(self, views: dict[str, list[list[str]]]) -> None:
        self.views = views

    def load_registry_rows(self) -> list[dict[str, str]]:
        return [dict(r) for r in self.registry]

    def add_registry_names(self, names: list[str], today: str, info: dict | None = None) -> int:
        have = {k for r in self.registry for k in company_keys(r.get("Company Name") or r.get("Company", ""))}
        n = 0
        for name in names:
            keys = company_keys(name)
            if keys and not any(k in have for k in keys):
                extra = (info or {}).get(keys[0], {})
                self.registry.append({"Company": name, "Company Name": name, "Normalised Company Name": keys[0], "Classification": "", "Last Updated": today,
                                      "Verification Status": "Unverified", "Suggested Classification": extra.get("suggested", "")})
                have.update(keys)
                n += 1
        return n

    def next_run_number(self) -> int:
        self._run_no += 1
        return self._run_no

    def append_run_history(self, rows: list[list[str]]) -> None:
        self.run_history.extend([list(r) for r in rows])

    def validate_structure(self, check_ai_cache: bool = False) -> list[str]:
        return list(getattr(self, "structure_problems", []))

    def load_recent_stats(self, limit: int = 600) -> list[list[str]]:
        return [list(r) for r in self.stats[-limit:]]

    def load_recent_alerts(self, limit: int = 400) -> list[list[str]]:
        return [list(r) for r in self.logs[-limit:] if len(r) > 2 and r[2] == "alert"]

    def load_ai_cache(self) -> list[dict[str, str]]:
        from processing.ai_cache import CACHE_HEADERS
        return [dict(zip(CACHE_HEADERS, r)) for r in self.ai_cache]

    def save_ai_cache(self, rows: list[list[str]]) -> None:
        self.ai_cache = [list(r) for r in rows]

    def append_stats(self, rows: list[list[str]]) -> None:
        self.stats.extend(rows)

    def append_logs(self, rows: list[list[str]]) -> None:
        self.logs.extend(rows)

    def mark_reported(self, marks: dict[str, tuple[str, str]]) -> None:
        for jid, (h, d) in marks.items():
            if jid in self.master:
                self.master[jid]["Last Reported Hash"] = h
                self.master[jid]["Last Reported Date"] = d

    def url(self) -> str:
        return "(in-memory demo store)"

    def load_contacts(self) -> list[dict[str, str]]:
        return [dict(r) for r in self.contacts.values()]

    def save_contacts(self, rows: list[dict[str, str]]) -> dict:
        new = 0
        for r in rows:                                   # upsert by id; nothing is ever deleted; custom columns survive
            old = self.contacts.get(r["Contact Record ID"])
            new += old is None
            self.contacts[r["Contact Record ID"]] = {**(old or {}), **r}
        return {"rows": len(rows), "new": new}

    def load_contact_state(self) -> list[dict[str, str]]:
        return [dict(r) for r in self.contact_state.values()]

    def save_contact_state(self, rows: list[dict[str, str]]) -> dict:
        for r in rows:
            self.contact_state[r["Company ID"]] = {**self.contact_state.get(r["Company ID"], {}), **r}
        return {"rows": len(rows)}

    # ---- convenience for the demo command
    def export_csv(self, folder: Path) -> list[Path]:
        """Offline demo output: the same FOUR tabs as the real workbook (Jobs, Company Registry, Run History) as CSV files."""
        folder.mkdir(parents=True, exist_ok=True)
        written = []

        def dump(name: str, headers: list[str], rows: list[list[str]]) -> None:
            p = folder / f"{name}.csv"
            with p.open("w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(headers)
                w.writerows(rows)
            written.append(p)

        dump("Jobs", S.JOBS_HEADERS, [[rec.get(c, "") for c in S.JOBS_COLUMNS] for rec in self.master.values()])
        dump("Company Registry", S.NEW_REGISTRY_HEADERS, [[r.get(h, r.get({"Company Name": "Company"}.get(h, h), "")) for h in S.NEW_REGISTRY_HEADERS]
                                                          for r in self.registry])
        dump("Run History", S.RUN_HEADERS, self.run_history)
        dump("Decision Makers", S.DM_HEADERS, [[r.get(h, "") for h in S.DM_HEADERS] for r in self.contacts.values()])
        return written
