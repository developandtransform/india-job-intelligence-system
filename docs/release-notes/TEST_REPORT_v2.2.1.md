# Test report - v2.2.1

Run from a **clean extraction of `india-job-intelligence-system-v2.2.1.zip`** (Linux, Python 3.13, Node 22).

**Mocked vs live.** Every test uses mocks or fakes: scripted fake AI providers (including fake Cloudflare HTTP responses), a fake clock, an in-memory sheet and a fake gspread workbook, and mocked Google/GitHub for the website. **No live AI provider, Cloudflare call, Google Sheet, Gmail, Apify, website crawl, GitHub Actions run or Vercel deployment was used.** The only non-test external access was reading Cloudflare's public documentation pages (deprecation changelog, pricing, model catalogue) to choose the model.

| Check | Result | Type |
|---|---|---|
| Python suite | **962 passed**, 0 failed (913 from v2.2.0 + 49 new) | mocked |
| `compileall` | clean | - |
| Offline demo | runs (rules-only, invented data) | no network |
| Website `npm ci`, lint, typecheck | pass | - |
| Website tests | **67 passed** (code unchanged) | mocked |
| Production build | compiled successfully | - |
| Client-bundle secret scan | OK, 40 files, no secrets | real scan |
| ZIP scan | no `.env`, credentials, keys, tokens, `.git`, `node_modules`, caches | real scan |

## New tests (`tests/test_v221_patch.py`, 49, all mocked)
* **Cloudflare:** new default in settings/.env.example/docs and free-tier wording; new default and other current models are used; five deprecated model ids left out with a clear message (and no key printed); request URL/model and `max_tokens` >= 2048; chat-completion answer shape read.
* **Company type:** no evidence = verification; explicit MNC quote = non-startup path with AI evidence recorded; invented quote ignored; vague wording ignored; "established/listed" accepted only if the quote says it; registry Startup record (2024, 500 staff) still rejects despite an AI "MNC"; startup self-description conflict and disagreeing models = verification; a source's label beats the AI; conservative label mapping table (8 cases).
* **Company age:** 11-case threshold table (12 years, 5 years, "over 5", "over 4", 2 years, age without headcount, low/straddling headcount, invalid values); never becomes a founding year; contradiction with a known founding year = verification; registry founding year/classification authoritative; end-to-end through the pipeline (accepted, headcount unknown, "experience" sentence rejected, too-young rejected); facts stored, reused without a model call, and replaced when the posting changes.
* **Job cap:** a second opinion uses no extra unit (old code stopped after one job); a failed attempt uses exactly one; fallback to another provider uses one; cache hits use none and are still served after the cap; jobs that never reached a model use none; per-provider limits and time budget still enforced independently; pipeline-level run with second opinions.
* **Regression check:** the cap tests and the Cloudflare default test were confirmed to FAIL against the v2.2.0 behaviour (restored afterwards).

## Not tested (live)
Cloudflare's real API (whether the chosen model answers in JSON mode on your account, real neuron usage), any other real provider, the real Sheet, Gmail, GitHub Actions, real company websites.
