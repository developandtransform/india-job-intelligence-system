"""One-time, SAFE migration of the legacy 16-tab workbook to the four-tab layout.

Design rules (see docs/MIGRATION.md)
  * No tab and no job row is ever deleted. The legacy job/statistics tabs (All Jobs, the view tabs, Source Statistics, System Logs)
    are not modified at all - they are only HIDDEN afterwards and remain in the spreadsheet as an in-sheet backup.
  * The ONE in-place rewrite is the Company Registry (it has no hidden copy). It is written with a SINGLE overwrite request that
    covers every old cell (new rows + blanks over the leftover old cells) - there is no separate "clear" step, so there is no moment
    at which the live registry is empty because of this program. AI Cache is only hidden.
  * A preview (dry run) is the default. Applying needs ``--apply --confirm MIGRATE`` and first writes a local backup (every tab as
    CSV + a manifest with row counts and SHA-256 checksums); if the backup cannot be written nothing is changed.
  * A journal file next to the backup records the phase and SHA-256 fingerprints of the ORIGINAL and the PLANNED registry. A re-run
    classifies the live registry as original / migrated / anything else; "anything else" (empty, partial, edited by someone) is
    NEVER treated as the original: it blocks, and the registry is restored from the verified backup CSV with ``--restore-registry``.
  * Idempotent for the states the program can recognise: running it again adds nothing it already added. Jobs are matched on the
    stable Internal Job ID. Conflicting or unplaceable registry data blocks the migration (``plan.blocking``).
  * The plan is computed by PURE functions (``build_plan``) from the values of the legacy tabs, so it is fully testable offline.
"""
from __future__ import annotations

import csv
import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.models import MANUAL_COLUMNS, MASTER_COLUMNS
from core.textutil import company_keys
from integrations import sheet_schema as S
from processing.company_verification import CompanyRegistry, REGISTRY_ALIASES

log = logging.getLogger("migration")
CONFIRM_WORD = "MIGRATE"
RESTORE_WORD = "RESTORE"
LEGACY_VIEW_TABS = ["New Today", "Strong Matches", "Possible Matches", "Paid Internships", "Salary Undisclosed", "Salary Verification Required",
                    "Company Verification Required", "Experience Verification Required", "Location Verification Required", "Applied", "Rejected and Closed"]
DEFAULT_APP_STATUS = {"", "New"}
# the tab titles that Excel/older exports cut at 31 characters are matched by prefix so a file export can be previewed too
def _find(values: dict[str, list[list[str]]], title: str) -> list[list[str]] | None:
    if title in values:
        return values[title]
    for k, v in values.items():
        if len(k) == 31 and title.startswith(k):
            return v
    return None


def _records(rows: list[list[str]] | None) -> list[dict[str, str]]:
    if not rows:
        return []
    header = [str(h).strip() for h in rows[0]]
    out = []
    for r in rows[1:]:
        if not any(str(c).strip() for c in r):
            continue
        out.append({h: (str(r[i]).strip() if i < len(r) else "") for i, h in enumerate(header) if h})
    return out


