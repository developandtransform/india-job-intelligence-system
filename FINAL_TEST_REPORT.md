# Final Test Report - v2.1.3

All runs were made from a **clean extraction of `india-job-intelligence-system-v2.1.3.zip`** (Linux, Python 3.13, Node 22). **Every automated test uses mocks or fakes. No live Google Sheet, Gmail, Apify, AI provider, search API, company website, GitHub Actions run or Vercel deployment was used.** "Passed" therefore means "correct against the fakes", not "verified live".

| Check | Result | Real or mocked |
|---|---|---|
| Python suite `pytest -q` | **842 passed**, 0 failed | Mocked (fake gspread, fake HTTP/DNS, stub connectors) |
| Python compile `compileall` | clean | n/a |
| Offline demo `python main.py demo` | runs, produces categorised sample output | Invented sample data, no network |
| Website tests `npm test` | **67 passed** | Mocked Google / GitHub |
| Website lint (`--max-warnings=0`) | clean | n/a |
| Website typecheck | clean | n/a |
| Production build `next build` | compiled successfully | Placeholder/no environment |
| Client-bundle secret scan `verify:bundle` | OK, 40 client files, no secrets or secret variable names | Real scan of the built bundle |
| ZIP scan | no `.env`, credential/service-account files, keys, tokens, `.git`, `node_modules`, caches; only `.env.example` templates | Real scan |
| `npm audit` | **5 advisories remain** (2 moderate, 1 high, 2 critical); production-only: 2 | Real npm registry data |

## What the new tests cover (all mocked)
- `test_v213_robots.py` (29): exact HTTP request sequence for robots.txt 404/410/400/451 (allow), 401/403/429 (disallow), 500/502/503/504 (disallow), timeout, connection failure, SSL error, DNS failure (zero requests), missing-Location redirect, caching per host and per run, successful parsing/enforcement, redirect and LinkedIn cases; end-to-end: after a failed robots.txt the company page is never fetched and the company is FAILED with no refresh date. These fail against v2.1.2.
- `test_v213_final_audit.py` (23): threshold boundaries; out-of-India drops; rejected jobs never reach the Sheet; interrupted-upgrade recovery; dry-run on a v2.0 workbook writes nothing; repeated runs keep Application Status, Personal Notes and Run Date; empty dataset twice; user columns/tabs survive; search-key scrubbing.
- Earlier suites cover migration and registry conflicts, older column layouts, Apify limits and failures, AI outages and rate limits, Gmail failures, GitHub dispatch failures, crawler security (private IPv4/IPv6, redirects, LinkedIn, page limit, time-budget recovery), missing/malformed config and credentials.

## Not tested (live)
The real Google Sheet and API quotas, real Gmail delivery, real Apify, AI providers, Google Programmable Search, real company websites and DNS (so DNS rebinding is untested), GitHub Actions and workflow dispatch, a deployed Vercel site, LibreOffice-calculated Dashboard formulas when LibreOffice is absent.
