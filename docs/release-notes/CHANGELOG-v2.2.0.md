# Changelog - v2.2.0 (AI-first multi-model job parsing)

Targeted upgrade. Unchanged: eligibility thresholds and rules, scoring, email design and digest limits, Apify budgets, scheduled workflow (`30 3 * * *`, `ENABLE_SCHEDULED_PRODUCTION` gate), deployment architecture, website, Sheet ID, `.env`/`APP_ENV_FILE` architecture, no-auto-apply policy, security safeguards.

## Added
* **`processing/ai_parse.py`** - structured job parser: 26 fields, each with value / confidence / verbatim evidence / status; evidence validation; cross-model verification; cache; resumable pending queue; measured statistics.
* **AI-first pipeline.** Every new posting is read by AI before `evaluate_job` classifies it. Stored jobs that are pending, edited, or pre-date v2.2.0 are read with leftover capacity. Evidence is interpreted by the existing deterministic rule code, so thresholds are untouched.
* **`AI Processing Pending`** category (verification group; never qualifying). `Needs Verification` view, Run History backlog and the digest category counts include it automatically; the digest layout is unchanged and pending jobs are not listed as job cards.
* **`integrations/ai_free.py`** - free-tier gate for providers/models (see docs/AI_PARSING.md). Applies to ALL AI use.
* Router: `spread` mode (most unused free capacity first) and `exclude` (second opinion from a different model).
* `python main.py ai-providers` - lists configured providers/models, usability and free basis, with no network call and no key shown.
* `Job.raw["ai"]` provenance (model, time, hash, state); Raw Data JSON is now always kept valid (whole keys dropped instead of cutting the text).
* Source Statistics `AI / parsing` row.

## Changed (defaults)
`GROQ_MAX_CALLS_PER_RUN` 40->120, `GEMINI_MAX_CALLS_PER_RUN` 20->60, `CLOUDFLARE_MAX_CALLS_PER_RUN` 20->60, `OPENROUTER_MAX_CALLS_PER_RUN` 10->20 (per-run safety caps so every job can be read; your own `.env` values win; check them against your provider quotas). A custom provider now needs `CUSTOM_FREE_CONFIRMED=true`. The older single-question AI helpers (experience-quote locator) are used only when AI parsing is switched off.

## New environment variables (all optional)
`AI_PARSE_ENABLED=true`, `AI_PARSE_MAX_JOBS_PER_RUN=300`, `AI_PARSE_TIME_BUDGET_SECONDS=1200`, `AI_PARSE_VERIFY_MAX_PER_RUN=40`, `AI_PARSE_BACKFILL_MAX_PER_RUN=25`, `AI_PARSE_MIN_CONFIDENCE=0.6`, `AI_PARSE_MAX_CHARS=7000`, `CUSTOM_FREE_CONFIRMED=false`. Nothing needs to be added for the upgrade to work.

## Behaviour to know
* No usable free provider (no keys, `AI_ENABLED=false`) = the Python rules classify as before, and the run log says AI parsing was not run. Providers present but out of quota = jobs wait as `AI Processing Pending`.
* A *new* job the rules already reject and AI could not read yet is not stored; it is retried when it is fetched again.

## Tests (all mocked)
`tests/test_v22_ai_parsing.py` (39), `tests/test_v22_rules_preserved.py` (31), one dry-run test. Python total **913 passed**. Not tested live.
