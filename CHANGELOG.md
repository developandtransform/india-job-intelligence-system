# Changelog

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
