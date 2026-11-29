# Architecture

## Data flow

```mermaid
flowchart LR
  subgraph Sources
    JS[JobSpy: Naukri, Indeed, LinkedIn, Glassdoor, Google]
    ATS[ATS boards: Greenhouse, Lever, Ashby, SmartRecruiters, Workday, ...]
    CP[Career pages: JSON-LD]
    AP[Apify actors - OPTIONAL, paid, off by default]
  end
  JS --> N[normalizer]
  ATS --> N
  CP --> N
  AP --> N
  N --> M[lifecycle.merge_into_master<br/>dedupe + history]
  SH[(Google Sheets<br/>Jobs = master)] --> M
  M --> E[eligibility.evaluate_job<br/>experience, salary, company, scoring]
  E --> SH
  E --> RH[Run History]
  SH --> V[Dashboard formulas + filter views]
  E --> D[daily digest] --> G[Gmail SMTP]
```

## Modules

| Folder | Responsibility |
|---|---|
| `config/` | `settings.py` (the only code that reads `.env`), `profile.py` (functions, search queries), `targets.yaml`, `company_seed.yaml` |
| `core/` | `Job` dataclass and the 70-column sheet schema, text helpers, HTTP client (timeouts, retries, per-host delay), log redaction |
| `connectors/` | One class per source. All return `ConnectorResult` containing common-schema `Job` objects. A failing connector never stops the run |
| `processing/` | `normalizer`, `geo_india`, `experience_filter`, `salary_filter`, `company_verification`, `scoring`, `eligibility`, `deduplication`, `lifecycle`, `ai_assist`, `pipeline` |
| `integrations/` | `google_sheets.py` (the database), `sheet_schema.py` (tabs, views), `store.py` (interface and in-memory test double), `email.py` |
| `reports/` | `daily_digest.py` |
| `demo/` | Invented sample postings for `python main.py demo` |

## Key design decisions

1. **Two-phase evaluation.** Extraction (numbers from text) is separate from the decision (thresholds). The numbers are stored in the sheet, so changing `MINIMUM_CTC_LPA` re-classifies existing rows on the next run without re-reading descriptions.
2. **Google Sheets is the only database.** No other DB is used. The `Store` interface exists so the pipeline can be tested without Google.
3. **Your edits are safe.** *Application Status*, *Applied Date*, *Follow-up Date* and *Personal Notes* exist only in the `Jobs` tab (the single master) and are never written for an existing row. Before every write the program re-reads the Job ID column and aborts without writing if rows were sorted, inserted or deleted meanwhile. There are no generated view tabs: categories are a column, and views are Google Sheets filter views (live, cannot go stale).
4. **History is permanent.** Jobs are never deleted. A job is `Closed` only if the board it came from was fetched completely and it was absent for `CLOSE_AFTER_MISSED_RUNS` runs; otherwise it can only become `Possibly Closed` after `STALE_AFTER_DAYS`. A failed source cannot close anything.
5. **Fail safe.** Each connector, each board and each record is isolated. Email failure does not fail the run; sheet failure does (so you notice).
6. **A score never overrides a rule.** Category precedence is in `FILTERING_LOGIC.md`.
7. **One definition of every category** (`processing/categories.py`) is imported by the eligibility engine, the sheet, its filter views, the Dashboard and the e-mail, so a label cannot drift between them.
8. **Polite scraping** (`core/reliability.py`, `core/http.py`): host spacing with jitter, bounded back-off, Retry-After, a per-host 429 cool-down and a per-site circuit breaker. A blocked source is left alone for the rest of the run; nothing evades a block (no proxies, logins or spoofing).
9. **Sheet layout** (`integrations/sheet_schema.py`, `google_sheets.py`, `dashboard.py`, `filter_views.py`, `migration.py`): Dashboard / Jobs / Company Registry / Run History (+ hidden AI Cache). The 16-tab legacy layout is only ever READ, by the migration.
7. **Cost control.** Apify needs four independent opt-ins and a dollar budget (see `CONFIGURATION.md`).


## AI, monitoring and discovery (added later)

- `integrations/ai_providers.py` (adapters + retry/backoff + redaction), `integrations/ai_router.py` (priority, fail-over, cool-downs, limits),
  `processing/ai_assist.py` (gates + usage counters), `processing/ai_cache.py` ("AI Cache" tab). See [AI_PROVIDERS.md](AI_PROVIDERS.md).
- `processing/monitoring.py`: source issues, alert de-duplication, change log, Company Registry work queue.
- `discovery/board_discovery.py`: verified ATS board finder (report only).
