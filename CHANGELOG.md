# Changelog

See `docs/release-notes/CHANGELOG-v2.2.3.md` for the 2.2.3 patch (complete May-30 guard, accurate retirement diagnostics); `CHANGELOG-v2.2.2.md` for the 2.2.2 patch (Cloudflare default model replaced after the 2026-11-20 retirements), and `docs/release-notes/CHANGELOG-v2.2.1.md` for the 2.2.1 corrective release.

See `docs/release-notes/CHANGELOG-v2.2.0.md` for the 2.2.0 entry (AI-first multi-model job parsing).

See `docs/release-notes/CHANGELOG-v2.1.3.md` for the 2.1.3 entry (final security, reliability and regression release).

## 2.1.2 - crawler redirect hardening (patch; `contacts/sources.py` only)
### Fixed
* **LinkedIn could be requested through a redirect.** v2.1.1 checked only the original URL; a company site redirecting to `linkedin.com` was requested before the check ran. LinkedIn (`linkedin.com`, every subdomain, and the `lnkd.in` short-link domain; matched on whole domain labels, so `notlinkedin.com` is not caught by mistake) is now refused **before DNS and before any HTTP request, on every redirect hop and on robots.txt redirects**.
* **A redirect destination's page was fetched before its robots.txt was checked.** Every page hop now goes through, in this order and before its request: (1) scheme / port / credentials / internal-name check, (2) LinkedIn and blocked-domain check, (3) DNS - all addresses must be public, (4) that host's robots.txt must allow the path. Only then is it requested. The v2.1.1 after-the-fact check in `get()` is removed.
* **robots.txt redirect policy:** robots.txt requests never trigger another robots lookup (no recursion) and may be redirected only **within the same host** (e.g. http -> https), at most 3 hops, each hop validated. A cross-host, private, LinkedIn or looping robots.txt redirect is refused and the site is treated as off-limits (nothing from it is fetched).
### Tests
* New `tests/test_v212_patch.py` (28 test cases, all mocked). They assert the **exact recorded HTTP request sequence** (including robots.txt requests), not only the returned value. Against the v2.1.1 code 22 of them fail; against v2.1.2 all pass. Python total **790 passed**; website **67 passed** (unchanged), plus lint, typecheck, build, bundle scan.
* Existing private-IP, DNS, redirect-loop and request-limit tests pass unchanged.
### Still true (not fixed)
* **DNS rebinding remains a documented limitation**: addresses are validated, then the HTTP library resolves the name again to connect, so a hostile DNS server could answer differently the second time. This release does not change that. Pinning the connection to the validated address is a candidate for a later release.
* Dependency advisories reported by `npm audit` for the website (see `docs/AUDIT_REPORT_v2.1.1.md`) are unchanged.
### Unchanged
Eligibility, scoring, salary/experience rules, Sheets, migration, e-mail, Apify, AI providers, GitHub workflows.