class MigrationBlocked(RuntimeError):
    """The Company Registry holds information that cannot be carried over without choosing between conflicting values.
    Nothing was changed; resolve the listed rows in the sheet and run the preview again."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = list(problems)
        super().__init__("Migration blocked: %d unresolved Company Registry problem(s)" % len(problems))


@dataclass
class MigrationPlan:
    jobs: dict[str, dict[str, str]] = field(default_factory=dict)          # canonical records keyed by Internal Job ID (final content of Jobs)
    existing_job_ids: set[str] = field(default_factory=set)                # already in the Jobs tab (a re-run)
    manual_updates: list[tuple[str, str, str, str]] = field(default_factory=list)   # (job id, column, new value, from tab) for rows already in Jobs
    registry: list[dict[str, str]] = field(default_factory=list)           # final Company Registry rows (new header names)
    registry_changed: bool = False
    registry_columns: list[str] = field(default_factory=list)              # final registry header: the new schema + any custom columns of the old sheet
    blocking: list[str] = field(default_factory=list)                      # registry problems that forbid --apply until YOU resolve them in the sheet
    live_registry_fingerprint: str = ""                                    # fingerprint of the registry exactly as it is in the sheet NOW
    live_registry_rows: int = 0                                            # populated company rows in the sheet NOW
    planned_registry_fingerprint: str = ""                                 # fingerprint of the registry this plan will write
    run_rows: list[list[str]] = field(default_factory=list)                # Run History records to append (empty if already migrated)
    counts: dict[str, int] = field(default_factory=dict)                   # data rows found per legacy tab
    stats: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)

    @property
    def jobs_to_add(self) -> list[str]:
        return [i for i in self.jobs if i not in self.existing_job_ids]

    def summary(self) -> list[str]:
        st = self.stats
        lines = ["Rows found in the existing workbook (data rows, blank formatted rows ignored):"]
        lines += [f"  {t:<36} {n}" for t, n in self.counts.items()]
        if self.blocking:
            lines += ["", f"MIGRATION BLOCKED - {len(self.blocking)} Company Registry problem(s) must be resolved by you first. The registry is rewritten in "
                          "place, so the program refuses to choose between conflicting values or to drop populated data:"]
            lines += [f"  BLOCKING: {b}" for b in self.blocking]
            lines += ["  -> fix these rows/columns in the 'Company Registry' tab (keep one value, or move the other into Notes), then run the preview again.", ""]
        lines += [
            "", "What the migration will do:",
            f"  Jobs tab: {len(self.jobs)} unique jobs in total; {len(self.jobs_to_add)} to add now, {len(self.existing_job_ids)} already there",
            f"    from 'All Jobs': {st.get('from_all_jobs', 0)}   recovered from the view tabs only: {st.get('from_views_only', 0)}",
            f"    duplicate Job ID rows merged: {st.get('duplicate_rows', 0)}   rows without a Job ID: {st.get('no_id_rows', 0)}",
            f"    application status / dates / notes carried over: {st.get('manual_carried', 0)}   adopted from view tabs: {st.get('manual_adopted', 0)}",
            f"  Company Registry: {len(self.registry)} companies ({st.get('registry_duplicates', 0)} duplicate spellings merged without conflict, "
            f"custom columns kept: {', '.join(self.registry_columns[len(S.NEW_REGISTRY_HEADERS):]) or 'none'}, "
            f"{st.get('registry_suggestions', 0)} unconfirmed seed suggestions added) - will {'be rewritten' if self.registry_changed else 'stay as it is'}",
            f"  Run History: {len(self.run_rows)} records from 'Source Statistics' / alerts ({st.get('legacy_runs', 0)} past runs)",
            "  Dashboard + 11 filter views: will be created; legacy tabs will be HIDDEN (not deleted)", ]
        for c in self.conflicts[:10]:
            lines.append(f"  CONFLICT (kept the 'All Jobs' value): {c}")
        for w in self.warnings[:15]:
            lines.append(f"  WARNING: {w}")
        return lines


def _trim(rows: list[list[str]]) -> list[list[str]]:
    """Rows without trailing blank cells/rows, for comparing what was written with what is read back."""
    out = []
    for r in rows:
        r = [str(c) for c in r]
        while r and r[-1] == "":
            r.pop()
        out.append(r)
    while out and not out[-1]:
        out.pop()
    return out


def registry_fingerprint(rows: list[dict[str, str]]) -> str:
    """Order-independent SHA-256 of the populated cells of registry rows (canonical column names). Two registries with the same
    populated content have the same fingerprint; an empty or partly written registry never matches a non-empty one."""
    items = sorted(json.dumps(sorted((k, v) for k, v in r.items() if v), ensure_ascii=False) for r in rows)
    return hashlib.sha256("\n".join(items).encode("utf-8")).hexdigest()


JOURNAL_NAME = "migration-journal.json"
OPEN_PHASES_DONE = {"complete"}


def _merge_blank(dst: dict[str, str], src: dict[str, str]) -> None:
    for k, v in src.items():
        if v and not dst.get(k):
            dst[k] = v


def _jobs_from_tab(rows: list[list[str]] | None, canonical_headers: bool) -> list[dict[str, str]]:
    recs = _records(rows)
    if not canonical_headers:
        recs = [{S.canonical(k): v for k, v in r.items()} for r in recs]
    return recs


def build_plan(values: dict[str, list[list[str]]], today: str, now: datetime | None = None) -> MigrationPlan:
    """Pure: from the values of every existing tab to the exact content of the new tabs."""
    plan = MigrationPlan()
    now = now or datetime.now(timezone.utc)
    for t in [S.TAB_ALL, *LEGACY_VIEW_TABS, "Source Statistics", "System Logs", S.TAB_REGISTRY, S.TAB_AI_CACHE, S.TAB_JOBS, S.TAB_RUNS]:
        rows = _find(values, t)
        if rows is not None:
            plan.counts[t] = len(_records(rows))
    st = plan.stats
    st.update({"from_all_jobs": 0, "from_views_only": 0, "duplicate_rows": 0, "no_id_rows": 0, "manual_carried": 0, "manual_adopted": 0})

    # ---- 1. jobs: existing 'Jobs' tab (a re-run) wins, then the legacy 'All Jobs', then the view tabs
    existing = _jobs_from_tab(_find(values, S.TAB_JOBS), canonical_headers=False)
    for r in existing:
        if r.get("Internal Job ID"):
            plan.jobs[r["Internal Job ID"]] = {c: r.get(c, "") for c in MASTER_COLUMNS}
            plan.existing_job_ids.add(r["Internal Job ID"])
    legacy = _jobs_from_tab(_find(values, S.TAB_ALL), canonical_headers=True)
    seen_legacy: dict[str, dict[str, str]] = {}
    for r in legacy:
        jid = r.get("Internal Job ID", "")
        if not jid:
            st["no_id_rows"] += 1
            plan.warnings.append(f"an 'All Jobs' row without Internal Job ID was not migrated: {r.get('Job Title', '?')} / {r.get('Company', '?')} "
                                 "(it stays in the hidden legacy tab)")
            continue
        if jid in seen_legacy:                                  # duplicate row of the same job: merge, never drop information
            st["duplicate_rows"] += 1
            _merge_blank(seen_legacy[jid], r)
            if r.get("Application Status") not in DEFAULT_APP_STATUS and seen_legacy[jid].get("Application Status") in DEFAULT_APP_STATUS:
                seen_legacy[jid]["Application Status"] = r["Application Status"]
            continue
        seen_legacy[jid] = {c: r.get(c, "") for c in MASTER_COLUMNS}
    for jid, rec in seen_legacy.items():
        if jid in plan.jobs:                                    # already migrated: only manual fields that are still at their default are adopted
            for col in MANUAL_COLUMNS:
                cur, old = plan.jobs[jid].get(col, ""), rec.get(col, "")
                default = cur in DEFAULT_APP_STATUS if col == "Application Status" else not cur
                if old and old not in (DEFAULT_APP_STATUS if col == "Application Status" else {""}) and default:
                    plan.jobs[jid][col] = old
                    plan.manual_updates.append((jid, col, old, S.TAB_ALL))
        else:
            plan.jobs[jid] = rec
            st["from_all_jobs"] += 1
            st["manual_carried"] += sum(1 for c in MANUAL_COLUMNS if rec.get(c) and rec.get(c) not in DEFAULT_APP_STATUS)
    for tab in LEGACY_VIEW_TABS:
        for r in _jobs_from_tab(_find(values, tab), canonical_headers=True):
            jid = r.get("Internal Job ID", "")
            if not jid:
                continue
            if jid not in plan.jobs:                            # a job that ONLY exists in a view tab: rebuild it from the view columns
                plan.jobs[jid] = {c: r.get(c, "") for c in MASTER_COLUMNS}
                plan.jobs[jid]["Application Status"] = plan.jobs[jid].get("Application Status") or "New"
                plan.jobs[jid]["Job Status"] = plan.jobs[jid].get("Job Status") or "Active"
                st["from_views_only"] += 1
                plan.warnings.append(f"job {jid} existed only in tab '{tab}': rebuilt from the view columns (it will be re-evaluated on the next run)")
                continue
            va, ja = r.get("Application Status", ""), plan.jobs[jid].get("Application Status", "")
            if va not in DEFAULT_APP_STATUS:
                if ja in DEFAULT_APP_STATUS:
                    plan.jobs[jid]["Application Status"] = va
                    st["manual_adopted"] += 1
                    if jid in plan.existing_job_ids:
                        plan.manual_updates.append((jid, "Application Status", va, tab))
                elif ja != va:
                    plan.conflicts.append(f"{jid}: status '{ja}' in the master vs '{va}' in tab '{tab}'")

    seed = CompanyRegistry()
    seed.load_seed()
    # ---- 2. company registry. It is rewritten IN PLACE, so nothing populated may be lost: duplicates are merged only when their
    #         non-empty values agree; any conflict, custom column or unusable row BLOCKS the migration (plan.blocking).
    reg_raw = _find(values, S.TAB_REGISTRY) or []
    header = [str(h).strip() for h in reg_raw[0]] if reg_raw else []
    canon = [REGISTRY_ALIASES.get(h, h) for h in header]
    seen_h: set[str] = set()
    for h in canon:
        if h and h in seen_h:
            plan.blocking.append(f"Company Registry has the column '{h}' twice (old and new spelling count as the same column): merge or rename one")
        seen_h.add(h)
    extra: list[str] = []
    for h in canon:
        if h and h not in S.NEW_REGISTRY_HEADERS and h not in extra:
            extra.append(h)
    plan.registry_columns = [*S.NEW_REGISTRY_HEADERS, *extra]
    fields = plan.registry_columns
    blank_cols = [i for i, h in enumerate(header) if not h]
    merged: dict[str, dict[str, str]] = {}
    order: list[str] = []
    rownums: dict[int, list[int]] = {}
    reg_rows: list[dict[str, str]] = []                      # every populated row, as read (canonical header names)
    for rownum, row in enumerate(reg_raw[1:], start=2):
        if not any(str(c).strip() for c in row):
            continue
        if any(i < len(row) and str(row[i]).strip() for i in blank_cols) or (len(row) > len(header) and any(str(c).strip() for c in row[len(header):])):
            plan.blocking.append(f"Company Registry row {rownum}: has data in a column without a header: give the column a header (it is kept as a custom column) or clear it")
        r = {canon[i]: str(row[i]).strip() for i in range(min(len(row), len(header))) if canon[i]}
        reg_rows.append(r)
        name = r.get("Company Name", "")
        keys = company_keys(name)
        if not keys:
            filled = ", ".join(f"{k}={v!r}" for k, v in r.items() if v)[:160]
            plan.blocking.append(f"Company Registry row {rownum}: no usable company name but other data ({filled}): add the name or delete the row")
            continue
        hit = next((merged[k] for k in keys if k in merged), None)
        if hit is None:
            rec = {h: r.get(h, "") for h in fields}
            rec["Normalised Company Name"] = keys[0]
            merged[keys[0]] = rec
            for k in keys[1:]:
                merged[k] = rec
            order.append(keys[0])
            rownums[id(rec)] = [rownum]
            continue
        st["registry_duplicates"] = st.get("registry_duplicates", 0) + 1
        rownums[id(hit)].append(rownum)
        where = "rows " + ", ".join(str(n) for n in rownums[id(hit)]) + " (one company)"
        for f in fields:
            if f == "Normalised Company Name":                # derived from the name: recomputed, never a source of data
                continue
            new, old = r.get(f, ""), hit.get(f, "")
            if not new or old.strip().casefold() == new.strip().casefold():
                continue
            if not old:
                hit[f] = new
            elif f == "Notes":
                hit[f] = f"{old} | {new}"
            elif f == "Company Name":                         # another spelling of the same company: kept in Notes
                hit["Notes"] = (hit.get("Notes", "") + f" | also listed as: {new}").strip(" |")
            elif f == "Last Updated":                         # keep the later date, preserve the earlier one in Notes
                early, late = sorted([old, new])
                hit[f] = late
                hit["Notes"] = (hit.get("Notes", "") + f" | earlier Last Updated: {early}").strip(" |")
            else:
                plan.blocking.append(f"Company Registry {where}, '{hit['Company Name']}' / '{name}': '{f}' conflicts - {old!r} vs {new!r}")
    for k in order:
        rec = merged[k]
        if not rec["Verification Status"]:
            rec["Verification Status"] = "Unverified"
        if not rec["Classification"] and not rec["Suggested Classification"]:
            s_ = seed.lookup(rec["Company Name"])
            if s_ is not None and s_.classification:
                rec["Suggested Classification"] = s_.classification
                st["registry_suggestions"] = st.get("registry_suggestions", 0) + 1
    plan.registry = [merged[k] for k in order]
    plan.stats.setdefault("registry_duplicates", 0)
    plan.stats.setdefault("registry_suggestions", 0)
    current = [{h: r.get(h, "") for h in fields} for r in reg_rows]
    plan.registry_changed = bool(reg_rows) and (header != fields or plan.registry != current)
    plan.live_registry_rows = len(reg_rows)
    plan.live_registry_fingerprint = registry_fingerprint(reg_rows)
    plan.planned_registry_fingerprint = registry_fingerprint(plan.registry)

    # ---- 3. run history from Source Statistics (+ alert records from System Logs). Skipped when it was migrated before.
    already = any(r.get("Run ID", "").startswith("legacy-") for r in _records(_find(values, S.TAB_RUNS)))
    if not already:
        plan.run_rows = _legacy_run_rows(_records(_find(values, "Source Statistics")), _records(_find(values, "System Logs")), plan.stats)
    return plan


def _legacy_run_rows(stats: list[dict[str, str]], logs: list[dict[str, str]], st: dict) -> list[list[str]]:
    H = S.RUN_HEADERS
    groups: dict[tuple[str, str], list[dict[str, str]]] = {}
    for r in stats:
        if r.get("Connector") != "AI":
            groups.setdefault((r.get("Run Date", ""), r.get("Run Time (UTC)", "")), []).append(r)
    for r in stats:                       # AI rows are stamped a few seconds after the connectors: attach them to that run
        if r.get("Connector") == "AI":
            cands = sorted(k for k in groups if k[0] == r.get("Run Date", "") and k[1] <= r.get("Run Time (UTC)", ""))
            cands = cands or sorted(k for k in groups if k[0] == r.get("Run Date", ""))
            groups.setdefault(cands[-1] if cands else (r.get("Run Date", ""), r.get("Run Time (UTC)", "")), []).append(r)
    rows: list[list[str]] = []
    run_no = 0

    def row(n: int, rtype: str, source: str, date: str, **kw: str) -> list[str]:
        x = [""] * len(H)
        x[0], x[1], x[3] = str(n), rtype, date
        x[H.index("Source")] = source
        x[H.index("Key")] = f"{n}|{'Run' if rtype == 'Run' else source}"
        for k, v in kw.items():
            x[H.index(k)] = v
        return x

    for (date, time_), grp in sorted(groups.items()):
        run_no += 1
        conn = [g for g in grp if g.get("Connector") != "AI"]
        fetched = sum(int(float(g.get("Jobs Fetched") or 0)) for g in conn)
        newj = sum(int(float(g.get("New Jobs") or 0)) for g in conn)
        statuses = {g.get("Status", "") for g in conn if g.get("Status") != "skipped"}
        status = "Failed" if statuses == {"failed"} else ("Success" if statuses <= {"ok", ""} else "Partial")
        errors = sum(int(float(g.get("Errors") or 0)) for g in conn)
        spend = sum(float(g.get("Cost USD") or 0) for g in conn)
        rows.append(row(run_no, "Run", "", date, **{"Run ID": f"legacy-{date.replace('-', '')}-{time_.replace(':', '')}", "Start Time (UTC)": time_,
                                                    "Run Status": status, "Jobs Fetched": str(fetched), "New Jobs": str(newj),
                                                    "Errors": str(errors), "Apify Spend (USD)": f"{spend:.4f}", "Email Status": "n/a (migrated)",
                                                    "Error Summary": "migrated from Source Statistics"}))
        for g in grp:
            src = g.get("Connector", "")
            if g.get("Connector") == "AI":
                src = "ai" if g.get("Source") == "summary" else f"ai:{g.get('Source')}"
            rows.append(row(run_no, "Connector" if g.get("Source") in ("summary",) or g.get("Connector") != "AI" else "Source", src, date, **{
                "Run Status": {"ok": "OK", "partial": "Partial", "failed": "Failed", "skipped": "Skipped"}.get(g.get("Status", ""), g.get("Status", "").title()),
                "Jobs Fetched": g.get("Jobs Fetched", ""), "New Jobs": g.get("New Jobs", ""), "Requests": g.get("Requests", ""),
                "Errors": g.get("Errors", ""), "Duration (s)": g.get("Seconds", ""), "Apify Spend (USD)": g.get("Cost USD", ""),
                "Start Time (UTC)": time_, "Error Summary": (f"sources: {g.get('Source', '')}. " + g.get("Notes", ""))[:300]}))
    st["legacy_runs"] = run_no
    for lg in logs:                                              # alert records keep alert de-duplication working after the switch
        if lg.get("Component") == "alert":
            ts = lg.get("Timestamp (UTC)", "")
            d, _, t = ts.partition(" ")
            x = [""] * len(H)
            x[0], x[1], x[3], x[4] = str(max(run_no, 1)), "Alert", d, t
            x[H.index("Error Summary")] = lg.get("Message", "")[:300]
            x[H.index("Key")] = f"{max(run_no, 1)}|alert:{hashlib.sha1(lg.get('Message', '').encode()).hexdigest()[:8]}"
            rows.append(x)
    return rows


def seed_suggestion_updates(registry_values: list[list[str]]) -> list[tuple[int, int, str]]:
    """(row, column, suggestion) for registry rows with no Classification and no suggestion whose name matches the bundled seed.
    A suggestion never decides eligibility: it only counts after you set Verification Status = Verified."""
    if not registry_values:
        return []
    header = [REGISTRY_ALIASES.get(str(h).strip(), str(h).strip()) for h in registry_values[0]]
    if "Suggested Classification" not in header or "Company Name" not in header:
        return []
    seed = CompanyRegistry()
    seed.load_seed()
    ci, si, ni = header.index("Classification") if "Classification" in header else -1, header.index("Suggested Classification"), header.index("Company Name")
    out = []
    for i, r in enumerate(registry_values[1:], start=2):
        r = r + [""] * (len(header) - len(r))
        if r[ni] and not (r[ci] if ci >= 0 else "") and not r[si]:
            rec = seed.lookup(r[ni])
            if rec is not None and rec.classification:
                out.append((i, si + 1, rec.classification))
    return out


# ------------------------------------------------------------------------------------------------ backup / validation
def write_backup(values: dict[str, list[list[str]]], folder: Path) -> Path:
    """Every tab as CSV + manifest.json (data rows and SHA-256 per file). Raises if anything cannot be written."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out = Path(folder) / f"sheet-backup-{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, dict[str, Any]] = {}
    for title, rows in values.items():
        safe = "".join(ch if ch.isalnum() or ch in " -_" else "_" for ch in title)
        p = out / f"{safe}.csv"
        with p.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(rows)
        manifest[title] = {"file": p.name, "rows_including_header": len(rows), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if not manifest:
        raise RuntimeError("backup would be empty")
    return out


def validate(plan: MigrationPlan, jobs_values: list[list[str]], registry_values: list[list[str]], run_values: list[list[str]]) -> list[str]:
    """Compare what is NOW in the sheet with the plan. Returns problems (empty list = migration verified)."""
    problems: list[str] = []
    got = {r.get("Internal Job ID", ""): r for r in _jobs_from_tab(jobs_values, canonical_headers=False) if r.get("Internal Job ID")}
    missing = [i for i in plan.jobs if i not in got]
    if missing:
        problems.append(f"{len(missing)} job(s) missing from Jobs, e.g. {missing[:3]}")
    if len(got) != len(plan.jobs) and not missing:
        problems.append(f"Jobs has {len(got)} unique jobs, expected {len(plan.jobs)}")
    rows_total = sum(1 for r in jobs_values[1:] if any(str(c).strip() for c in r))
    if rows_total != len(got):
        problems.append(f"Jobs has {rows_total} rows but {len(got)} unique Job IDs: duplicates exist")
    for jid, rec in plan.jobs.items():
        g = got.get(jid)
        if not g:
            continue
        for col in MANUAL_COLUMNS:
            if rec.get(col) and g.get(col, "") != rec[col]:
                problems.append(f"manual field '{col}' of job {jid} differs after migration")
                break
    if plan.registry:
        rows = [{REGISTRY_ALIASES.get(k, k): v for k, v in r.items()} for r in _records(registry_values)]
        by_key = {k: r for r in rows for k in company_keys(r.get("Company Name", ""))}
        lost = [r["Company Name"] for r in plan.registry if not any(k in by_key for k in company_keys(r["Company Name"]))]
        if lost:
            problems.append(f"{len(lost)} compan(ies) missing from the registry, e.g. {lost[:3]}")
        changed = 0
        for rec in plan.registry:
            got = next((by_key[k] for k in company_keys(rec["Company Name"]) if k in by_key), None)
            if got and any(v and got.get(f, "") != v for f, v in rec.items()):
                changed += 1
        if changed:
            problems.append(f"{changed} registry row(s) differ from the plan after writing (a populated value was lost or altered)")
    if plan.run_rows and not any(r and str(r[0]).strip().isdigit() for r in run_values[1:]):
        problems.append("Run History is empty after migration")
    return problems


# ---------------------------------------------------------------------------------------------------------- applier
class Migrator:
    """Applies a plan to a connected ``GoogleSheetsStore``. Every write goes through the store's retrying helpers."""

    def __init__(self, store: Any, backup_dir: Path | str = "migration_backup") -> None:
        self.store, self.backup_dir = store, Path(backup_dir)

    def read_all(self) -> dict[str, list[list[str]]]:
        st = self.store
        if st.sh is None:
            st.connect()
        return {t: st._retry_call(w.get_all_values) for t, w in st.ws.items()}

    # ------------------------------------------------------------------------------------------------ journal / state
    def journal_path(self) -> Path:
        return self.backup_dir / JOURNAL_NAME

    def load_journal(self) -> dict[str, Any] | None:
        try:
            j = json.loads(self.journal_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        sheet_id = getattr(getattr(self.store, "s", None), "google_sheet_id", "")
        return j if isinstance(j, dict) and j.get("sheet_id", sheet_id) == sheet_id else None

    def _journal(self, phase: str, **extra: Any) -> None:
        j = self.load_journal() or {}
        j.update(extra)
        j["phase"] = phase
        j["updated_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        j["sheet_id"] = getattr(getattr(self.store, "s", None), "google_sheet_id", "")
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.journal_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(j, indent=2), encoding="utf-8")
        tmp.replace(self.journal_path())

    def _registry_state_blocks(self, plan: MigrationPlan, accept_empty: bool) -> None:
        """A rerun must never treat an empty or partly written registry as the original. With a journal of an unfinished migration
        the live registry must match the ORIGINAL or the PLANNED fingerprint; without one an empty registry is refused."""
        j = self.load_journal()
        reg = (j or {}).get("registry") or {}
        if j and j.get("phase") not in OPEN_PHASES_DONE and reg:
            live = plan.live_registry_fingerprint
            if live not in (reg.get("original_fingerprint"), reg.get("planned_fingerprint")):
                folder = j.get("backup_folder", "<backup folder>")
                plan.blocking.append(
                    f"An earlier migration stopped at phase '{j.get('phase')}' and the Company Registry in the sheet now has {plan.live_registry_rows} "
                    f"company row(s), matching neither the original ({reg.get('original_rows')} rows) nor the migrated version "
                    f"({reg.get('planned_rows')} rows). It must NOT be treated as the original. Restore the original from the verified backup:  "
                    f"python main.py migrate-sheet --restore-registry \"{folder}\"   (preview), then add  --apply --confirm {RESTORE_WORD}")
            return
        if plan.live_registry_rows == 0 and plan.jobs and not accept_empty:
            plan.blocking.append(
                "The Company Registry has no company rows although the workbook holds jobs. This can be the result of an interrupted migration or "
                "an accidental clear, and an empty registry is never assumed to be the original. Restore it from a backup:  python main.py "
                f"migrate-sheet --restore-registry <backup folder>  (--apply --confirm {RESTORE_WORD}). If the registry really was empty, "
                "re-run with --accept-empty-registry.")

    def preview(self, today: str, accept_empty_registry: bool = False) -> tuple[MigrationPlan, dict[str, list[list[str]]]]:
        values = self.read_all()
        if S.TAB_ALL not in values and S.TAB_JOBS not in values:
            raise RuntimeError("Neither an 'All Jobs' tab nor a 'Jobs' tab exists: nothing to migrate. Run the normal daily job instead; it creates the four tabs.")
        plan = build_plan(values, today)
        self._registry_state_blocks(plan, accept_empty_registry)
        return plan, values

    # ------------------------------------------------------------------------------------------------ restore
    def restore_registry(self, backup_folder: Path | str, confirm: str | None = None) -> dict[str, Any]:
        """Put the ORIGINAL Company Registry back from a migration backup. ``confirm=None`` only reports what would happen.
        The CSV is verified against manifest.json (SHA-256) first; the write is ONE overwrite request covering every cell currently
        in use, and the result is read back and compared."""
        st = self.store
        folder = Path(backup_folder)
        man = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        entry = man.get("Company Registry")
        if not entry:
            raise RuntimeError(f"{folder}: the backup has no 'Company Registry' entry")
        f = folder / entry["file"]
        if hashlib.sha256(f.read_bytes()).hexdigest() != entry["sha256"]:
            raise RuntimeError(f"{f.name} does not match the checksum in manifest.json: the backup file was changed or damaged; not used")
        with f.open(newline="", encoding="utf-8") as fh:
            rows = [r for r in csv.reader(fh)]
        if st.sh is None:
            st.connect()
        ws = st.ws[S.TAB_REGISTRY]
        live = st._retry_call(ws.get_all_values)
        info = {"backup_rows": max(0, len(rows) - 1), "live_rows_now": max(0, len(live) - 1), "restored": False}
        if confirm is None:
            return info
        if confirm != RESTORE_WORD:
            raise PermissionError(f"Refusing to restore: pass --confirm {RESTORE_WORD} together with --apply.")
        st._guard("restore the Company Registry")
        self._overwrite_registry(ws, rows, live)
        back = st._retry_call(ws.get_all_values)
        if _trim(back) != _trim(rows):
            raise RuntimeError("The registry read back after the restore does not equal the backup CSV; do NOT continue - use File > Version history")
        self._journal("registry_restored", restored_from=str(folder))
        info["restored"] = True
        return info

    def _overwrite_registry(self, ws: Any, data: list[list[str]], old: list[list[str]]) -> None:
        """ONE write of the whole registry: the new content padded with blanks so that every cell the old content used is overwritten.
        Deliberately no ``clear()``: there is no instant at which this program leaves the live registry empty."""
        st = self.store
        n_rows = max(len(data), len(old))
        n_cols = max(max((len(r) for r in data), default=0), max((len(r) for r in old), default=0))
        block = [list(r) + [""] * (n_cols - len(r)) for r in data] + [[""] * n_cols for _ in range(n_rows - len(data))]
        if ws.col_count < n_cols:
            st._retry_call(ws.add_cols, n_cols - ws.col_count)
        if ws.row_count < n_rows + 50:
            st._retry_call(ws.add_rows, n_rows + 50 - ws.row_count)
        st._retry_call(ws.update, range_name="A1", values=block, value_input_option="RAW")

    def apply(self, plan: MigrationPlan, values: dict[str, list[list[str]]], confirm: str) -> list[str]:
        if confirm != CONFIRM_WORD:
            raise PermissionError(f"Refusing to change the spreadsheet: pass --confirm {CONFIRM_WORD} together with --apply.")
        if plan.blocking:                                          # before the backup and before any write
            raise MigrationBlocked(plan.blocking)
        st = self.store
        st._guard("migrate the workbook")
        backup = write_backup(values, self.backup_dir)          # raises (and nothing is changed) if the backup fails
        log.info("Backup written to %s", backup)
        self._journal("backup_written", backup_folder=str(backup), started_utc=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                      registry={"original_fingerprint": plan.live_registry_fingerprint, "original_rows": plan.live_registry_rows,
                                "planned_fingerprint": plan.planned_registry_fingerprint, "planned_rows": len(plan.registry)})
        # tabs: create the new ones (never touching an existing tab's data)
        want = [t for t in (S.TAB_DASHBOARD, S.TAB_JOBS, S.TAB_RUNS) if t not in st.ws]
        if want:
            st._retry_call(st.sh.batch_update, {"requests": [{"addSheet": {"properties": {
                "title": t, "gridProperties": {"rowCount": max(1000, len(plan.jobs) + 500) if t == S.TAB_JOBS else 300,
                                               "columnCount": len(S.JOBS_HEADERS) if t == S.TAB_JOBS else 26}}}} for t in want]})
            st._refresh_worksheets()
        jobs_ws, runs_ws = st.ws[S.TAB_JOBS], st.ws[S.TAB_RUNS]
        # Jobs: header + only the jobs that are not there yet
        if not st._retry_call(jobs_ws.row_values, 1):
            st._retry_call(jobs_ws.update, range_name="A1", values=[S.JOBS_HEADERS], value_input_option="RAW")
        new_ids = plan.jobs_to_add
        if new_ids:
            first_free = len(st._retry_call(jobs_ws.col_values, 1)) + 1
            block = [[plan.jobs[i].get(c, "") for c in S.JOBS_COLUMNS] for i in new_ids]
            st._retry_call(jobs_ws.add_rows, max(0, first_free + len(block) - jobs_ws.row_count + 100))
            from gspread.utils import rowcol_to_a1
            for off in range(0, len(block), 400):
                part = block[off: off + 400]
                st._retry_call(jobs_ws.update, range_name=rowcol_to_a1(first_free + off, 1), values=part, value_input_option="RAW")
        for jid, col, val, _tab in plan.manual_updates:       # re-run: adopt manual values that are still at their default
            self._set_cell(jobs_ws, jid, col, val)
        # registry (same worksheet; header names upgraded, duplicates merged). ONE overwrite request, no clear (see _overwrite_registry).
        if plan.registry_changed:
            rw = st.ws[S.TAB_REGISTRY]
            cols = plan.registry_columns or S.NEW_REGISTRY_HEADERS
            data = [cols] + [[r.get(h, "") for h in cols] for r in plan.registry]
            self._journal("registry_write_started")
            self._overwrite_registry(rw, data, values.get(S.TAB_REGISTRY, []))
            self._journal("registry_written")
        # run history
        if not st._retry_call(runs_ws.row_values, 1):
            st._retry_call(runs_ws.update, range_name="A1", values=[S.RUN_HEADERS], value_input_option="RAW")
        if plan.run_rows:
            st._retry_call(runs_ws.append_rows, plan.run_rows, value_input_option="RAW")
        st._refresh_worksheets()
        # layout: formats, validation, filter views, dashboard, hidden AI cache, tab order; then hide (never delete) the legacy tabs
        st.apply_layout()
        hide = [{"updateSheetProperties": {"properties": {"sheetId": st.ws[t].id, "hidden": True}, "fields": "hidden"}}
                for t in S.LEGACY_TABS if t in st.ws]
        st._batch(hide, "Hiding legacy tabs")
        # validation against what is really in the sheet now
        st._refresh_worksheets()
        problems = validate(plan, st._retry_call(st.ws[S.TAB_JOBS].get_all_values), st._retry_call(st.ws[S.TAB_REGISTRY].get_all_values),
                            st._retry_call(st.ws[S.TAB_RUNS].get_all_values))
        self._journal("complete" if not problems else "finished_with_validation_problems")
        return problems

    def _set_cell(self, ws: Any, jid: str, col: str, val: str) -> None:
        st = self.store
        header = [S.canonical(h) for h in st._retry_call(ws.row_values, 1)]
        if col not in header or "Internal Job ID" not in header:
            return
        ids = st._retry_call(ws.col_values, header.index("Internal Job ID") + 1)
        if jid in ids:
            from gspread.utils import rowcol_to_a1
            st._retry_call(ws.update, range_name=rowcol_to_a1(ids.index(jid) + 1, header.index(col) + 1), values=[[val]], value_input_option="RAW")
