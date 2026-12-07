"""India Job Intelligence System - command line.

  python main.py demo      offline demo with invented sample jobs (no accounts needed)
  python main.py check     validate .env and Google Sheets access (no jobs fetched)
  python main.py validate-targets   test every ATS board in config/targets.yaml
  python main.py check-ai  send one tiny real request to the AI provider(s)
  python main.py ai-providers  list configured AI providers/models and which are usable (no network)
  python main.py discover-boards  verify candidate ATS boards (writes a CSV to review; edits nothing)
  python main.py registry-queue   companies to verify first, by number of relevant jobs
  python main.py migrate-sheet   PREVIEW of the one-time move from the 16-tab workbook to the four-tab layout (changes nothing)
  python main.py migrate-sheet --apply --confirm MIGRATE   do it (writes a local backup first; hides, never deletes, the old tabs)
  python main.py migrate-sheet --restore-registry <backup folder>   recover the Company Registry from a migration backup (preview; add --apply --confirm RESTORE)
  python main.py setup-sheet   refresh Dashboard, filter views, formats and dropdowns of the four-tab workbook
  python main.py registry-suggest   fill 'Suggested Classification' in the Company Registry from the bundled seed (you still confirm)
  python main.py show-config  print non-secret AI settings and the number of Apify tokens (never their values)
  python main.py audit-eligibility   READ-ONLY report of stored jobs that fail the current criteria (CSV; nothing is changed)
  python main.py upgrade-sheet   PREVIEW of the additive v2.1.0 schema update (Run Date, Decision Maker columns/tab); --apply --confirm UPGRADE
  python main.py research-contacts [--dry-run]   run only the hiring-contact research queue over stored jobs
  python main.py run       the real daily run
  python main.py run --dry-run   fetch + evaluate, write nothing, send nothing
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from config.settings import PROJECT_ROOT, load_settings
from core.http import HttpClient
from core.logging_setup import setup_logging


def _connectors(settings, http):
    from connectors.apify_connector import ApifyConnector
    from connectors.ats_connector import AtsConnector
    from connectors.career_page_connector import CareerPageConnector
    from connectors.jobspy_connector import JobSpyConnector
    return [JobSpyConnector(settings, http), AtsConnector(settings, http),
            CareerPageConnector(settings, http), ApifyConnector(settings, http)]


def _print_outcome(out) -> None:
    st = out.stats
    print(f"\nRun date: {out.today}")
    for r in out.results:
        print(f"  source {r.name:<13} {r.status:<8} jobs={len(r.jobs):<4} errors={len(r.errors)}")
    if st:
        print(f"  new={st.new} updated={st.updated} closed={st.closed} dropped(out of scope)={st.dropped_out_of_scope}")
    print(f"  sheet write: {out.save_info or 'none'}")
    print(f"  e-mail: {out.email_status}")
    if getattr(out, "blocked", None):
        print("\nDRY RUN STOPPED SAFELY - nothing was changed. The spreadsheet is not ready:")
        for b in out.blocked:
            print("  -", b)
        print("A dry run never repairs the sheet. Run `python main.py check` once (it creates missing tabs/headers), or do one production run, then retry.")
    if getattr(out, "skipped_ops", None):
        print("\nDry run - deliberately skipped:")
        for o in out.skipped_ops:
            print("  -", o)


def cmd_demo(args) -> int:
    from demo.sample_jobs import DemoConnector
    from integrations.store import MemoryStore
    from processing.pipeline import run_pipeline
    settings = load_settings(environ={})
    setup_logging("WARNING")
    store = MemoryStore()
    out = run_pipeline(settings, store, [DemoConnector(settings, HttpClient())], send_mail=False)
    folder = Path(args.out)
    files = store.export_csv(folder)
    (folder / "digest_preview.html").write_text(out.digest.html, encoding="utf-8")
    (folder / "digest_preview.txt").write_text(out.digest.text, encoding="utf-8")
    _print_outcome(out)
    print(f"\nDemo output written to {folder}/ ({len(files)} CSV files + digest_preview.html). Sample data is invented.")
    for j in sorted(out.jobs, key=lambda x: -x.match_score):
        print(f"  [{j.category:<32}] {j.title} @ {j.company}: {j.match_explanation[:90]}")
    return 0


def _sheet_store():
    from integrations.google_sheets import GoogleSheetsStore
    settings = load_settings()
    setup_logging(settings.log_level, settings.secret_values())
    problems = settings.validate(need_sheets=True, need_email=False)
    if problems:
        print("Fix .env first:\n- " + "\n- ".join(problems))
        return settings, None
    store = GoogleSheetsStore(settings)
    store.connect()
    return settings, store


def cmd_migrate_sheet(args) -> int:
    """Preview (default) or apply the one-time migration. See docs/MIGRATION.md."""
    from config.settings import PROJECT_ROOT as ROOT
    from integrations.migration import CONFIRM_WORD, RESTORE_WORD, MigrationBlocked, Migrator
    from processing.pipeline import today_in_zone
    settings, store = _sheet_store()
    if store is None:
        return 1
    mig = Migrator(store, Path(args.backup_dir) if args.backup_dir else ROOT / "migration_backup")
    if args.restore_registry:                                   # recovery of the Company Registry from a migration backup
        try:
            info = mig.restore_registry(args.restore_registry, (args.confirm or "") if args.apply else None)
        except PermissionError as exc:
            print(exc)
            return 2
        except (RuntimeError, OSError, ValueError, KeyError) as exc:
            print("RESTORE REFUSED:", exc)
            return 1
        print(f"Backup holds {info['backup_rows']} company rows; the sheet's registry has {info['live_rows_now']} now.")
        if info["restored"]:
            print("Company Registry restored from the backup and read back successfully. Now run:  python main.py migrate-sheet  (preview) again.")
        else:
            print(f"PREVIEW ONLY - nothing was changed. To restore:  python main.py migrate-sheet --restore-registry \"{args.restore_registry}\" --apply --confirm {RESTORE_WORD}")
        return 0
    plan, values = mig.preview(today_in_zone(settings.timezone), args.accept_empty_registry)
    print("\n".join(plan.summary()))
    if plan.blocking:
        print("\nNothing was changed. The migration cannot be applied until the BLOCKING items above are resolved in the sheet.")
        return 3
    if not args.apply:
        print(f"\nPREVIEW ONLY - nothing was changed. To apply:  python main.py migrate-sheet --apply --confirm {CONFIRM_WORD}")
        return 0
    try:
        problems = mig.apply(plan, values, args.confirm or "")
    except PermissionError as exc:
        print(exc)
        return 2
    except MigrationBlocked as exc:
        print(exc, *[f"  BLOCKING: {p}" for p in exc.problems], sep="\n")
        return 3
    if problems:
        print("\nMIGRATION FINISHED BUT VALIDATION FOUND PROBLEMS (the old tabs are untouched - see docs/MIGRATION.md 'Rollback'):")
        print("\n".join(f"  - {p}" for p in problems))
        return 1
    print("\nMIGRATION VERIFIED: every job, status, note and company is in the new tabs. Old tabs are hidden, not deleted.")
    return 0


def cmd_setup_sheet(args) -> int:
    settings, store = _sheet_store()
    if store is None:
        return 1
    if store.is_legacy():
        print("The workbook still has the old layout. Run:  python main.py migrate-sheet")
        return 1
    store.prepare()
    store.apply_layout()
    print("Sheet layout refreshed:", store.url())
    return 0


def cmd_audit_eligibility(args) -> int:
    """READ-ONLY: which stored Jobs rows fail the CURRENT criteria? Writes a CSV next to the project; changes nothing in the sheet."""
    from datetime import datetime
    from config.settings import PROJECT_ROOT as ROOT
    from processing import audit as A
    from processing.pipeline import today_in_zone
    settings, store = _sheet_store()
    if store is None:
        return 1
    if store.is_legacy():
        print("The workbook still has the old layout. Run:  python main.py migrate-sheet")
        return 1
    store.read_only = True
    rows = store.load_master()
    out, summary = A.audit_rows(rows, settings, store.load_registry_rows(), today_in_zone("Asia/Kolkata"))
    path = A.write_report(out, summary, Path(args.out) if args.out else ROOT / "audit_reports", datetime.now().strftime("%Y%m%d-%H%M%S"))
    print(f"Audited {summary['total']} stored records against: max experience {settings.maximum_experience_years:g} yrs, min CTC "
          f"{settings.minimum_ctc_lpa:g} LPA, min stipend Rs {settings.minimum_internship_stipend_inr_monthly:,.0f}/month, startups "
          f"{settings.startup_min_age_years:g}+ yrs and {settings.startup_min_employees}+ employees, seed mode '{settings.company_seed_mode}'.")
    for k, v in summary["verdicts"].items():
        print(f"  {k}: {v}")
    if summary["failed_rule_counts"]:
        print("Failed rules (a record can fail several):")
        for k, v in summary["failed_rule_counts"].items():
            print(f"  {v:>5}  {k}")
    print(f"\nReport: {path}\nNOTHING was changed, archived or deleted. Review the report before deciding what to do with the failing records.")
    return 0


def cmd_upgrade_sheet(args) -> int:
    """Additive v2.1.0 schema update (Run Date, Decision Maker columns, Decision Makers tab). Preview by default."""
    from config.settings import PROJECT_ROOT as ROOT
    from integrations.migration import write_backup
    settings, store = _sheet_store()
    if store is None:
        return 1
    if store.is_legacy():
        print("The workbook still has the old 16-tab layout. Run:  python main.py migrate-sheet   first.")
        return 1
    plan = store.upgrade_plan()
    print("Existing tabs:", ", ".join(sorted(store.ws)))
    print("Run Date column already present:", plan["run_date_exists"])
    print("Missing tabs:", plan["missing_tabs"] or "none")
    for tab, cols in plan["missing_columns"].items():
        print(f"Missing columns in '{tab}':", ", ".join(cols))
    if not plan["needs_change"]:
        print("Nothing to do: the workbook already has the v2.1.0 structure.")
        return 0
    if not args.apply:
        print("\nPREVIEW ONLY - nothing changed. Only NEW tabs/columns are added (existing data, custom columns and hidden tabs are untouched). "
              "To apply:  python main.py upgrade-sheet --apply --confirm UPGRADE")
        return 0
    if args.confirm != "UPGRADE":
        print("Refused: add  --confirm UPGRADE")
        return 2
    values = {t: store._retry_call(store.ws[t].get_all_values) for t in (S_TABS) if t in store.ws}
    folder = write_backup(values, Path(args.backup_dir) if args.backup_dir else ROOT / "upgrade_backup")
    print("Local backup written:", folder)
    store.prepare()           # also copies Jobs / Company Registry / Run History into hidden in-workbook backup tabs first
    print("Upgrade applied. Run it again to confirm it is idempotent: nothing more will change.")
    return 0


S_TABS = ("Jobs", "Company Registry", "Run History")


def cmd_research_contacts(args) -> int:
    """Run ONLY the contact-research stage over the jobs already stored (resumes the queue; handy after a quota pause)."""
    import dataclasses
    from core.models import Job
    from processing.pipeline import contact_stage, today_in_zone
    settings, store = _sheet_store()
    if store is None:
        return 1
    if args.dry_run:
        settings = dataclasses.replace(settings, dry_run=True)
    store.read_only = settings.dry_run
    if not settings.dry_run:
        store.prepare()
    jobs = [Job.from_record(r) for r in store.load_master()]
    summary = contact_stage(settings, store, [j for j in jobs if j.internal_id], today_in_zone("Asia/Kolkata"), dry_run=settings.dry_run)
    if not settings.dry_run and summary.get("jobs_linked"):
        store.save_master([j for j in jobs if j.internal_id])
    print(summary)
    return 0


def cmd_registry_suggest(args) -> int:
    from integrations.migration import seed_suggestion_updates
    settings, store = _sheet_store()
    if store is None:
        return 1
    ws = store.ws["Company Registry"]
    updates = seed_suggestion_updates(store._retry_call(ws.get_all_values))
    print(f"{len(updates)} companies get a suggested classification from the bundled seed (it does NOT count until you confirm it).")
    if args.apply:
        for r, c, v in updates:
            from gspread.utils import rowcol_to_a1
            store._retry_call(ws.update, range_name=rowcol_to_a1(r, c), values=[[v]], value_input_option="RAW")
        print("Written. In the sheet set Verification Status = Verified on the rows you agree with.")
    else:
        print("Preview only. Add --apply to write the suggestions.")
    return 0


def cmd_check(args) -> int:
    settings = load_settings()
    setup_logging(settings.log_level, settings.secret_values())
    problems = settings.validate(need_sheets=True, need_email=settings.email_enabled)
    for p in problems:
        print("PROBLEM:", p)
    if any("GOOGLE" in p for p in problems):
        return 1
    from integrations.google_sheets import GoogleSheetsStore
    try:
        store = GoogleSheetsStore(settings)
        store.connect()
        store.prepare()
    except Exception as exc:  # noqa: BLE001
        print("Google Sheets check FAILED:", exc)
        return 1
    print("Google Sheets OK:", store.url())
    print("Apify tokens configured:", len(settings.apify_token_list), "(values never shown)")
    print("Apify actors allowed to run:", settings.enabled_apify_actors() or "none (disabled by default)")
    return 0 if not problems else 1


def cmd_validate_targets(args) -> int:
    """Try every configured ATS board once and report how many postings it returns (needs internet)."""
    import time
    from connectors.ats_connector import AtsConnector
    from connectors.base import ConnectorResult
    settings = load_settings()
    setup_logging(settings.log_level, settings.secret_values())
    http = HttpClient(settings.http_timeout_seconds, 1, settings.request_delay_seconds)
    conn = AtsConnector(settings, http)
    bad = 0
    for ats, ident, name in conn.boards:
        res = ConnectorResult("ats")
        try:
            conn.fetch_board(ats, ident, name, res, time.monotonic() + 120)
            ok = not res.errors
        except Exception as exc:  # noqa: BLE001
            res.errors.append(f"{type(exc).__name__}: {str(exc)[:120]}")
            ok = False
        bad += not ok
        print(f"{'OK  ' if ok else 'FAIL'} {ats}:{ident:<45} postings={len(res.jobs)} {'; '.join(res.errors[:1])}")
    print(f"\n{len(conn.boards) - bad} of {len(conn.boards)} boards reachable. Remove failing lines from config/targets.yaml.")
    return 0 if not bad else 1


def cmd_run(args) -> int:
    import dataclasses
    settings = load_settings()
    if args.dry_run:
        settings = dataclasses.replace(settings, dry_run=True)
    buffer = setup_logging(settings.log_level, settings.secret_values())
    problems = [p for p in settings.validate(need_sheets=True, need_email=False) if "Apify" not in p]
    if problems:
        for p in problems:
            print("CONFIG PROBLEM:", p)
        return 2
    from integrations.google_sheets import GoogleSheetsStore
    from processing.ai_assist import build_assistant
    from processing.pipeline import run_pipeline
    http = HttpClient(settings.http_timeout_seconds, settings.http_max_retries, settings.request_delay_seconds)
    # a dry run asks no AI by default (it may use free quota); DRY_RUN_ALLOW_AI=true opts in
    ai = None if (settings.dry_run and not settings.dry_run_allow_ai) else build_assistant(settings, http)
    try:
        store = GoogleSheetsStore(settings, read_only=settings.dry_run)
        store.connect()
        out = run_pipeline(settings, store, _connectors(settings, http), log_buffer=buffer, ai=ai)
    except Exception as exc:  # noqa: BLE001
        from integrations.google_sheets import explain_error
        print("RUN FAILED:", explain_error(exc))
        return 1
    _print_outcome(out)
    return 3 if out.blocked else 0


def _providers(settings, http):
    from integrations.ai_router import build_providers
    return build_providers(settings, http)


def _skip_reason(settings, name: str) -> str:
    cfg = settings.provider_config(name)
    if not cfg["enabled"]:
        return f"{name.upper()}_ENABLED=false"
    if not cfg["api_key"]:
        return "no API key" if name != "cloudflare" else "no CLOUDFLARE_API_TOKEN"
    if name == "cloudflare" and not cfg.get("account_id"):
        return "no CLOUDFLARE_ACCOUNT_ID"
    from integrations.ai_free import free_eligibility
    ok, why = free_eligibility(name, cfg, settings)
    if not ok:
        return "left out - " + why
    return "not in AI_PROVIDER_ORDER"


def cmd_ai_providers(args) -> int:
    """Which AI providers/models are configured, which are usable and why - NO network call, no key is ever printed."""
    from integrations.ai_free import free_eligibility
    settings = load_settings()
    print(f"AI_ENABLED={'true' if settings.ai_enabled else 'false'}   AI_PARSE_ENABLED={'true' if settings.ai_parse_enabled else 'false'}")
    print(f"Priority order: {', '.join(settings.ai_provider_order)}"
          + ("  (+ custom, last)" if settings.custom_enabled and "custom" not in settings.ai_provider_order else ""))
    usable = 0
    for name in [*settings.ai_provider_order, *(["custom"] if settings.custom_enabled and "custom" not in settings.ai_provider_order else [])]:
        cfg = settings.provider_config(name)
        has_key = bool(cfg["api_key"]) and (name != "cloudflare" or bool(cfg.get("account_id")))
        free, why = free_eligibility(name, cfg, settings)
        if not cfg["enabled"]:
            verdict = f"NOT USED: {name.upper()}_ENABLED=false"
        elif not has_key:
            verdict = "NOT USED: credentials missing"
        elif not free:
            verdict = f"NOT USED (free tier not established): {why}"
        else:
            verdict, usable = "USABLE", usable + 1
        print(f"- {name:<10} model={cfg['model'] or '-':<34} key={'set' if has_key else 'missing'}  max calls/run={cfg['max_calls']:<4} {verdict}")
        if verdict == "USABLE":
            print(f"             free basis: {why}")
    print(f"\n{usable} usable free provider(s). Jobs are spread across all of them; jobs that no provider can read yet stay 'AI Processing Pending'.")
    print("The program cannot see your billing settings at each vendor - keep billing OFF on every key you use here.")
    return 0


def cmd_show_config(args) -> int:
    """Print the non-secret AI settings that are really in effect, then how many Apify tokens are configured.

    Only the COUNT of Apify tokens is printed - never a token value, a prefix, a suffix or a length. Safe to show in
    GitHub Actions logs."""
    settings = load_settings()
    print("AI settings in effect (keys are never printed):")
    print(f"  AI_ENABLED        = {settings.ai_enabled}")
    print(f"  AI_PROVIDER_ORDER = {','.join(settings.ai_provider_order)}")
    print(f"  retries={settings.ai_max_retries} timeout={settings.ai_timeout_seconds:g}s")
    for name in ("groq", "gemini", "cloudflare", "openrouter", "custom"):
        c = settings.provider_config(name)
        key = f"key set ({len(c['api_key'])} chars)" if c["api_key"] else "key NOT set"
        extra = ""
        if name == "cloudflare":
            extra = f", account id {'set' if c['account_id'] else 'NOT set'}"
        print(f"  {name:<10} enabled={str(c['enabled']):<5} model={c['model']}  {key}{extra}  max_calls/run={c['max_calls']}")
    for p in settings.ai_problems():
        print("  PROBLEM:", p)
    print("Apify settings in effect (token values are never printed):")
    from config.settings import apify_report, explicit_keys
    for line in apify_report(settings, explicit_keys()):
        print(line)
    print("Eligibility settings in effect:")
    print(f"  max experience {settings.maximum_experience_years:g} yrs | min CTC {settings.minimum_ctc_lpa:g} LPA | min stipend "
          f"Rs {settings.minimum_internship_stipend_inr_monthly:,.0f}/month | startup >= {settings.startup_min_age_years:g} yrs and "
          f">= {settings.startup_min_employees} employees | seed mode {settings.company_seed_mode}")
    print(f"  rejected jobs are never stored | verification-needed jobs stored: {settings.persist_verification_jobs}")
    print("Decision-maker research (free sources only; no paid service is ever called):")
    print(f"  enabled={settings.contact_research_enabled} scope={settings.contact_scope} refresh={settings.contact_refresh_days}d "
          f"max companies/run={settings.contact_max_companies_per_run} time budget={settings.contact_time_budget_seconds}s pages/company={settings.contact_max_pages_per_company}")
    cse = bool(settings.google_cse_api_key and settings.google_cse_id)
    print(f"  Google Programmable Search (free tier): {'configured' if cse else 'not configured (website pages only)'}; max queries/run={settings.contact_search_max_queries_per_run}")
    return 0


def cmd_check_ai(args) -> int:
    """A real, tiny generation request to each enabled AI provider, one by one. Uses a few tokens of free quota."""
    from integrations.ai_providers import run_check
    settings = load_settings()
    setup_logging(settings.log_level, settings.secret_values())
    http = HttpClient(settings.http_timeout_seconds, settings.http_max_retries, 0.0)
    if not settings.ai_enabled:
        print("AI_ENABLED=false - AI is switched off. Nothing to check.")
        return 0
    providers = _providers(settings, http)
    active = {p.name for p in providers}
    for name in settings.ai_provider_order:
        if name not in active:
            print(f"[{name}] skipped ({_skip_reason(settings, name)})\n")
    if not providers:
        print("No AI provider is configured - the system runs with the Python rules only.")
        return 0
    failed = 0
    for p in providers:
        res = run_check(p)
        failed += not res.validated
        print(f"[{res.provider}]\n  Model            : {res.model}\n  Connected        : {'yes' if res.connected else 'NO'} ({res.status})"
              f"\n  Valid JSON reply : {'yes' if res.validated else 'NO'}\n  Retries          : {res.retries}"
              f"\n  Time             : {res.seconds:.1f}s\n  Result           : {'OK' if res.validated else res.reason}\n")
    print(f"{len(providers) - failed} of {len(providers)} provider(s) working. A failing provider is simply skipped in the daily run.")
    return 0 if not failed else 1


def cmd_notify_failure(args) -> int:
    """Called by GitHub Actions only when the daily run failed: sends one short e-mail. Never raises."""
    import os
    from integrations.email import send_email
    try:
        settings = load_settings()
        if not settings.email_enabled:
            print("E-mail is not configured; GitHub's own failure e-mail is the only notice.")
            return 0
        run_url = "{}/{}/actions/runs/{}".format(os.environ.get("GITHUB_SERVER_URL", "https://github.com"),
                                                os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_RUN_ID", ""))
        text = ("The daily job run FAILED before it finished, so no new digest was sent today.\n"
                f"Open the log: {run_url}\nNothing was deleted. Fix the problem (README section 20 / docs/TROUBLESHOOTING.md) and "
                "re-run the workflow from the Actions tab.")
        ok, msg = send_email(settings, "Job system: daily run FAILED", "<p>" + text.replace("\n", "<br>") + "</p>", text)
        print("Failure e-mail:", "sent" if ok else f"not sent ({msg})")
    except Exception as exc:  # noqa: BLE001
        print("Could not send the failure e-mail:", type(exc).__name__)
    return 0


def cmd_discover_boards(args) -> int:
    """Test candidate ATS boards for the employers in config/board_candidates.csv and write a CSV to review.
    Needs internet. Makes a few ordinary public requests per company, spaced by the normal delay. Edits nothing."""
    from pathlib import Path
    from connectors.ats_connector import AtsConnector
    from discovery.board_discovery import discover, load_candidates, write_report
    settings = load_settings()
    setup_logging(settings.log_level, settings.secret_values())
    http = HttpClient(settings.http_timeout_seconds, 1, max(settings.request_delay_seconds, 1.0))
    src = Path(args.file)
    if not src.exists():
        print(f"File not found: {src}")
        return 1
    cands = load_candidates(src)
    if args.limit:
        cands = cands[: args.limit]
    conn = AtsConnector(settings, http, boards=[])
    results = discover(cands, conn, progress=lambda r: print(f"  {r.company:<28} {r.ats or '-':<16} {r.identifier or '-':<24} {r.result}"))
    out = write_report(results, Path("discovery_output") / "discovered_boards.csv")
    found = [r for r in results if r.suggest]
    print(f"\n{len(found)} verified board(s) out of {len(cands)} employers. Review {out} and copy only the lines you want into "
          "config/targets.yaml (then run validate-targets).")
    return 0


def cmd_registry_queue(args) -> int:
    """Print the companies whose verification would unlock the most relevant jobs (reads your Sheet, changes nothing)."""
    from integrations.google_sheets import GoogleSheetsStore
    from processing.company_verification import CompanyRegistry
    from processing.monitoring import registry_queue
    from core.models import Job
    settings = load_settings()
    problems = settings.validate(need_sheets=True, need_email=False)
    if problems:
        print("Fix .env first:\n- " + "\n- ".join(problems))
        return 1
    store = GoogleSheetsStore(settings)
    store.connect()
    jobs = [Job.from_record(r) for r in store.load_master()]
    reg = CompanyRegistry()
    reg.load_sheet_rows(store.load_registry_rows())
    reg.load_seed()
    rows = registry_queue(jobs, reg, limit=args.limit)
    if not rows:
        print("Nothing waiting: every company behind a relevant job is verified.")
    for i, e in enumerate(rows, 1):
        print(f"{i:>2}. {e['company']:<40} {e['relevant_jobs']:>3} relevant job(s)   needs: {', '.join(e['missing'])}")
    print("\nFill these in the 'Company Registry' tab (Classification, Founding Year, Employee Count, Evidence URL, then Verification Status = Verified).")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo")
    d.add_argument("--out", default=str(PROJECT_ROOT / "demo_output"))
    sub.add_parser("check")
    sub.add_parser("validate-targets")
    sub.add_parser("check-ai")
    sub.add_parser("ai-providers")
    sub.add_parser("notify-failure")
    d = sub.add_parser("discover-boards")
    d.add_argument("--file", default="config/board_candidates.csv")
    d.add_argument("--limit", type=int, default=0)
    q = sub.add_parser("registry-queue")
    q.add_argument("--limit", type=int, default=25)
    sub.add_parser("show-config")
    m = sub.add_parser("migrate-sheet")
    m.add_argument("--apply", action="store_true")
    m.add_argument("--confirm", default="")
    m.add_argument("--backup-dir", default="")
    m.add_argument("--restore-registry", default="", metavar="BACKUP_FOLDER")
    m.add_argument("--accept-empty-registry", action="store_true")
    sub.add_parser("setup-sheet")
    g = sub.add_parser("registry-suggest")
    g.add_argument("--apply", action="store_true")
    a = sub.add_parser("audit-eligibility")
    a.add_argument("--out", default="")
    u = sub.add_parser("upgrade-sheet")
    u.add_argument("--apply", action="store_true")
    u.add_argument("--confirm", default="")
    u.add_argument("--backup-dir", default="")
    rc = sub.add_parser("research-contacts")
    rc.add_argument("--dry-run", action="store_true")
    r = sub.add_parser("run")
    r.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    return {"demo": cmd_demo, "check": cmd_check, "validate-targets": cmd_validate_targets, "run": cmd_run,
            "check-ai": cmd_check_ai, "ai-providers": cmd_ai_providers, "notify-failure": cmd_notify_failure, "discover-boards": cmd_discover_boards, "registry-queue": cmd_registry_queue, "show-config": cmd_show_config,
            "migrate-sheet": cmd_migrate_sheet, "setup-sheet": cmd_setup_sheet, "registry-suggest": cmd_registry_suggest,
            "audit-eligibility": cmd_audit_eligibility, "upgrade-sheet": cmd_upgrade_sheet, "research-contacts": cmd_research_contacts}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