## 2.1.1 - safety and correctness patch (no feature changes)
### Fixed
* **Filter views and Dashboard used the wrong Jobs columns on an upgraded v2.0 workbook.** Column letters were computed from the static v2.1 header list, but the upgrade appends the new columns at the END of an existing Jobs tab to preserve the old order (for example Job Status is column X in a v2.0 workbook, not AG; Run Date, Decision Maker Email and Contact Verification are at the far right). Filter-view formulas (`integrations/filter_views.py`) and the Dashboard formulas (`integrations/dashboard.py`, same defect) are now built from the **actual header row** of the Jobs tab, for both fresh v2.1 and upgraded v2.0 workbooks. A view that needs a column the workbook does not have yet (e.g. Run Date before the upgrade) is skipped rather than pointed at a wrong column. **If your workbook was already upgraded by v2.1.0, run `python main.py setup-sheet` once after installing v2.1.1**: it replaces the program's own filter views and regenerates the Dashboard with the correct columns (a normal daily run does not rebuild them).
* **Contact research could mark a half-researched company Complete.** When the per-run time budget expired inside a company, `research_company()` stopped its page loop but still returned Complete, so `run()` set *Next Refresh Due* (90 days). A time-budget interruption (during pages, or before the search step) now returns **Partial**: resumable, no *Next Refresh Due*, no *Last Researched*, attempt counter not incremented (a time-out is not a failure). Partial companies are resumed first on the next run.
* **`CONTACT_MAX_PAGES_PER_COMPANY` is now a real limit on page request attempts** (home page included, successful or not). Before, failed candidate pages did not count and up to twice the configured number of requests could be made. robots.txt lookups are separate (one per host, cached).
### Security
* **SSRF protection for company-website crawling** (`contacts/sources.py`). Company website URLs come from external job-source data, so every request is now validated first: http/https only; ports 80/443 only; no credentials in the URL; no localhost / `.local` / `.internal` / metadata names; the host is resolved and **every** returned IPv4/IPv6 address must be globally routable (loopback, private, link-local incl. 169.254.169.254, CGNAT, reserved, multicast, unspecified, documentation, IPv4-mapped/6to4/Teredo/NAT64 forms of those are refused; one bad answer among good ones rejects the host; DNS failure rejects). **Redirects are no longer followed automatically**: each `Location` is validated, then followed, at most 3 times, and a redirect to another host must also pass that host's robots.txt. The same guard applies to robots.txt requests (a robots.txt that redirects somewhere unsafe makes the site off-limits).
* Residual risk, stated plainly: the HTTP library resolves the hostname again when it connects, so DNS rebinding (a hostile DNS server answering differently the second time) is not excluded by validation alone. Pages are only parsed as text, never executed, and the job runs on a throw-away GitHub runner. Pinning the connection to the validated address would remove this and is a candidate for a later release.
### Tests
* New `tests/test_v211_patch.py` (81 tests, all mocked: Sheets, DNS, HTTP, clock). Python total **762 passed**; website **67 passed** (unchanged), plus lint, typecheck, production build and the client-bundle secret scan. Nothing live was contacted.
* One existing contact test relied on the old double-count (it needed the 7th candidate page with a limit of 3) and was changed to link the page from the home page; the contact tests now inject a mock resolver so they never touch real DNS.
### Unchanged (deliberately)
Eligibility thresholds and logic, experience/salary logic, scoring, e-mail logic, Apify and AI-provider configuration, sheet layout and column order, backup logic, upgrade behaviour, and every GitHub workflow gate (cron `30 3 * * *`, `ENABLE_SCHEDULED_PRODUCTION`, concurrency).

