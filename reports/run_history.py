"""Builds the compact Run History records of one run (pure functions, no network).

Record types (column "Record Type"):  Run = one summary row per run | Connector = one row per connector (jobspy, ats, career_pages,
apify, ai) | Source = one row per sub-source (jobspy:linkedin, ats:workday, apify:naukri ...) | Alert = an alert that was e-mailed.
The Run row is always written FIRST so a "Run #" lookup finds the summary. Debug-level logs are NOT stored here: they stay in the
GitHub Actions log.
"""
from __future__ import annotations

from datetime import datetime

from integrations import sheet_schema as S
from processing import categories as C

_STATUS = {"ok": "OK", "partial": "Partial", "failed": "Failed", "skipped": "Skipped", "blocked": "Blocked", "disabled": "Disabled"}
H = S.RUN_HEADERS


def _blank() -> list[str]:
    return [""] * len(H)


def _set(row: list[str], **kw) -> list[str]:
    for k, v in kw.items():
        row[H.index(k.replace("_", " "))] = "" if v is None else str(v)
    return row


def _row(run_no: int, rtype: str, source: str, today: str, **kw) -> list[str]:
    row = _blank()
    row[0], row[1], row[3] = str(run_no), rtype, today
    row[H.index("Source")] = source
    row[H.index("Key")] = f"{run_no}|{'Run' if rtype == 'Run' else source}"
    for k, v in kw.items():
        row[H.index(k)] = "" if v is None else str(v)
    return row


def run_status(results: list) -> str:
    """Success | Partial | Failed - from the connectors that actually ran (skipped ones do not count)."""
    ran = [r for r in results if r.status != "skipped"]
    if not ran:
        return "Success"
    if all(r.status == "failed" for r in ran):
        return "Failed"
    return "Success" if all(r.status == "ok" for r in ran) else "Partial"


def snapshot_counts(jobs: list, today: str) -> dict[str, int]:
    """Database-snapshot figures used by Run History, the e-mail and the reconciliation block."""
    active = [j for j in jobs if j.job_status == "Active"]
    by = {c: 0 for c in C.ALL_CATEGORIES}
    for j in active:
        if j.category in by:
            by[j.category] += 1
    return {"stored": len(jobs), "active": len(active), "by_category": by,
            "verification_backlog": sum(by[c] for c in C.VERIFICATION),
            "new_strong": sum(1 for j in jobs if j.first_seen == today and j.category == C.STRONG),
            "new_possible": sum(1 for j in jobs if j.first_seen == today and j.category == C.POSSIBLE),
            "new_rejected": sum(1 for j in jobs if j.first_seen == today and j.category == C.EXCLUDED)}


def _v21_fields(out, st, started: datetime) -> dict:
    from zoneinfo import ZoneInfo
    cs = getattr(out, "contact_summary", {}) or {}
    reasons = sorted((st.rejected_by_reason if st else {}).items(), key=lambda kv: -kv[1])[:8]
    return {"Eligible Jobs Added": st.eligible_added if st else 0, "Duplicates Removed": st.duplicates_removed if st else 0,
            "Needs Verification": st.needs_verification if st else 0,
            "Rejection Reasons": "; ".join(f"{k}: {v}" for k, v in reasons)[:400],
            "Companies Researched": cs.get("researched", 0), "Contacts Discovered": cs.get("contacts_new", 0),
            "Emails Verified": cs.get("emails_verified", 0), "Phones Verified": cs.get("phones_verified", 0),
            "Research Status": str(cs.get("status", ""))[:120], "Run Mode": "production",
            "Started At (IST)": started.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%d %H:%M:%S")}


def build_run_rows(run_no: int, today: str, started: datetime, finished: datetime, out, email_count: int, email_status: str) -> list[list[str]]:
    st = out.stats
    snap = snapshot_counts(out.jobs, today)
    spend = round(sum(r.cost_usd for r in out.results), 4)
    errors = sum(len(r.errors) for r in out.results)
    issue_text = "; ".join(i.text for i in out.issues[:3])[:300]
    rows = [_row(run_no, "Run", "", today,
                 **{"Run ID": f"{today.replace('-', '')}-{started.strftime('%H%M%S')}",
                    "Start Time (UTC)": started.strftime("%H:%M:%S"), "Completion Time (UTC)": finished.strftime("%Y-%m-%d %H:%M:%S"),
                    "Run Status": run_status(out.results),
                    "Jobs Fetched": out.summary.get("fetched", 0), "Unique Jobs": st.after_batch_dedup if st else 0,
                    "New Jobs": st.new if st else 0, "Updated Jobs": st.updated if st else 0,
                    "Rejected Jobs": (st.rejected if st else 0),
                    "Strong Matches": snap["new_strong"], "Possible Matches": snap["new_possible"],
                    "Verification Queue": snap["verification_backlog"], "Email Count": email_count, "Email Status": email_status[:120],
                    "Apify Spend (USD)": f"{spend:.4f}", "Requests": sum(r.requests for r in out.results), "Errors": errors,
                    "Duration (s)": round((finished - started).total_seconds(), 1), "Error Summary": issue_text,
                    **_v21_fields(out, st, started)})]
    for r in out.results:
        rows.append(_row(run_no, "Connector", r.name, today, **{
            "Run Status": _STATUS.get(r.status, r.status.title()), "Jobs Fetched": len(r.jobs), "Requests": r.requests, "Errors": len(r.errors),
            "Duration (s)": r.seconds, "Apify Spend (USD)": f"{r.cost_usd:.4f}" if r.cost_usd else "",
            "Error Summary": ("; ".join(r.errors[:2]) or r.note)[:300],
            "Start Time (UTC)": started.strftime("%H:%M:%S")}))
        for key, sub in r.source_stats.items():
            rows.append(_row(run_no, "Source", key, today, **{
                "Run Status": _STATUS.get(sub["status"], str(sub["status"]).title()), "Jobs Fetched": sub["jobs"], "Requests": sub["requests"],
                "Errors": sub["errors"], "Duration (s)": sub["seconds"],
                "Apify Spend (USD)": f"{sub.get('cost_usd', 0):.4f}" if sub.get("cost_usd") else "", "Error Summary": str(sub["summary"])[:300]}))
    for ar in out.ai_rows:                                          # legacy-shaped AI statistics -> compact connector/source rows
        _, _, conn, src, status, _f, _n, _d, _p, reqs, _c, _s, errs, notes = (list(ar) + [""] * 14)[:14]
        rtype = "Connector" if src == "summary" else "Source"
        rows.append(_row(run_no, rtype, "ai" if src == "summary" else f"ai:{src}", today, **{
            "Run Status": _STATUS.get(str(status), str(status).title()), "Requests": reqs, "Errors": errs, "Error Summary": str(notes)[:300]}))
    return rows
