# Final Security, Reliability and Regression Audit - v2.1.3

Scope: the whole project (Python pipeline, Google Sheets layer, contact research crawler, GitHub workflows, `web/` dashboard). Method: code review plus automated tests. **Every test is mocked** (fake Google Sheets, fake HTTP, fake DNS, mocked Google/GitHub for the website). **Nothing was run against the live Sheet, live APIs, live websites, GitHub or Vercel**, so live behaviour is unverified by this audit.

## Summary of findings

| # | Severity | Finding | Status | Blocks deployment? |
|---|----------|---------|--------|--------------------|
| 1 | Medium | robots.txt errors (5xx, timeouts, DNS/connection failures, 401/403/429) were treated as "allowed" | **Fixed** (RFC 9309 s.2.3.1, fail closed) | n/a |
| 2 | Medium | Search API key could be stored in the hidden *Contact Research* "Last Error" cell via exception text | **Fixed** (error text scrubbed) | n/a |
| 3 | Low | DNS rebinding not excluded by address validation | **Open - documented limitation** | No |
| 4 | Medium (dev/build only) | npm: `next` (moderate) with nested `postcss@8.4.31` (high) | **Open** - needs Next 16 (major) | No |
| 5 | Low in practice (dev only) | npm: `vitest` (critical), `tinypool` (critical), `@vitest/mocker` (moderate) | **Open** - needs Vitest 5 (major) | No |
| 6 | Informational | Login rate limit is per serverless instance | Open | No |
| 7 | Informational | Sessions are stateless signed cookies (cannot be revoked before expiry except by rotating `SESSION_SECRET`) | Open | No |
| 8 | Informational | "Verified" contact status is not an SMTP check | By design | No |
| 9 | Informational | Production runs do request real company websites unless `CONTACT_RESEARCH_ENABLED=false` | By design | No |
| 10 | Informational | Business-contact names/e-mails/phones from public company pages are stored in the user's own Sheet (data-protection awareness, not legal advice) | By design | No |
| 11 | Informational | Jobs with identical title, company and location are treated as duplicates | By design | No |

## Fixed findings

**1. robots.txt failure handling.** Previously any failure to read robots.txt could result in "allow". Now: 2xx parsed and enforced; 4xx treated as "no robots.txt" and allowed, except 401/403/429 which disallow; 5xx disallow for that host for the run; timeouts, connection/DNS/TLS errors and any other exception disallow; unsafe, cross-host or looping redirects, LinkedIn and blocked domains stay disallowed. Tests (`tests/test_v213_robots.py`) assert the exact recorded request sequence: after a failed robots.txt the only request ever made is the robots.txt request itself.

**2. Secret in sheet.** A `requests` exception can contain its URL; the Programmable Search key is a query parameter. That text could be written to the hidden *Contact Research* tab. `scrub()` now removes key/token parameters and any configured secret value before storing or logging. Test: `test_v213_final_audit.py` (search key scrubbing, using an obviously fake key).

## Open findings

**3. DNS rebinding (Low).** The crawler validates that every address a hostname resolves to is public, then the HTTP library resolves the name again when it connects. A hostile DNS server could answer differently the second time and point the second lookup at an internal address. *Actual impact:* requires an attacker who controls the DNS of a company site that appears in job data; the crawler only reads and parses text (it never executes content), runs on a throw-away GitHub runner with no internal network, and contact research can be switched off with `CONTACT_RESEARCH_ENABLED=false`. Not fixed in this release; pinning the connection to the validated address is the proper fix. **Not a deployment blocker.**

