# v2.1.1 audit report - safety and correctness patch

Scope: the three issues from the independent v2.1.0 review, plus the related defects found while fixing them. No features, thresholds, scoring, e-mail logic, Apify/AI configuration, sheet layout, backup logic or workflow gates were changed.

## Findings and fixes
| # | Finding | Severity | Root cause | Fix | Proof (mocked) |
|---|---|---|---|---|---|
| 1 | Filter views point at wrong columns on an upgraded v2.0 workbook | High (views silently filter on the wrong data) | `_L()` used static `S.JOBS_HEADERS`; the upgrade appends new columns at the end | Formulas built from the **actual** Jobs header row; views whose column is absent are skipped | `test_upgraded_v20_workbook_filter_formulas_point_at_the_real_columns` applies the real upgrade to a v2.0 workbook and checks every formula (Strong, Possible, Paid Internship, Needs Verification, Rejected, Closed, New Today, Run Date x2, DM Email, DM Phone, Verified Contact) references exactly the intended columns; fresh-workbook, double-prepare and missing-column cases too |
| 1b | **Same defect in the Dashboard formulas** (found while fixing #1) | High | `dashboard._jobs()` also used the static header list | `build_grid()` takes the real header row | `test_dashboard_formulas_also_use_the_real_job_status_column...` |
| 2 | Time-budget expiry mid-company returned Complete and set a 90-day refresh | High (data silently incomplete for 90 days) | page loop `break` on deadline fell through to `COMPLETE` | Interruption -> `Partial`: resumable, no Next Refresh Due / Last Researched, Attempts not incremented; also covers expiry before the search step | fake-clock tests: Partial after expiry, queued as `resume` (even a year later), next run completes it and only then sets the refresh date |
| 3 | SSRF via company website URLs from job-source data | High | arbitrary URLs, automatic redirects, no address validation | scheme/port/credential/name checks; DNS resolution with **all** IPv4/IPv6 answers required to be global; manual redirects (max 3) each validated; same guard on robots.txt; redirect hop must pass its own robots.txt | 25 unsafe-URL cases, 25 non-public / 4 public address cases, internal DNS, mixed answers, DNS failure, public->private redirects, redirect loop, robots.txt redirect, researcher end-to-end with hostile website values: **no request ever reaches an unsafe host** |
| 4 | `CONTACT_MAX_PAGES_PER_COMPANY` not a real request limit | Medium | only successful pages counted; candidate list was 2x the limit | every page request attempt counts (home page included); candidates capped at the limit | all-404 site with limit 3 -> exactly 3 page requests; limit 1 -> 1 |

Each new test was verified to **fail** when its fix is deliberately reverted (filter columns, Partial status, automatic redirects, request counting) and pass again after restoring.

## Residual risks / items not changed
1. **DNS rebinding window (SSRF).** Validation resolves the name, then the HTTP library resolves it again to connect. A hostile DNS server could answer differently the second time. Impact is bounded (text-only parsing, nothing executed, throw-away runner) but not zero. Proper fix: pin the connection to the validated IP (custom adapter). Not done in a narrow patch.
2. **`npm audit --omit=dev` reports 8 advisories (6 moderate, 2 high)** in transitive packages of the website (`postcss <=8.5.22` via Next.js/Tailwind, `glob`/`minimatch`, `zod <4.6.6` memory exhaustion on oversized collections). They are build-time or need attacker-controlled CSS/input the site never accepts, and I did not change dependency versions in this patch (risk of breaking the build). Recommended follow-up: a dependency-update release after the maintainers' fixed versions are tested.
3. Carried over from v2.1.0 (unchanged): "Verified" contact means published on the company's own domain, not an SMTP check; the login rate limit is per Vercel instance; sessions are stateless.
4. Redirect hops reuse the per-host DNS cache; a host validated once in a run is not re-resolved for the remainder of that run.

## Tests: actually run vs not run
**Run, from a clean extraction of `india-job-intelligence-system-v2.1.1.zip` (all with fakes/mocks):**
- `pytest -q` -> **762 passed** (includes 81 new in `tests/test_v211_patch.py`; all v2.0/v2.1 upgrade and data-preservation tests unchanged and passing).
- Website: `npm ci`, `npm run lint` (0 warnings), `npm run typecheck`, `npm test` -> **67 passed**, `npm run build` (placeholder env), `npm run verify:bundle` -> OK, 40 client files, no secrets.

**NOT run (by instruction or not possible here):** anything against the live Google Sheet, live company websites or real DNS, Google Programmable Search, GitHub API/Actions, Vercel deployment, a real Gmail send. The Sheets behaviour is verified against an in-memory fake of gspread, not the real Sheets API; filter-view formulas were checked structurally (which column each references), not by opening them in Google Sheets.

## Recommended before use (action for a workbook already upgraded by v2.1.0)
A workbook that v2.1.0 already upgraded has filter views **and a Dashboard** built with the wrong column letters, and an ordinary daily run will not rebuild them (it only does so while the schema still needs upgrading). After installing v2.1.1 run, once:

    python main.py setup-sheet

It replaces the filter views that have the program's own names (never duplicating them) and regenerates the Dashboard tab from the actual Jobs header row. It does not touch job rows, and it does not delete views you made yourself under other names. It writes to your Sheet, so run it deliberately (I did not run it anywhere). A workbook that has not been upgraded yet gets correct views automatically when the upgrade is applied. As always, `python main.py upgrade-sheet` previews the structural upgrade first.
