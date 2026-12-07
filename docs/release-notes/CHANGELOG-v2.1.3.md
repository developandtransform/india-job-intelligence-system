# Changelog - v2.1.3 (final release: security, reliability and regression audit)

No features, services or integrations were added. Eligibility thresholds, experience/salary interpretation, company classification, scoring, e-mail structure and digest limits, Apify budgets, AI provider configuration and fallback order, the four-tab design, migration/backup guarantees, the Sheet ID, the workflow schedule and production gate, the `.env` architecture and the no-auto-apply policy are **unchanged**.

## Fixed
1. **robots.txt failures were treated as "allowed" (contacts/sources.py).** Now follows RFC 9309 section 2.3.1:
   - 2xx: parsed and enforced.
   - 4xx (404, 410, 400, 451, ...): "unavailable", the site may be crawled. **401, 403 and 429 are treated conservatively as disallow.**
   - 5xx: complete disallow for that host for the current run.
   - Timeout, connection failure, DNS failure, TLS error or any other retrieval error: complete disallow (fail closed).
   - Unsafe/cross-host/looping robots.txt redirects, LinkedIn and blocked domains: remain disallowed.
   - A failed robots.txt never leads to a company page request (tests assert the exact request sequence).
2. **Search API key could be written into the sheet (contacts/research.py).** An exception raised by the HTTP layer can contain the request URL, which carries the Google Programmable Search key as a query parameter; that text was stored in the hidden *Contact Research* tab's "Last Error" column. Error text is now scrubbed (`scrub()`: removes `key=`/token-style parameters and any configured secret value) before it is stored or logged.

## Dependencies (website, `web/`)
Updated within compatibility, all checks green after the change: `google-auth-library` 10.5.0 -> 10.9.1 (clears the gaxios / gcp-metadata / rimraf / glob / minimatch advisories), `zod` 3.25.76 -> 4.6.7 (memory-exhaustion advisory), `tailwindcss` and `@tailwindcss/postcss` 4.1.13 -> 4.1.18 (removes the `tar` advisory), top-level `postcss` 8.5.6 -> 8.5.34. `npm audit` advisories: 12 -> 5. The 5 that remain need major-version upgrades (Next 16, Vitest 5) and are documented in `FINAL_SECURITY_AUDIT.md`; the audit is **not** clean.

## Tests
`tests/test_v213_robots.py` (29) and `tests/test_v213_final_audit.py` (23), all mocked. Python **842 passed**; website **67 passed**. See `FINAL_TEST_REPORT.md`.

## Still true
DNS rebinding remains a documented, unfixed limitation (see `FINAL_SECURITY_AUDIT.md`).
