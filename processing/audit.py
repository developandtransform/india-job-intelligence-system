"""Non-destructive eligibility audit of the records ALREADY in the Jobs sheet (v2.1.0).

Re-applies today's rules (the same engine as the daily run, no AI, no network) to each stored row on a COPY and reports which
records fail the current criteria. It changes nothing: no row is edited, archived or deleted - removal is a decision for you.
"""
from __future__ import annotations

import copy
import csv
from collections import Counter
from datetime import date
from pathlib import Path

from config.settings import Settings
from core.models import Job
from processing import categories as C
from processing.company_verification import CompanyRegistry
from processing.eligibility import EvalContext, evaluate_job

HEADERS = ["Sheet Row", "Job ID", "Job Title", "Company", "Run Date", "Stored Category", "Audit Verdict", "Current Category",
           "Failed Rules", "Open Verification Items", "Application Status", "Job Status", "Job URL"]
PASS, VERIFY, FAIL = "Eligible", "Needs verification", "FAILS current criteria"


def verdict_of(category: str) -> str:
    return PASS if C.is_qualifying(category) else (VERIFY if C.needs_verification(category) else FAIL)


def audit_rows(rows: list[dict[str, str]], settings: Settings, registry_rows: list[dict[str, str]], today: str) -> tuple[list[list[str]], dict]:
    registry = CompanyRegistry()
    registry.load_sheet_rows(registry_rows)
    registry.load_seed()
    ctx = EvalContext(settings, registry, date.fromisoformat(today), None)
    out: list[list[str]] = []
    reasons: Counter = Counter()
    verdicts: Counter = Counter()
    for n, rec in enumerate(rows, start=2):
        stored = Job.from_record(rec)
        if not stored.internal_id:
            continue
        j = copy.deepcopy(stored)
        if not j.full_description:
            j.full_description = j.description     # the sheet keeps the (possibly shortened) description in one column
        try:
            evaluate_job(j, ctx)                 # on the COPY; stored rows are never modified
        except Exception as exc:  # noqa: BLE001
            out.append([str(n), stored.internal_id, stored.title, stored.company, stored.run_date or stored.first_seen, stored.category,
                        "Could not evaluate", "", type(exc).__name__, "", stored.application_status, stored.job_status, stored.job_url])
            verdicts["Could not evaluate"] += 1
            continue
        v = verdict_of(j.category)
        verdicts[v] += 1
        if v == FAIL:
            for r in (j.exclusion_reason or "Rejected").split(";"):
                reasons[r.split(" (")[0].strip()] += 1
        out.append([str(n), j.internal_id, j.title, j.company, stored.run_date or stored.first_seen, stored.category, v, j.category,
                    j.exclusion_reason, j.verification_flags, stored.application_status, stored.job_status, stored.job_url])
    out.sort(key=lambda r: (r[6] != FAIL, r[6] != VERIFY, int(r[0])))
    return out, {"total": sum(verdicts.values()), "verdicts": dict(verdicts), "failed_rule_counts": dict(reasons.most_common())}


def write_report(rows: list[list[str]], summary: dict, folder: Path, stamp: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"eligibility-audit-{stamp}.csv"
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HEADERS)
        w.writerows(rows)
    return p