## 2.1.0 - strict eligibility gate, decision makers, Run Date, private website
### Eligibility gate
* **Jobs that fail a hard rule (salary below the minimum, experience above the maximum, location, ineligible company/type) are never inserted into the Jobs tab.** They are counted, with reasons, in Run History (*Rejected Jobs*, *Rejection Reasons*). Relevance (Strong/Possible) stays separate from eligibility. Jobs that fail no rule but need a fact checked are still stored under their verification category by default (`PERSIST_VERIFICATION_JOBS=true`; set `false` to keep only Strong/Possible/Paid Internship). No existing criterion was changed.
* `python main.py audit-eligibility` re-applies today's rules to rows already in the sheet and writes a CSV. **It changes nothing and deletes nothing**; removal is your decision.
### Run Date
* New *Run Date* column on Jobs: the Asia/Kolkata date the system first discovered the job, a real date formatted `yyyy-mm-dd` (sorts/filters correctly). Written once and never overwritten. Existing rows are back-filled only from real *First Seen* evidence, otherwise left blank. Two new filter views (*Discovered Today*, *Last 7 Days*).
### Decision makers (free sources only)
* New **Decision Makers** tab and Jobs columns (Primary Decision Maker, Designation, Email, Phone, LinkedIn, Contact Verification, Additional Contacts, Record ID). Research is once per company, cached, resumable, with per-run company/time/search caps, in the priority order Head of TA, Head of HR, TA Manager, HR Manager, Recruitment Manager, Hiring Manager, Recruitment Lead, Founder/Director.
* Sources: the company's own website pages (robots.txt respected, logins/CAPTCHAs never bypassed, rate-limited) and, optionally, public search snippets via Google's free Programmable Search tier. LinkedIn is never fetched. **No Apollo, Hunter, RocketReach, Lusha or paid Apify.** Emails/phones are only ever read from a page, never guessed or constructed. *Verified* means "published by the company on its own domain next to that person/role", **not** an SMTP deliverability check.
* Free-quota exhaustion pauses research for the run and resumes next run; there is no paid fallback.
### Website (`web/`, Vercel Hobby)
* Next.js App Router, React, TypeScript, Tailwind, Recharts, Lucide. Login, Overview, Jobs, Decision Makers, Companies, Automation/Run History. Private admin auth (signed HTTP-only cookie, CSRF, login rate limit, server-side checks on every API). Read-only Google Sheets access with cache and retry.
* *Run Dry Run* (default) / *Run Production* (typed confirmation) dispatch the existing `daily_jobs.yml` on `main` through a server-side API. The site never claims a run finished. No Vercel cron, no second scheduler. Guide: `docs/VERCEL_DEPLOYMENT.md`.
### Sheet upgrade and safety
* Schema change is additive and idempotent: new columns are appended at the right-hand end (the original columns are unchanged), new tabs are added, and **hidden backup tabs** of Jobs / Company Registry / Run History are made first. `python main.py upgrade-sheet` previews; `--apply --confirm UPGRADE` applies. A dry run on an un-upgraded workbook still works.
* Unchanged: cron `30 3 * * *`, `ENABLE_SCHEDULED_PRODUCTION` gate, `APP_ENV_FILE`, failure e-mail, workflow concurrency, Sheet ID, `.env` handling.
### Tests
* Python: 681 passed (new: gate/Run Date, contact discovery, Sheets upgrade/backup/idempotence/audit). Web: 67 passed, plus lint, typecheck, build and a client-bundle secret scan. **All of these use fakes/mocks; nothing was run against the live Google Sheet, live websites, Google Search or GitHub.**
* Existing tests deliberately updated because the gate changes behaviour: the rejected-job expectations (rejected jobs are no longer rows), header counts, workbook layout/idempotency, config listing, and run-history de-duplication expectations.
* Known limits: the login rate limit is per server instance on Vercel; sessions are stateless; contact search quality depends on what a company publishes (and on the optional free search key); industry is blank unless available; `STORE_OUT_OF_SCOPE_JOBS` is now moot because rejected jobs are never stored.

## 2.0.2 - Company Registry write atomicity and recovery (narrow)
Found by a second independent review: `clear()` followed by `update()` left the live registry empty if interrupted in between, and a re-run could treat that empty registry as the original.
* **No clear step any more:** the registry is written by one overwrite request that also blanks the leftover cells of the old content.
* **Journal + fingerprints:** a re-run classifies the live registry as original / migrated / anything else; anything else (empty, partial, edited) blocks with exit code 3, writes nothing and makes no new backup. Without a journal an empty registry next to existing jobs blocks unless `--accept-empty-registry`.
* **Restore from backup:** `migrate-sheet --restore-registry <folder>` (preview) and `--apply --confirm RESTORE`; verifies manifest + SHA-256, one overwrite request, read-back comparison; refuses on any mismatch.
* Module docstring corrected (it said nothing was cleared); MIGRATION.md rewritten for the real behaviour, with an explicit table of what a re-run does and does not guarantee, and step-by-step recovery.
* 11 new tests including the exact post-clear failure point; mutation-checked. Conflict blocking, custom-column preservation and validation are unchanged.
* Not changed: eligibility, salary/experience logic, e-mail logic and limits, Apify limits, AI configuration, workbook design, GitHub workflows, `.env` handling.