**4. `next` / nested `postcss` (npm audit: next moderate, postcss high).** Dependency path: `next@15.5.29 -> postcss@8.4.31` (Next bundles its own copy). The advisories concern stringifying attacker-controlled CSS (`</style>` XSS) and attacker-controlled `sourceMappingURL` comments. Exposure: the dashboard compiles only its own CSS at build time and never processes user-supplied CSS at runtime, so the vulnerable code paths are not reachable with attacker input. Fix path: Next 16.5.0 (semver-major). It was trialled in a scratch copy: it builds and the 67 tests pass, but the ESLint config breaks and the middleware convention is renamed, so it was **not adopted** (no unverified major framework change in a final release). Mitigation: no user CSS; private, login-protected dashboard; plan the Next 16 move as ordinary maintenance. **Not a deployment blocker.**

**5. `vitest` / `tinypool` / `@vitest/mocker` (dev dependencies only).** `vitest@3.2.7 -> tinypool@1.1.1`, `@vitest/mocker`. Prototype-pollution-to-code-execution in worker options and mock-registration path traversal. Exposure: the test runner only, on a developer machine or CI, running this project's own test files; not installed in or shipped to the Vercel runtime (`npm audit --omit=dev` lists only items 4). Fix path: Vitest 5.1.2 (major, requires Node 22.12+); a trial install of the Vitest 4 line failed in npm's resolver in the scratch copy, so no safe tested upgrade was demonstrated. Mitigation: run tests only on code you trust; never run `npm test` on untrusted branches. **Not a deployment blocker.**

**npm audit counts:** full tree 5 advisories (2 moderate, 1 high, 2 critical); production only (`--omit=dev`) 2 (1 moderate, 1 high - item 4). Before this release: 12 full tree / 8 production. Resolved: gaxios, gcp-metadata, rimraf, glob, minimatch (via google-auth-library 10.9.1), zod (4.6.7), tar (Tailwind 4.1.18), top-level postcss. **This audit is not clean and is not claimed to be.**

## Audit by area (what was checked)

**A. Eligibility.** Experience max 3, full-time min 8 LPA, internship stipend min 10,000/month, India location and remote eligibility, startup age 5+ and 90+ employees, ambiguity routed to the verification categories, rejected jobs never written to Jobs, Strong/Possible independent of eligibility: boundary tests pass; no threshold or rule changed.
**B. Sheets.** Four-tab design, v2.0 upgrade with hidden backups reused on retry, interrupted-upgrade recovery, idempotent repeat runs, filter views and Dashboard built from the real header, Run Date, manual columns (Application Status, Personal Notes) and extra user columns/tabs preserved, Dry Run writes nothing (tests use a fake gspread).
**C. Contact research.** LinkedIn/lnkd.in never requested (every hop, including redirects); SSRF checks for IPv4/IPv6; every redirect validated before it is requested; destination robots.txt checked before the page; robots failures fail closed; page limit counts every attempt; time-budget interruption gives resumable PARTIAL; no guessed e-mails or phone numbers; no login or CAPTCHA handling.
**D. Services and web.** Apify off by default with a 0 USD approved budget; AI fallback order and call limits unchanged; scheduled production still gated on `ENABLE_SCHEDULED_PRODUCTION == 'true'`; manual workflow defaults to dry-run; `vercel.json` has no crons and nothing deploys or changes schedules automatically; website: signed HttpOnly session cookie, CSRF token plus Origin check, scrypt password hashes, dispatch cooldown, production dispatch needs the typed phrase, GitHub token only on the server.
**E. Secrets.** No keys in source or docs (a test rejects key-shaped strings in the code base); `.env` is git-ignored and excluded from the ZIP; `APP_ENV_FILE` intact; no credential files packaged; client-bundle scan finds no secrets or secret variable names; the API routes never return credentials.

## Verdict

**READY WITH DOCUMENTED LIMITATIONS**

Limitations: items 3 to 5 above (DNS rebinding; build-time Next/PostCSS and dev-only Vitest advisories awaiting major upgrades) plus the informational items. There are no deployment blockers. Nothing here was verified against live services; follow `FINAL_DEPLOYMENT_GUIDE.md` (dry-run first, scheduling stays off until you approve it).
