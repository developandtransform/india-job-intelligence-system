# AI-first job parsing (v2.2.0)

Every job the automation fetches is read by AI **before** it is classified. This page explains how, what is free, and what can go wrong.

## Flow
Job fetching -> full text -> **multi-model AI parsing** -> structured validation -> **evidence validation** -> eligibility rules (unchanged) -> Google Sheet -> daily digest.

1. **Queue.** New postings first (the ones the rules already reject go last), then stored jobs that are `AI Processing Pending` or whose text changed, then older stored jobs from before v2.2.0 (`AI_PARSE_BACKFILL_MAX_PER_RUN` per run).
2. **Cache.** The key is a hash of the normalised title, company, location and the first 3,000 characters of the description (what the sheet keeps). Same job = no new call. A changed description = a new key = parsed again. Results live in the existing *AI Cache* tab (kind `jobparse`).
3. **One free model per job, spread across all providers.** The provider with the most unused per-run capacity goes first (ties: your `AI_PROVIDER_ORDER`). A failing provider falls back to the next one (rate limit, timeout, quota, bad JSON, unavailable model).
4. **Extraction.** 26 fields (experience min/max/text, salary min/max/currency/period, CTC, fixed, variable, bonus, stipend, employment type, location, work mode, India remote eligibility, qualifications, required/preferred skills, responsibilities, company type, founding year, company age, employee count, title, company). Each carries **value, confidence, evidence quote, status** (`extracted`, `not_stated`, `conflicting`, `unsupported`, `low_confidence`).
5. **Evidence validation.** A value whose quote is not found, word for word, in the job text (title, company, location, description, source metadata) is `unsupported` and ignored. Numbers that decide eligibility must appear in their own quote.
6. **Rules decide, on the verified quote.** The model never supplies the number that decides eligibility: the existing experience/salary parsers read its *quote*. So a monthly figure is not turned into an annual CTC, and titles are never used to infer experience.
7. **Cross-model verification.** If a critical field is low-confidence, unsupported or conflicting, or the AI quote and the rules clearly disagree, a *different* model is asked (`AI_PARSE_VERIFY_MAX_PER_RUN`). Agreement raises confidence; disagreement makes the field `conflicting` and the job goes to the verification categories. Both statements are kept.
8. **Pending queue.** If no free capacity is left (quota, rate limit, outage, per-run cap, time budget) the job is stored as **AI Processing Pending** (a verification category, never Strong/Possible) and retried next run. A *new* job that the rules already reject and that could not be read is not stored (nothing to show) and is counted as `deferred_not_stored`; it is fetched and read again on a later run.

## What AI may and may not change
* It may fill what the rules could not read (experience, pay), add a **conflict** (-> verification), add a rejection with verified evidence (e.g. a quoted "Part-time position"), mark India eligibility only with a quote that names India, and fill empty skills/responsibilities columns.
* It can never lower a threshold or make a job Strong/Possible. Eligibility rules are identical to v2.1.3 (tests run the same boundary table with and without a model).

## Free-tier policy (never paid)
`python main.py ai-providers` shows, without any network call, which providers/models are configured and which are used.

| Provider | Used when | Left out when |
|---|---|---|
| Groq | key set, `GROQ_ENABLED=true` | no key |
| Gemini | key set, model name has no "pro" | "pro" model (not in the free tier) |
| Cloudflare Workers AI | token + account id set, model not deprecated by Cloudflare | missing either, or a model Cloudflare retired on 2026-05-30 or 2026-11-20 (e.g. the old defaults `llama-3.1-8b-instruct`, `llama-3.2-3b-instruct`). The guard covers text-generation LLMs only (not the image-to-text `uform-gen2-qwen-500m` or summarization `bart-large-cnn` models from the May notice). Three cases are reported separately: HTTP 410 (2026-11-20 list), retired/aliased with no documented 410 (2026-05-30 list; `kimi-k2.5` is aliased by Cloudflare to `kimi-k2.6`), and skipped to stay free-only (Workers Paid-only models, including an alias's target) |
| OpenRouter | model is `openrouter/free` or ends in `:free` | any other model id |
| Custom OpenAI-compatible | `CUSTOM_FREE_CONFIRMED=true` **and** URL/key/model | default: free status cannot be established |

**Limit of this check:** it works from configuration only. If you enable billing / a paid plan on a Groq, Gemini or Cloudflare account, those keys can incur cost and the program cannot see it. Keep billing OFF. The program has no setting that allows paid fallback.

## Company facts from the posting (v2.2.1)
* **Company type.** An explicit, quote-verified statement that the company is an **MNC / multinational**, a **large Indian company**, or an **established / listed / Fortune-ranked company** lets the existing non-startup rule apply (no age or headcount limit), exactly as a source's own "MNC" label does. The Company Registry stays authoritative (a registry classification, including the strict-mode seed check, is decided first); a source's own label wins over the AI's; a posting that also calls itself a startup, or two models that disagree, = verification. Banks/consultancies are never inferred from wording.
* **Company age.** An explicit "N years old" statement counts toward the 5-year startup threshold **only when no founding year is known**, never becomes a founding year, and never passes on its own (headcount >= 90 must also be proven). "over N years" is a lower bound; a plain "N years" is read with +/-1 year of slack (so "5 years" still needs verification). If it disagrees with a known founding year -> verification. Registry founding year wins.

## Job cap (v2.2.1)
`AI_PARSE_MAX_JOBS_PER_RUN` counts **jobs sent to the models**: one unit per job, whether the first provider fails, another answers, or a second opinion is requested. Cache hits and jobs waiting for capacity use no unit. Per-provider call limits and the time budget are enforced separately.

## Where things appear in the Sheet
* Existing columns are filled: Experience Min/Max/Source, salary/CTC/stipend columns, India Remote Eligibility, Employment Type, Required/Preferred Skills, Responsibilities (only when empty).
* **Raw Data** starts with a small `ai` record: state (`parsed`/`pending`), model(s) (`provider/model`), time, text hash, attempts, last error kind, whether a second model verified it.
* Full per-field value/confidence/evidence is in the *AI Cache* tab. No new tabs or columns are added; manual columns are never touched.
* **Source Statistics** gets an `AI / parsing` row: jobs read, cache hits, pending (and why), deferred, second opinions, conflicts, unsupported/low-confidence fields, malformed replies, jobs per model, errors per kind.

## Limits and honest caveats
* One request per job: capacity is bounded by each provider's free daily quota and your `*_MAX_CALLS_PER_RUN`. Excess jobs wait as pending; they are not lost or guessed.
* A parse is not applied again while the stored job is unchanged (edits to the first 3,000 characters trigger a re-read; changes beyond that are not noticed).
* Quotes are checked for presence, not truth: a model can quote a real sentence and misread it. Uncertain or conflicting cases go to a second model and then to verification.
* Not tested against any live provider (see `FINAL_TEST_REPORT_v2.2.0.md`).
