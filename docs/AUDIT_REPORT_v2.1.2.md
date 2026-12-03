# v2.1.2 audit report - crawler redirect hardening

Scope: the two findings from the v2.1.1 review, both in `contacts/sources.py` (`PageFetcher`). Nothing else changed.

## Findings and fixes
| # | Finding | Root cause | Fix |
|---|---|---|---|
| 1 | LinkedIn requested via redirect | LinkedIn was checked on the original URL only, and after `_request()` had already followed redirects | LinkedIn domains (`linkedin.com`, all subdomains, `lnkd.in`; whole-label match) are rejected inside `check_url()`, i.e. before DNS and before any request, for the page, every redirect hop and robots.txt redirects. The old substring test (`"linkedin.com" in host`) also wrongly matched `notlinkedin.com`; that is gone. |
| 2 | Redirect destination fetched before its robots.txt was consulted | `_request()` followed cross-host redirects immediately; `get()` checked robots only afterwards | Per-hop order, all before the hop's request: scheme/port/credentials -> LinkedIn/blocked domain -> DNS (all addresses public) -> that host's robots.txt -> request. The after-the-fact checks in `get()` were removed. |
| 2b | robots.txt redirect policy was undefined | - | robots.txt fetches never call the robots lookup (no recursion); redirects allowed only within the same host (http->https), max 3, each hop validated; cross-host / private / LinkedIn / looping robots redirects are refused and the site is treated as off-limits. |

## Evidence (all mocked; assertions are on the recorded request sequence)
- Company site -> LinkedIn (9 URL variants incl. subdomains, uppercase, trailing dot, `lnkd.in`, protocol-relative, explicit port): requests = `[acme robots, acme page]` only; LinkedIn is never requested and its name is never even resolved by DNS.
- Direct LinkedIn URL: zero requests, zero DNS lookups.
- Redirect to a public host whose robots.txt disallows the path: `[acme robots, acme page, other robots]`; the destination page is never requested.
- Redirect to a public host that permits the path: `[acme robots, acme page, other robots, other page]`.
- 3-hop chain: each destination's robots.txt precedes its page request; chain stops before the first disallowed hop's page; chain hops to private IPs, IPv6 ULA, internal DNS or LinkedIn are never requested (nor their robots.txt).
- robots.txt -> private IP, -> LinkedIn, -> another public host, -> itself (loop): the destination is never requested, no recursive robots lookup, bounded requests; same-host http->https robots redirect is followed and honoured.
- Existing private-IP, DNS, redirect-loop and request-limit tests pass unchanged.
- **The new tests were run against the v2.1.1 code: 22 of 28 fail; against v2.1.2 all 28 pass.**

## Residual risks (unchanged, stated plainly)
1. **DNS rebinding is NOT fixed.** Addresses are validated, then the HTTP library resolves the name again when it connects, so a hostile DNS server may answer differently the second time. Bounded impact (text-only parsing, nothing executed, throw-away runner), not zero. Fix = pin the connection to the validated IP; not part of this patch.
2. Robots/DNS results are cached per host for the run, so a host's answer is not re-checked within the same run.
3. A same-host robots.txt redirect to a different *scheme* uses the other scheme's cache entry as designed; a robots.txt served on `www.` for an apex domain is treated as a refused cross-host redirect, which makes that apex off-limits (conservative; a company can still be researched through its own `www` URL).
4. Website dependency advisories from `docs/AUDIT_REPORT_v2.1.1.md` are unchanged.

## Tests: independently run vs mocked
All automated tests in this project use mocks/fakes (fake DNS, fake HTTP client, fake Google Sheets, mocked Google/GitHub for the website). **Run, from a clean extraction of the v2.1.2 ZIP:** `pytest -q` -> 790 passed; website `npm ci`, lint (0 warnings), typecheck, `npm test` -> 67 passed, `npm run build`, `npm run verify:bundle` -> OK.
**Not run:** any real HTTP request, real DNS, LinkedIn, the live Google Sheet, Google Search, GitHub, Vercel, or real e-mail. Behaviour against real servers (for example how a real server answers robots.txt) is therefore unverified.
