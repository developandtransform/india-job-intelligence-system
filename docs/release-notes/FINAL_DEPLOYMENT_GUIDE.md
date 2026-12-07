# Final Deployment Guide - v2.1.3 (controlled deployment, Windows, beginner-friendly)

Nothing in this release has been run against your real Google Sheet, real APIs, GitHub or Vercel. Go slowly, in this order, and stop if anything looks wrong. **Do not turn on scheduling until you have done a dry run and a first manual production run and are happy.**

## 0. Keep what you have
Keep your `.env` (or the file named by `APP_ENV_FILE`) outside the project folder; do not copy it into the ZIP folder you share. Your Google Sheet ID does not change.

## 1. Install the new version
1. Extract `india-job-intelligence-system-v2.1.3.zip` to a new folder (not over the old one).
2. Open PowerShell in that folder and run:
   `python -m venv .venv` then `.venv\Scripts\Activate.ps1` then `pip install -r requirements.txt`
3. Point to your existing settings (same as before, `APP_ENV_FILE`) or copy `.env.example` to `.env` and fill it in. Never share `.env`.
4. `python main.py check` - fix anything it reports.

## 2. Try it offline first
`python main.py demo` - uses invented jobs, needs no accounts.

## 3. Preview the sheet upgrade (changes nothing)
`python main.py upgrade-sheet` shows the plan only. Only when you are happy: `python main.py upgrade-sheet --apply --confirm UPGRADE`. It makes hidden "Backup ..." tabs first, only adds columns/tabs at the end, and never deletes your data. If it is interrupted, run the same command again; it reuses the backups.
**If your workbook was already upgraded by v2.1.0**, run `python main.py setup-sheet` once to repair filter views and the Dashboard (a normal daily run does not).

## 4. Dry run (read-only)
`python main.py run --dry-run` - reads the Sheet, evaluates jobs, writes nothing, sends no e-mail, spends nothing.

## 5. Optional: switch off contact research
Contact research visits public company websites (respecting robots.txt, never LinkedIn). To disable it, set `CONTACT_RESEARCH_ENABLED=false`. Apify stays off unless you enable it and set a budget.

## 6. First real run (manual)
Run `python main.py run` yourself (or GitHub *Actions > Daily job run > Run workflow* with `mode` = production after a dry-run there). Check the Jobs, Decision Makers and Dashboard tabs.

## 7. Website (optional, Vercel Hobby)
Follow `docs/VERCEL_DEPLOYMENT.md`. Set the environment variables on Vercel yourself (never commit them). The site has no scheduler; it can only trigger the GitHub workflow, and production needs you to type `RUN PRODUCTION`. Rotate `SESSION_SECRET` to sign everyone out.

## 8. Scheduling (only when you decide)
The daily 9 AM IST run (`30 3 * * *`) stays OFF until you create the GitHub repository variable `ENABLE_SCHEDULED_PRODUCTION` with the exact value `true`. Delete the variable or set anything else to stop it. Use a private repository and keep secrets in GitHub Secrets.

## Known limitations
DNS rebinding (see `FINAL_SECURITY_AUDIT.md`), five open npm advisories needing major upgrades (not reachable from your use), per-instance login rate limit, "Verified" contacts are not SMTP-checked. The app never applies to jobs for you.
