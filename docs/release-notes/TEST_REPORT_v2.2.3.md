# Test report v2.2.3 (clean extraction of the final ZIP, Linux, Python 3.13)

All tests are MOCKED. No live Cloudflare, Google, Gmail, Vercel or GitHub call was made.

| Command | Result |
|---|---|
| `python -m pytest -q` | **1058 passed** (1028 in v2.2.2 + 30 new), 0 failed |
| `python -m compileall -q .` | clean |
| `python main.py ai-providers` | runs; default `@cf/google/gemma-4-26b-a4b-it`; no credentials in the environment, so all providers "NOT USED: credentials missing" |
| `python main.py demo` | runs on fake data |
| `cd web && npm ci` | 433 packages |
| `npm run lint` / `npm run typecheck` / `npm run build` | all exit 0 |
| `npm test` | **67 passed** |
| `npm run verify:bundle` | OK, 40 client files, no secrets |
| ZIP scan | only `.env.example` files; no `.env`, credentials or service-account files; the only key-pattern match is the repo's own security test |

Failures: none. Not run: anything live (see AUDIT_REPORT_v2.2.3.md).
