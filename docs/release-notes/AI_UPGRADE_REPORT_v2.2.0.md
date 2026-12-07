# AI-first multi-model parsing - upgrade report (v2.2.0)

## 1. Providers and models discovered
I did **not** open your real `.env` (it is never part of the ZIP and I was not given it). What follows is what the project's configuration supports, with its default model for each slot. **Run `python main.py ai-providers` on your computer to see which of them YOUR `.env` actually enables** (it makes no network call and prints no key).

| Slot | Default model (`*_MODEL`) | Needs | Free basis used by the program | Default per-run cap |
|---|---|---|---|---|
| Groq | `openai/gpt-oss-20b` | `GROQ_API_KEY` | Groq free plan | 120 |
| Gemini | `gemini-3.8-flash` | `GEMINI_API_KEY` | Gemini API free tier ("pro" models excluded) | 60 |
| Cloudflare Workers AI | `@cf/meta/llama-3.1-8b-instruct` (DEPRECATED, replaced in v2.2.1) | `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID` | Workers AI free allocation | 60 |
| OpenRouter | `openrouter/free` (off by default) | `OPENROUTER_API_KEY`, `OPENROUTER_ENABLED=true` | only `openrouter/free` or `...:free` ids | 20 |
| Custom OpenAI-compatible | whatever `CUSTOM_MODEL` is (off by default) | URL + key + model + `CUSTOM_FREE_CONFIRMED=true` | only if you confirm it | 10 |

Each slot holds one model; every slot you have configured and that passes the free check is used. No provider, key or model was invented or added.

## 2. Priority and fallback
Configured order (default): `groq, gemini, cloudflare, openrouter`, custom last. For parsing, each job goes to the usable provider with the **most unused per-run capacity** (ties: this order), so all free quotas are used in parallel. On error the next provider is tried (rate limit -> cool-down, quota/bad key -> off for the run, 2 failures in a row -> paused then re-tried once, invalid JSON/unavailable model -> next provider). A second opinion always comes from a *different* provider. If none can answer, the job is `AI Processing Pending`.

## 3. Exact environment changes
Nothing is required. Optional additions to your `.env`/`APP_ENV_FILE`:
```
AI_PARSE_ENABLED=true
AI_PARSE_MAX_JOBS_PER_RUN=300
AI_PARSE_TIME_BUDGET_SECONDS=1200
AI_PARSE_VERIFY_MAX_PER_RUN=40
AI_PARSE_BACKFILL_MAX_PER_RUN=25
AI_PARSE_MIN_CONFIDENCE=0.6
AI_PARSE_MAX_CHARS=7000
CUSTOM_FREE_CONFIRMED=false
```
Changed code defaults (your own values still win): `GROQ_MAX_CALLS_PER_RUN` 120, `GEMINI_MAX_CALLS_PER_RUN` 60, `CLOUDFLARE_MAX_CALLS_PER_RUN` 60, `OPENROUTER_MAX_CALLS_PER_RUN` 20. If your `.env` sets these lower, parsing capacity per day is lower and more jobs wait as pending - raise them only within your provider's free quota.

## 4. Free-tier limitations
* The program only sees configuration, not your billing. Keep billing / paid plans OFF for every key. There is no paid-fallback setting.
* Providers can change free limits at any time; I did not verify current quotas (no live access). Check each provider's console.
* One request per job (plus a second only for uncertain ones): a large fetch can exceed a day's free quota; the surplus waits as pending and resumes on later runs.
* Providers that fail the free check are left out and are named in `ai-providers` output and the run log.

## 5. Deployment (Windows, beginner steps)
1. Extract the ZIP to a NEW folder; keep your existing `.env` outside it. `pip install -r requirements.txt` in your virtual environment.
2. `python main.py ai-providers` - confirm the list matches what you expect and that nothing you do not want is `USABLE`.
3. `python main.py check-ai` (real, tiny request per provider - uses free quota; optional).
4. `python main.py run --dry-run` first. Add `DRY_RUN_ALLOW_AI=true` only if you want the dry run to also call AI (uses free quota, still writes nothing).
5. One manual production run (`python main.py run`). Check the Jobs tab: `AI Processing Pending` rows, Raw Data (`ai`), and the *Source Statistics* `AI / parsing` row.
6. Nothing about the schedule changed: the 9 AM IST run stays OFF until you set `ENABLE_SCHEDULED_PRODUCTION=true` yourself. Set `AI_PARSE_ENABLED=false` to go back to the v2.1.3 behaviour at any time.
No sheet migration is needed (no columns or tabs added). The website is unchanged and was not rebuilt.

## 6. Known limitations
* Not tested with any live AI provider, live Sheet, or GitHub Actions (all tests mocked).
* Pending jobs wait for quota; very large daily fetches may keep a backlog. The Dashboard tab has no separate pending tile (use the *Needs Verification* view or Run History).
* New jobs that the rules already reject and AI could not read are not stored (they are re-read when fetched again).
* Evidence is checked for being present in the text, not for being true; misreadings of real sentences are caught only by the rules, the second model or your verification.
* Edits beyond the first 3,000 characters of a stored description are not noticed.
* If the provider free tier changes or billing is enabled by you, costs are possible; the program cannot detect that.