## 2.0.1 - Company Registry migration safety patch (narrow)
Found by an independent review of 2.0.0: the registry merge could silently drop populated data.
* **Conflicting duplicates block the migration.** `_merge_blank` silently kept the first value when two rows for one company (name variants such as `Flex` / `Flex Ltd`) held different non-empty values. Now any conflict in Classification, Founding Year, Employee Count, Evidence URL, Verification Status, Verified By, Suggested Classification or a custom column is listed as `BLOCKING` (sheet rows + both values) and `--apply` refuses before the backup and before any write. Complementary or identical duplicates still merge; Notes are joined; another name spelling and an earlier *Last Updated* are kept in Notes.
* **Custom registry columns are preserved** (appended after the standard columns) instead of being cleared; the daily run leaves them alone. Duplicate column headers, data under a blank header, and rows with data but no usable company name block the migration (they were dropped silently before).
* **Registry validation after writing** now compares every populated value, not only company names. Defensive grid resize before the in-place rewrite.
* Preview exits with code 3 while blocked. New tests: 20 (conflicts per field, three-way duplicates, blocked apply changes nothing and writes no backup, resolving unblocks, custom columns incl. idempotence and daily-run compatibility, nameless rows, header problems, validation, interrupted-migration completion).
* **Docs corrected:** `COMPANY_SEED_MODE` default is `strict` (FILTERING_LOGIC said `flag`); MIGRATION.md now states the Company Registry is rewritten in place with its values cleared first and has no hidden copy, exactly what the CSV backup does and does not preserve, and what `python main.py check` does on an old 16-tab workbook (stops with the migration message, exit 1, writes nothing) and on an interrupted migration.
* Not changed: eligibility, salary/experience logic, workbook design, e-mail logic and limits, Apify limits/spend controls, AI config, workflows and the scheduled gate, `.env` handling (verified by diff against 2.0.0: only `integrations/migration.py`, the migrate command in `main.py`, the migration tests and docs differ).

## 2.0.0 - four-tab workbook, evidence-based eligibility, redesigned digest

### Eligibility (priority 1-3)
* **Experience**: evidence ranking structured > title > description; an over-limit title is no longer diluted by a description phrase (fixes "12+ yrs" displayed as "2+ yrs"); contradictions keep both statements; `N+` above the limit rejects, `2+`/`3+` verify; correct reason text; senior titles (Director, VP, Head of ...) rejected when nothing contradicts them (`REJECT_SENIOR_TITLES`, default on). One existing test line changed deliberately: `3+ years` is now *verify* (spec table) instead of *excluded*.
* **Salary**: a full-time monthly figure that cannot reach the minimum even with a 1.5x allowance (`MONTHLY_CTC_REJECT_MARGIN`) is rejected; otherwise still verification, never assumed annual.
* **Company**: name matching on several keys (suffixes, "(India)", apostrophes, spacing); companies are queued for the registry only behind jobs that survive every other rule; unconfirmed **Suggested Classification** from the seed that counts only after you set Verification Status = Verified; registry header names modernised (old names still read); `registry-suggest` command.
* **Categories** defined once in `processing/categories.py`; new `Verification Tags` column keeps every kind of open question.
### Google Sheets (priority 4-5)
* Four visible tabs (Dashboard, Jobs, Company Registry, Run History) + hidden AI Cache. 11 named filter views; Application Status dropdown; new manual columns *Applied Date*, *Follow-up Date*; technical columns hidden; conditional colours.
* Dashboard: formulas only, three charts, source health, recent runs.
* Run History replaces Source Statistics + System Logs (record types Run / Connector / Source / Alert).
* `migrate-sheet` (preview, local backup with checksums, explicit `--confirm MIGRATE`, idempotent, validated, legacy tabs hidden not deleted), `setup-sheet`.
* A production run against an un-migrated workbook refuses to start and says how to migrate.
### E-mail (priority 6)
* Sections: A new qualifying, B updated, C new needing verification, D historical backlog (5/day). Reconciliation block, dynamic subject, no padding, no repeats, reasons for every verification case, fetched vs eligible made explicit.
### Apify / reliability / AI (priority 7-9)
* Built-in Apify defaults 20/20/20/20, $0.25, 1 query; `show-config` shows effective settings and their origin; per-actor Run History rows with requested vs received.
* Host spacing with jitter, Retry-After, bounded read-only POST retry, per-host cool-down, per-site circuit breaker (immediate on 429), per-source statistics.
* AI provider outage -> pause and single re-probe (bad keys stay off).
### Tests / docs
* 424 original tests kept (3 legacy-tab tests replaced by their four-tab equivalents); new suites `test_spec_*.py`. Docs: README, CONFIGURATION, ARCHITECTURE, CONNECTORS, TESTING, TROUBLESHOOTING, DATA_DICTIONARY, FILTERING_LOGIC, new MIGRATION and FORENSIC_AUDIT.
### Unchanged
Scheduled-production gate, `APP_ENV_FILE`, thresholds, target functions, Apify budget guards and token rotation/failover.
