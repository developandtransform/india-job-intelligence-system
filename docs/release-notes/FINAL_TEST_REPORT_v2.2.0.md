# Test report - v2.2.0 (AI-first multi-model parsing)

Run from a **clean extraction of `india-job-intelligence-system-v2.2.0.zip`** (Linux, Python 3.13, Node 22). **Every test uses mocks/fakes** (scripted fake AI providers, fake gspread sheet, fake clock, mocked Google/GitHub for the website). **No live AI provider, Google Sheet, Gmail, Apify, website crawl, GitHub Actions run or Vercel deployment was used.**

| Check | Result |
|---|---|
| Python suite | **913 passed**, 0 failed (842 existing + 71 new) |
| `compileall` | clean |
| Offline demo | runs (rules-only: no AI keys in the demo) |
| Website: `npm ci`, lint, typecheck, `npm test`, build, `verify:bundle` | all pass; 67 tests; 40 client files scanned, no secrets (website code unchanged) |
| ZIP scan | no `.env`, credentials, keys, tokens, `.git`, `node_modules`, caches; only `.env.example` templates |

## New tests (all mocked)
* `tests/test_v22_ai_parsing.py` (39): every fetched job is sent to AI with full text, title, company, location, source metadata; jobs the rules already reject are still read; evidence validation (hallucinated quote ignored, low confidence, quote normalisation, numbers must appear in their quote); monthly pay is never converted to annual; conflicting statements kept and routed to verification; rules-vs-AI pay disagreement -> verification; second-model verification (called only when uncertain, goes to a different provider, agreement/disagreement); free capacity spread over providers; fallback on rate limit, malformed JSON, timeout, transient error, bad model, bad key, invalid structure; quota exhaustion -> `AI Processing Pending` -> resume next run; all providers down; pending + rules-rejected = deferred not stored; per-run job cap and time budget; cache hits, changed description re-parsed, cache tab round trip; second daily run makes zero calls and keeps manual fields; edited stored job re-parsed; older stored jobs backfilled without being demoted; skills/company facts/provenance stored, oversize Raw Data keeps the AI record; employment type and India-remote only from verified evidence; free-only provider selection (paid OpenRouter model, "pro" Gemini, unconfirmed custom excluded); missing credentials -> rules only; thresholds/Apify defaults unchanged; no key in stored error text; statistics row; pending category semantics.
* `tests/test_v22_rules_preserved.py` (31): the full v2.1.3 eligibility boundary table (14 cases) run through the AI-first pipeline with a model that finds nothing **and** with a faithful model: identical outcomes; a lying model cannot rescue a rejected job; Google Sheet round trip on the fake gspread (pending rows, resume, manual fields, AI Cache tab); `ai-providers` command shows models, hides keys.
* `tests/test_dry_run_safety.py`: dry run with AI parsing reads jobs and writes nothing.

## Not tested (live)
Real provider APIs (formats, quotas, latency, whether a given free tier is still free), real Sheets quotas with large AI Cache writes, GitHub Actions runtime with long parse queues, any real company site.
