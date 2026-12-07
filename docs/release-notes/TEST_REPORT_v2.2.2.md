# Test report v2.2.2 (clean extraction of the final ZIP, Linux, Python 3.13)

All tests are MOCKED. No live network, Cloudflare, Google, Gmail, Vercel or GitHub call was made.

| Command | Result |
|---|---|
| `python -m pytest -q` | **1028 passed** (962 baseline + 66 new/updated for v2.2.2), 0 failed |
| `python -m compileall -q .` | clean |
| `python main.py ai-providers` | runs; default shows `@cf/google/gemma-4-26b-a4b-it`; no credentials in the environment so every provider is reported "NOT USED: credentials missing" |
| `python main.py demo` | runs on fake data |
| `cd web && npm ci` | 433 packages installed |
| `npm run lint` | clean (max-warnings=0) |
| `npm run typecheck` | clean |
| `npm test` | **67 passed** (5 files) |
| `npm run build` | succeeded |
| `npm run verify:bundle` | OK, 40 client files, no secrets |
| Security scans | the existing key-shape and workflow-gate tests are part of the 1028; ZIP checked for .env / credential / service-account files (none) |

Failures: none. Not run: anything live (see AUDIT_REPORT_v2.2.2.md "Not verified").
