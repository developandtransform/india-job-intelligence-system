# Testing

```powershell
pip install -r requirements-dev.txt
pytest -q
```
Result when this was written: see the final report (the original 424-test suite plus the new `test_spec_*.py` suites; three legacy-tab tests were replaced by their four-tab equivalents) (Python 3.12, Linux). `python -m compileall -q .` clean. `python main.py demo` runs.

## What the tests prove
- `test_spec_experience.py`, `test_spec_salary.py`, `test_spec_company.py`, `test_spec_config_ai_eligibility.py`: the new requirements - the experience spec table (fresher ... 12+), evidence ranking and conflicts, senior titles, monthly vs annual pay, stipend boundaries, name normalisation, registry suggestions/confirmation, hard-rule precedence, multiple verification flags, Apify limit chain and `show-config`, AI outage re-probe, `.env.example` hygiene, workflow gate.
- `test_spec_workbook.py`: the four-tab workbook on a fake Google API (tabs, hidden AI Cache, 11 filter views, dropdown, hidden technical columns, manual-field preservation across runs, Run History, alert memory) and the **Dashboard formulas calculated by LibreOffice** (skipped when LibreOffice is absent).
- `test_spec_migration.py`: dry-run changes nothing, confirmation word, local backup + checksums, merge by Job ID, duplicates, view-only jobs, status adoption/conflicts, registry merge, run-history conversion, idempotent second run, validation.
- `test_spec_digest.py`: new vs updated vs historical, caps, no repeats, reconciliation, subject, links, HTML escaping.
- `test_spec_reliability.py`: Retry-After, back-off, jitter, host cool-down, circuit breaker, bounded POST retry, connector isolation.
- `test_experience.py`, `test_salary.py`, `test_rules.py`: every row of the experience, CTC, stipend and company tables (0-3 eligible; 2-4, 3-5, 3+, 4+, 5+, 0-5 excluded; Rs 8,000 / 9,999 / 10,000 / 15,000; unpaid; undisclosed; 8,000-12,000; Rs 7 / 8 / 6-10 LPA; startup younger than 5 years, 89 employees, unknown headcount; non-startup with 20 employees), "up to" maximums, fixed/variable/monthly not treated as CTC, titles never inferring eligibility, universal experience limit.
- `test_location.py`: Indian cities, hybrid, relocation, remote with/without India eligibility, foreign locations.
- `test_company_registry.py`: unverified seed is flagged (and ignored in strict mode), verified registry rows, unknown companies queued, source-supplied data.
- `test_dedup_history.py`, `test_pipeline.py`: dedup across sources and runs, different locations, source-URL preservation, reposts, closure rules, manual status/notes preservation, history never deleted, dry run, threshold changes.
- `test_scoring.py`: bounds, explanation, ordering, score never overrides a rule.
- `test_sheets_store_fake.py`, `test_sheets_retries.py`, `test_dry_run_safety.py` (now on the Jobs / Company Registry / Run History layout): diff-only writes, manual-column protection, row-shift abort, retry of 429/5xx, no retry of 400/401/403/404, bounded attempts (fake worksheet / fake API errors).
- `test_http_retries.py`: retries, bounded back-off, no retry of 4xx, POST never retried, Retry-After honoured and capped, jitter configured (local loopback server only).
- `test_email_and_urls.py`: HTML escaping, URL validation, SMTP failure handling with a fake SMTP.
- `test_config.py`: defaults, `.env` loading and override, missing credentials, invalid Base64, only one env file.
- `test_connectors.py`, `test_apify_gemini_mocked.py`: parsers on fixtures; Apify gating, result limits, budget, isolation; Gemini cache/retry/limits.
- `test_apify_multi_token.py`: token parsing, rotation, failover, token-per-run, spending caps, and `show-config` (prints only the Apify token count - never a token, prefix or fragment; AI section unchanged; no network call).
- `test_ai_gemini_provider.py`, `test_ai_router.py`, `test_ai_usage_reduction.py`, `test_stage5_reliability.py`: AI providers (success, 404, 429, 503, timeout, bad key, malformed JSON, quota, fail-over, cool-down, call limits, redaction), 310-job synthetic run (rules-only jobs trigger no AI, ambiguous jobs do, cache hits, content-change invalidation, all-providers-down), board discovery, monitoring/alert de-duplication, change log, registry queue, digest caps, workflow safety. **All with fakes/mocks - none is a live test.**
- `test_security_and_workflow.py`: workflow cron, manual dispatch, exactly one secret, no artifacts/commits, `.gitignore`, no key-like strings.

## What is NOT tested (be aware)
- **Any live network call**: JobSpy sites, ATS endpoints, career pages, Apify, Gemini. The authoring environment could not reach them.
- **Real Google Sheets API behaviour** (filter views, charts, formatting requests, quota handling, dropdowns, and the migration itself against YOUR spreadsheet) and **real Gmail delivery**. The fakes mirror the logic, not Google.
- GitHub Actions execution.
Expect to fix small issues on your first real run. Always start with `python main.py check` then `python main.py run --dry-run`.

## Manual smoke test
`python main.py demo` runs the whole pipeline offline on 9 invented jobs and writes CSVs plus `digest_preview.html` to `demo_output/`.

## Running the whole suite (Windows PowerShell, local Python, GitHub Ubuntu)
```powershell
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q
```
All paths in the tests are calculated from the test file, so the project can live in any folder. Five tests in `tests/test_workflow_gate.py` run the real workflow shell scripts and need `bash` (Git for Windows, WSL, or any Linux runner); without it they are reported as *skipped*, never as passed.

## v2.1.0
`pytest -q` -> 842 passed at v2.1.3 (fakes only; v2.1.1 added `tests/test_v211_patch.py`). New files: `tests/test_v21_gate_and_run_date.py`, `tests/test_v21_contacts.py` (HTTP faked), `tests/test_v21_sheets_upgrade.py` (fake gspread: upgrade, backups, idempotence, Run Date, upsert, audit). Website: `cd web && npm run lint && npm run typecheck && npm test && npm run build && npm run verify:bundle` -> 67 tests (Google/GitHub mocked). **Not tested live:** the real Google Sheet, real company websites, Google Programmable Search, GitHub dispatch, a deployed Vercel site.

v2.1.2 added `tests/test_v212_patch.py` (28 mocked tests asserting the exact HTTP request sequence of the crawler: LinkedIn never requested, robots.txt checked before every redirect destination). Python total 790.

v2.1.3 added `tests/test_v213_robots.py` (29 mocked tests asserting the exact HTTP request sequence for every robots.txt outcome per RFC 9309) and `tests/test_v213_final_audit.py` (23 mocked regression tests: eligibility boundaries, interrupted upgrades, dry-run, repeat runs, empty runs, credential scrubbing). Python total 842; website 67. See `FINAL_TEST_REPORT.md`.
