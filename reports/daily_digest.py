"""Builds the daily e-mail digest (HTML + plain text) from ONE snapshot of the master job list.

Sections (priority order)
  A  New qualifying opportunities   Strong Matches -> Possible Matches -> Paid Internships, never e-mailed before (cards)
  B  Updated since last e-mailed    qualifying jobs that were e-mailed before and changed materially (cards)
  C  New today, needs verification  compact rows (first seen today, a critical fact is missing)
  D  Historical backlog             compact rows of OLDER jobs still waiting for verification (a few per day, highest score first)

Reporting rules
  * Only Active jobs you have not already applied to / rejected / closed, and never an Excluded job.
  * "Reported" is tracked per job (Last Reported Hash): an unchanged job is never e-mailed twice. A qualifying job whose content
    changed after it was e-mailed appears once more under B; verification-category jobs are not re-sent for a change.
  * Caps are ceilings, not targets: the e-mail is never padded. Jobs cut off by a cap are NOT marked reported, so they come back.
  * Every number comes from the same snapshot, and a reconciliation block states what is stored, what is selected and what is omitted.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from html import escape

from config.settings import Settings
from core.models import Job
from core.textutil import safe_url
from processing import categories as C
from reports.run_history import snapshot_counts

SKIP_APP_STATUS = {"Applied", "Interview", "Offer", "Rejected", "Closed"}
BACKLOG_PREVIEW = 5                 # older verification jobs shown (and marked reported) per day; the rest stay in the sheet
NEW_VERIFY_CAP = 10                 # compact rows for verification jobs first seen today
CARD_ORDER = (C.STRONG, C.POSSIBLE, C.INTERNSHIP)
VERIFY_ORDER = (C.EXPERIENCE_VERIFY, C.COMPANY_VERIFY, C.SALARY_VERIFY, C.SALARY_UNDISCLOSED, C.LOCATION_VERIFY)


@dataclass
class Digest:
    subject: str
    html: str
    text: str
    marks: dict[str, tuple[str, str]] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    total: int = 0
    recon: dict = field(default_factory=dict)


def reportable(j: Job) -> bool:
    return j.job_status == "Active" and j.category not in ("", C.EXCLUDED) and j.application_status not in SKIP_APP_STATUS


def select_reportable(jobs: list[Job]) -> list[Job]:
    """Active, not Excluded, not already handled by you, and NEW or MATERIALLY CHANGED since it was last e-mailed."""
    return [j for j in jobs if reportable(j) and j.content_hash != j.last_reported_hash]


def classify(j: Job, today: str) -> str:
    """'A' new qualifying | 'B' updated qualifying | 'C' new verification | 'D' historical verification | '' nothing to send."""
    if not reportable(j) or j.content_hash == j.last_reported_hash:
        return ""
    reported_before = bool(j.last_reported_hash)
    if C.is_qualifying(j.category):
        return "B" if reported_before else "A"
    if reported_before:
        return ""
    return "C" if j.first_seen == today else "D"


def _url(j: Job) -> str:
    return safe_url(j.apply_url) or safe_url(j.job_url)


def _pay(j: Job) -> str:
    pay = j.stipend_display or j.ctc_display
    if not pay:
        return "Pay not disclosed"
    needs = j.category in (C.SALARY_VERIFY, C.SALARY_UNDISCLOSED) or "Salary:" in (j.verification_flags or "") or "Stipend:" in (j.verification_flags or "")
    return f"{pay} (unconfirmed)" if needs else pay


def _money(v: float) -> str:
    """$0.00 only for a true zero: a real but tiny spend (0.0039) is shown with 4 decimals instead of being rounded away."""
    return "$0.00" if not v else (f"${v:.4f}" if v < 0.01 else f"${v:.2f}")


def _day_label(today: str) -> str:
    try:
        d = date.fromisoformat(today)
        return f"{d.day} {d.strftime('%b')}"
    except ValueError:
        return today


def _chips(j: Job) -> list[str]:
    return [x for x in (j.function, j.job_kind or "", j.exp_display and f"Exp: {j.exp_display}", _pay(j), j.company_classification and f"Company: {j.company_classification}") if x]


def _warnings(j: Job) -> list[str]:
    return [w.strip() for w in (j.verification_flags or "").split(";") if w.strip()]


def _card_html(j: Job) -> str:
    url = escape(_url(j), quote=True)
    title = f'<a href="{url}" style="color:#1a4d8f;text-decoration:none">{escape(j.title)}</a>' if url else escape(j.title)
    chips = "".join(f'<span style="display:inline-block;background:#eef2f7;border-radius:3px;padding:1px 6px;margin:2px 3px 0 0;font-size:12px">{escape(c)}</span>' for c in _chips(j))
    warn = "".join(f'<div style="color:#8a5a00;font-size:12px;margin-top:2px">&#9888; {escape(w)}</div>' for w in _warnings(j))
    btn = (f'<a href="{url}" style="display:inline-block;background:#1f4073;color:#fff;border-radius:4px;padding:5px 12px;font-size:12px;text-decoration:none">Apply on employer / portal page</a>'
           if url else '<span style="color:#999;font-size:12px">(no valid application link)</span>')
    return (f'<table role="presentation" width="100%" style="border:1px solid #dde3ea;border-radius:6px;margin:8px 0;border-collapse:separate"><tr>'
            f'<td style="padding:10px 12px"><div style="font-size:15px;font-weight:bold">{title}</div>'
            f'<div style="color:#444;font-size:13px">{escape(j.company)} &middot; {escape(j.location or "location n/a")}</div>'
            f'<div>{chips}</div>'
            f'<div style="font-size:12px;color:#333;margin-top:5px"><b>Why:</b> {escape(j.match_explanation or C.BLURB.get(j.category, ""))}</div>{warn}'
            f'<div style="margin-top:7px">{btn} <span style="color:#777;font-size:11px;margin-left:8px">via {escape(j.source or "n/a")}</span></div></td>'
            f'<td width="54" valign="top" style="padding:10px 10px 0 0;text-align:center"><div style="font-size:20px;font-weight:bold;color:#1f4073">{j.match_score}</div>'
            f'<div style="font-size:10px;color:#777">score</div></td></tr></table>')


def _card_text(j: Job) -> str:
    warn = "".join(f"\n    ! {w}" for w in _warnings(j))
    return (f"- [{j.match_score}] {j.title} | {j.company} | {j.location or 'n/a'}\n    {' | '.join(_chips(j))}\n"
            f"    Why: {j.match_explanation or C.BLURB.get(j.category, '')}{warn}\n    Apply: {_url(j) or '(no valid link)'}  (via {j.source or 'n/a'})")


def _row_html(j: Job) -> str:
    url = escape(_url(j), quote=True)
    link = f'<a href="{url}" style="color:#1a4d8f">{escape(j.title)}</a>' if url else escape(j.title)
    tags = j.verify_tags or C.SHORT_LABEL.get(j.category, j.category)
    return (f'<tr><td style="padding:4px 6px;border-bottom:1px solid #eee;font-size:12px">{link}<br>{escape(j.company)} &middot; {escape(j.location or "n/a")}'
            f'<br><span style="color:#8a5a00">To verify: {escape(tags)}</span>'
            f'<br><span style="color:#777">{escape("; ".join(_warnings(j))[:220])}</span></td>'
            f'<td style="padding:4px 6px;border-bottom:1px solid #eee;font-size:12px;white-space:nowrap">{escape(_pay(j))}<br>Exp: {escape(j.exp_display or "n/a")}</td>'
            f'<td style="padding:4px 6px;border-bottom:1px solid #eee;text-align:center;font-size:12px"><b>{j.match_score}</b></td></tr>')


def _row_text(j: Job) -> str:
    return f"- [{j.match_score}] {j.title} | {j.company} | {j.location or 'n/a'} | {_pay(j)} | exp: {j.exp_display or 'n/a'} | verify: {j.verify_tags or j.category}\n    {"; ".join(_warnings(j))[:220]}\n    {_url(j) or '(no valid link)'}"


def _sorted(lst: list[Job]) -> list[Job]:
    return sorted(lst, key=lambda x: (-x.match_score, x.title))


def build_digest(jobs: list[Job], summary: dict, settings: Settings, today: str, sheet_url: str = "") -> Digest:
    cap = max(1, settings.email_max_jobs_per_category)
    total_cap = max(1, getattr(settings, "email_max_jobs_total", 40))
    snap = snapshot_counts(jobs, today)
    pools: dict[str, list[Job]] = {"A": [], "B": [], "C": [], "D": []}
    for j in jobs:
        k = classify(j, today)
        if k:
            pools[k].append(j)
    marks: dict[str, tuple[str, str]] = {}
    chosen: dict[str, list[Job]] = {"A": [], "B": [], "C": [], "D": []}
    omitted = {"A": 0, "B": 0, "C": 0, "D": 0}
    room = total_cap

    def take(key: str, lst: list[Job], limit: int) -> None:
        nonlocal room
        n = max(0, min(limit, room, len(lst)))
        chosen[key].extend(lst[:n])
        omitted[key] += len(lst) - n
        room -= n

    for key in ("A", "B"):                      # cards, in priority order; each category capped, the whole e-mail capped
        for cat in CARD_ORDER:
            take(key, _sorted([j for j in pools[key] if j.category == cat]), cap)
    take("C", _sorted(pools["C"]), min(NEW_VERIFY_CAP, cap))
    take("D", _sorted(pools["D"]), BACKLOG_PREVIEW)
    for lst in chosen.values():
        for j in lst:
            marks[j.internal_id] = (j.content_hash, today)
    shown_total = sum(len(v) for v in chosen.values())

    new_by_cat = {c: sum(1 for j in pools["A"] if j.category == c) for c in CARD_ORDER}
    n_s, n_p, n_i = (new_by_cat[c] for c in CARD_ORDER)
    n_b = len(pools["B"])
    backlog_total = len(pools["D"]) + len(pools["C"])
    if n_s + n_p + n_i:
        subject = f"Job Intelligence | {_day_label(today)} | {n_s} Strong Matches | {n_p} Possible Matches | {n_i} Internships"
    else:
        subject = f"Job Intelligence | {_day_label(today)} | No new qualifying jobs | {snap['verification_backlog']} to verify"
    if n_b:
        subject += f" | {n_b} updated"

    # ---- overview numbers (all from this run / this snapshot)
    fetched, new, upd = summary.get("fetched", 0), summary.get("new", 0), summary.get("updated", 0)
    uniq = summary.get("unique", 0)
    dropped = summary.get("dropped", 0)
    cost = summary.get("apify_cost_usd", 0.0)
    by = snap["by_category"]
    sources = summary.get("sources", [])
    issues = summary.get("issues", [])
    errs = summary.get("errors", [])
    recon = {"stored": snap["stored"], "active": snap["active"], "by_category": by, "selected": {k: len(v) for k, v in chosen.items()},
             "omitted": omitted, "backlog_unreported": backlog_total, "new_rejected": snap["new_rejected"], "dropped": dropped,
             "fetched": fetched, "unique": uniq, "new": new, "updated": upd}
    counts = {c: len([j for j in jobs if reportable(j) and j.category == c and j.content_hash != j.last_reported_hash]) for c in C.ALL_CATEGORIES}

    def stat_cell(label: str, value: object, note: str = "") -> str:
        return (f'<td style="padding:6px 10px;text-align:center;border:1px solid #e3e8ee"><div style="font-size:19px;font-weight:bold;color:#1f4073">{escape(str(value))}</div>'
                f'<div style="font-size:11px;color:#555">{escape(label)}</div>{f"<div style=font-size:10px;color:#999>{escape(note)}</div>" if note else ""}</td>')

    overview_rows = (
        f'<tr>{stat_cell("Fetched", fetched, "raw postings - not all eligible")}{stat_cell("Unique", uniq)}{stat_cell("New", new, "stored today")}'
        f'{stat_cell("Updated", upd)}</tr><tr>{stat_cell("Strong", n_s, "new today")}{stat_cell("Possible", n_p, "new today")}'
        f'{stat_cell("Paid internships", n_i, "new today")}{stat_cell("To verify", snap["verification_backlog"], "active, all ages")}</tr>')
    overview_text = (f"Fetched {fetched} postings (raw, not all eligible) -> {uniq} unique -> {new} new stored, {upd} updated; "
                     f"{snap['new_rejected']} of today's new jobs rejected by the rules, {dropped} dropped as out of scope (not stored), {summary.get('closed', 0)} closed.\n"
                     f"New qualifying today: {n_s} Strong, {n_p} Possible, {n_i} Paid Internships. Updated since last e-mailed: {n_b}. "
                     f"Active jobs waiting for verification: {snap['verification_backlog']}. Apify spend this run: {_money(cost)}.")

    # ---- sections
    html_parts: list[str] = []
    text_parts: list[str] = []

    def cards(key: str, heading: str, sub: str) -> None:
        lst = chosen[key]
        if not lst and not omitted[key]:
            return
        html_parts.append(f'<h3 style="margin:20px 0 0;color:#1f4073">{escape(heading)} ({len(pools[key])})</h3><div style="color:#666;font-size:12px">{escape(sub)}</div>')
        text_parts.append(f"== {heading} ({len(pools[key])}) ==\n{sub}")
        for cat in CARD_ORDER:
            grp = [j for j in lst if j.category == cat]
            if grp:
                html_parts.append(f'<div style="margin-top:10px;font-weight:bold;font-size:13px">{escape(cat)}</div>' + "".join(_card_html(j) for j in grp))
                text_parts.append(f"-- {cat} --\n" + "\n".join(_card_text(j) for j in grp))
        if omitted[key]:
            html_parts.append(f'<div style="font-size:12px;color:#666">+{omitted[key]} more not shown (email limit) - they come back tomorrow, or see the Jobs sheet.</div>')
            text_parts.append(f"(+{omitted[key]} more not shown: email limit - they come back tomorrow)")

    cards("A", "A. New opportunities", "Meet every hard rule and were never e-mailed before.")
    cards("B", "B. Updated since last e-mailed", "Qualifying jobs you were told about earlier whose details changed materially.")

    def compact(key: str, heading: str, sub: str) -> None:
        lst = chosen[key]
        if not lst and not omitted[key]:
            return
        html_parts.append(f'<h3 style="margin:20px 0 0;color:#8a5a00">{escape(heading)} ({len(pools[key])})</h3><div style="color:#666;font-size:12px">{escape(sub)}</div>'
                          f'<table style="border-collapse:collapse;width:100%">{"".join(_row_html(j) for j in lst)}</table>')
        text_parts.append(f"== {heading} ({len(pools[key])}) ==\n{sub}\n" + "\n".join(_row_text(j) for j in lst))
        if omitted[key]:
            html_parts.append(f'<div style="font-size:12px;color:#666">+{omitted[key]} more in the Jobs sheet (filter view: Needs Verification).</div>')
            text_parts.append(f"(+{omitted[key]} more in the sheet: filter view Needs Verification)")

    compact("C", "C. New today - needs verification", "A critical fact (experience, company, salary or location) is missing or unclear. Not confirmed eligible.")
    compact("D", "D. Historical backlog - still awaiting verification", f"Older jobs, highest score first, {BACKLOG_PREVIEW} a day. Not new opportunities.")

    empty = "" if shown_total else "<p>No new or changed matching jobs today.</p>"
    # ---- reconciliation
    sel, om = recon["selected"], recon["omitted"]
    cat_rows = "".join(f'<tr><td style="padding:1px 8px">{escape(c)}</td><td style="padding:1px 8px;text-align:right">{by.get(c, 0)}</td></tr>' for c in C.ALL_CATEGORIES)
    recon_html = (f'<h3 style="margin:22px 0 4px">Reconciliation</h3><div style="font-size:12px;color:#444">Stored in the database: <b>{snap["stored"]}</b> jobs '
                  f'({snap["active"]} active). Active jobs by category:</div><table style="font-size:12px">{cat_rows}</table>'
                  f'<div style="font-size:12px;color:#444">Selected for this e-mail: <b>{shown_total}</b> (A {sel["A"]}, B {sel["B"]}, C {sel["C"]}, D {sel["D"]}). '
                  f'Omitted because of limits: {sum(om.values())} (A {om["A"]}, B {om["B"]}, C {om["C"]}, D {om["D"]}). '
                  f'Waiting to be reported (verification jobs not yet e-mailed): {backlog_total}.</div>')
    recon_text = ("\nReconciliation:\n  Stored in database: %d jobs (%d active)\n" % (snap["stored"], snap["active"])
                  + "".join(f"    {c}: {by.get(c, 0)}\n" for c in C.ALL_CATEGORIES)
                  + f"  Selected for this e-mail: {shown_total} (A {sel['A']}, B {sel['B']}, C {sel['C']}, D {sel['D']})\n"
                  + f"  Omitted because of limits: {sum(om.values())}\n  Waiting to be reported: {backlog_total}\n")

    health_html = "".join(f'<tr><td style="padding:2px 8px">{escape(str(s["name"]))}</td><td style="padding:2px 8px">{escape(str(s["status"]))}</td>'
                          f'<td style="padding:2px 8px;text-align:right">{s["jobs"]}</td></tr>' for s in sources)
    health_text = "\n".join(f"  {s['name']}: {s['status']} ({s['jobs']} jobs)" for s in sources)
    issue_html = ("<h3 style=\"margin:20px 0 2px\">Needs attention</h3><ul style=\"font-size:12px\">" + "".join(f"<li>{escape(i)}</li>" for i in issues[:8]) + "</ul>") if issues else ""
    issue_text = ("\nNeeds attention:\n" + "\n".join(f"  - {i}" for i in issues[:8])) if issues else ""
    err_html = ("<h3 style=\"margin:16px 0 2px\">Source problems</h3><ul style=\"font-size:12px\">" + "".join(f"<li>{escape(e)}</li>" for e in errs[:10]) + "</ul>") if errs else ""
    err_text = ("\nSource problems:\n" + "\n".join(f"  - {e}" for e in errs[:10])) if errs else ""
    link = f'<p><a href="{escape(sheet_url, quote=True)}">Open the Google Sheet</a> &middot; use Data &gt; Filter views on the Jobs tab</p>' if sheet_url.startswith("https://") else ""
    html = (f'<html><body style="font-family:Arial,Helvetica,sans-serif;max-width:680px;margin:0 auto;color:#222"><h2 style="margin-bottom:4px">India Job Intelligence - {escape(today)}</h2>'
            f'<table role="presentation" style="border-collapse:collapse;width:100%">{overview_rows}</table>'
            f'<p style="font-size:12px;color:#555">{escape(overview_text.splitlines()[0])}</p>{issue_html}{empty}{"".join(html_parts)}{recon_html}'
            f'<h3 style="margin:20px 0 2px">Source health</h3><table style="font-size:12px">{health_html}</table>{err_html}{link}'
            f'<p style="color:#888;font-size:11px">Rules: experience &le; {settings.maximum_experience_years:g} yrs, CTC &ge; {settings.minimum_ctc_lpa:g} LPA, '
            f'stipend &ge; Rs {settings.minimum_internship_stipend_inr_monthly:,.0f}/month. Verify details on the employer page before applying. '
            f'This tool never applies to jobs for you.</p></body></html>')
    text = (f"India Job Intelligence - {today}\n{overview_text}\n{issue_text}\n\n"
            + ("\n\n".join(text_parts) if text_parts else "No new or changed matching jobs today.")
            + f"\n{recon_text}\nSource health:\n{health_text}{err_text}\n" + (f"\nSheet: {sheet_url}\n" if sheet_url else ""))
    return Digest(subject, html, text, marks, counts, shown_total, recon)
