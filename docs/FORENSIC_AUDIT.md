# Forensic audit - production run #5 (26 Nov 2026)

Evidence used: the uploaded source ZIP (424 tests passing before any change), the Excel export of the Google Sheet (16 tabs), the GitHub Actions log of run #5 and the two e-mails. Nothing was assumed from the written brief without checking the code. **The ZIP has no `.git` folder, so the commit hash could not be verified from the ZIP itself**; the multi-token Apify code (`APIFY_TOKENS`, rotation, failover tests) is present, which matches 82cbfd1.

## 1. Numbers reconciled exactly
The Excel file shows 1,626 "rows" in *All Jobs* because Google exports blank formatted rows; the real data rows are **1,125**.

| Fact in the workbook | Value |
|---|---|
| Jobs first seen 2026-11-25 (run before) / 2026-11-26 (run #5) | 528 / 597 -> 1,125 |
| Category of all 1,125 jobs | Experience Verification 343, Company Verification 175, Excluded 607 (343+175+607 = 1,125). No job is Strong/Possible/Internship |
| *New Today* tab (325) | the 597 new jobs minus the 272 Excluded ones |
| Jobs marked as e-mailed | 30 on 25 Nov and 30 on 26 Nov (15 Experience + 15 Company each day) |

So the e-mail's **"597 new in scope"** means *597 new jobs stored, including 272 that were rejected* (the label was misleading). **"Experience Verification Required: 328 | Company: 160"** is *category total minus jobs already e-mailed before this e-mail was built*: 343 - 15 = 328 and 175 - 15 = 160. After the e-mail marked another 15+15 as reported, 313 and 145 remain unreported. The difference to the workbook (343/175) is therefore the e-mail cap (15 per category per day) plus the previous day's e-mail - not a data error. The e-mail also mixed 2-day-old backlog with new jobs and never said so.

`1,017 fetched` = JobSpy 682 + ATS 163 + Apify 172. After cross-source de-duplication and out-of-scope drops (183) the run stored 597 new jobs.

## 2. Root causes
| # | Finding | Evidence | Fix |
|---|---|---|---|
| 1 | **"12+ yrs" shown as "2+ yrs"** | `evaluate_experience` combined a title statement (`12+` -> Excluded) and a description statement (`2+` -> Verify) as a "conflict", set the minimum to the *lowest* figure and the display rebuilt from it. Reproduced on the real code | Evidence is now ranked (structured > title > description); an over-limit title is not diluted; true contradictions keep **both** texts (`Conflict: 12+ yrs (title) vs 0-2 yrs (description)`) |
| 2 | Wrong reason text: every open-ended `2+` job said "no explicit or consistent experience requirement found" | 58 of the 343 had a source but were labelled `...-conflict` | Only real contradictions are labelled conflict; open-ended minimums say so |
| 3 | `3+` was auto-rejected; spec says verify. Open-ended minimums were handled inconsistently | `classify_bounds` used `>= limit` | `N+` with N above the limit rejects; `2+`, `3+` verify |
| 4 | Senior roles queued for manual verification (Director, VP, Head of ...) | 285 of 343 Experience-Verification jobs have **no experience text at all**; many are senior titles | Narrow senior-title rule (`REJECT_SENIOR_TITLES`): rejected when nothing contradicts it |
| 5 | **Zero Strong Matches is structural, not a scoring bug** | 897 registry rows, **all blank/Unverified**; `COMPANY_SEED_MODE=strict` ignores the bundled seed; Indian listings rarely state pay. A Strong Match needs verified company + stated experience + stated CTC >= 8 LPA | Not weakened. The registry workflow was fixed (below); zero can still be the honest answer |
| 6 | **Company overload** | Of 175 Company-Verification jobs from 154 companies, only 12 companies (23 jobs) are in the seed; 141 are genuinely unknown. The registry was filled with the employers of *every* job, including rejected ones, and a seed-known company in strict mode was never even queued | Companies are queued only for jobs that survive every other rule; name variants resolve to one row (`Lowe's`=`Lowes`, `Flex (India)`=`Flex Ltd`); the seed provides an **unconfirmed Suggested Classification** that you confirm with one dropdown; confirmed data is used from then on |
| 7 | Monthly pay always "verify" | e.g. `2.4-3.6 LPA if annualised` for a Rs 20-30k/month job | Rejected when annualised x 1.5 is still under 8 LPA; otherwise verify (never assumed to be CTC) |
| 8 | **Apify limits 50/100 instead of 20** | The connector enforces the configured limit exactly (`maxItems` + slicing). The old `.env.example` shipped `LINKEDIN=50`, `NAUKRI=100`, per-actor `0.50`, 2 queries; your `APP_ENV_FILE` evidently contains those values (requests = 4, i.e. `MAX_QUERIES=1` *was* applied, so the secret is a mix). **Cannot be proven without reading the secret** | Template and built-in defaults now 20/20/20/20, $0.25, 1 query; `show-config` marks each value *set* or *DEFAULT*; effective settings are logged at the start of the Apify step. **Update the numbers inside `APP_ENV_FILE`** |
| 9 | Reported spend `$0.00` vs recorded `$0.0039` | e-mail rounded to 2 decimals | Shown with 4 decimals when below $0.01 in Run History; e-mail prints `$0.00` only when it is zero |
| 10 | **LinkedIn 429 (JobSpy)** both days | 3 errors per run: three queries each got 429, the breaker opened only after 3 failures | A 429/blocked answer opens the site's circuit breaker immediately; no retry in that run; other sites unaffected; jitter and LinkedIn minimum spacing |
| 11 | **NVIDIA Workday 429** both days | Separate from Apify. Workday search is a POST, which the HTTP layer never retried; each board hit the host again | Host spacing 2.5 s + jitter; read-only POST retried at most twice honouring Retry-After; then a per-host cool-down - remaining boards skipped and reported once |
| 12 | **AI: Gemini 503, Groq at its cap** | Run #5: Groq 40 calls/40 successes/44 retries (its per-run cap); Gemini 2 calls, 2 failures (HTTP 503 "high demand") -> switched off for the rest of the run; **153 jobs skipped as "AI unavailable"**, 84 skipped as already excluded, 59 thin text | A transient outage pauses the provider and re-probes it once after 5 minutes (then 10, 20 ...); bad keys stay off; rules remain authoritative; AI limits unchanged |
| 13 | 16 tabs | -- | 4 visible + hidden AI Cache, filter views, Dashboard formulas, migration |
| 14 | E-mail mixed new, old and capped jobs | -- | Sections A-D, reconciliation block, dynamic subject, no repeats, no padding |

## 3. What the new engine does to your real jobs (offline replay)
The 1,125 stored jobs were re-evaluated with the new rules on this machine (no network, no AI). Replay limits: the database does not keep every source hint (structured experience, remote flags), so a re-run on the real feed can differ. Among the 518 jobs that were waiting for manual verification (343 Experience + 175 Company), **90 are now rejected on the evidence** (74 monthly-pay figures far below 8 LPA, 16 senior titles / over-limit experience) - 90 fewer manual checks. No job was promoted to Strong/Possible by the replay (the rules still need stated pay and a verified company).

## 4. Not changed on purpose
Eligibility thresholds, target functions, the scoring weights, scheduled-production gate, `APP_ENV_FILE`, Apify budget guards, token rotation/failover logic.

## 5. Release 2.0.1 - Company Registry migration review (independent finding, fixed)
**Finding (confirmed, real):** in 2.0.0 `_merge_blank()` kept the first non-empty value when name-variant duplicate registry rows disagreed, so a conflicting Classification / Founding Year / Employee Count / Evidence URL / Verification Status / Verified By vanished without trace and without an entry in `plan.conflicts`. Custom columns of the old registry were also cleared (the registry is rewritten in place and only the standard columns were written back), and rows with data but no usable name were skipped. Because the Company Registry has no hidden copy, this was a genuine data-loss path (only the local CSV backup remained).

**Fix:** conflicts, headerless data, duplicate headers and nameless rows are now `plan.blocking`; `--apply` raises `MigrationBlocked` before the backup and before any write, and the preview exits with code 3. Custom columns are preserved. After writing, the migration re-reads the registry and verifies every populated value. Covered by 20 new tests (see CHANGELOG).

**Unresolved migration conflicts in the uploaded workbook export:** **none.** Evidence (build_plan on the exported file, offline): 897 registry rows, 897 distinct companies, **0 duplicate name variants, 0 blocking items, 0 custom columns, 0 data cells under blank headers, 0 nameless rows**; 1,125 jobs with 0 status conflicts. All **3,588 populated registry cells** (897 company names + 897 each of Notes, Last Updated, Verification Status) were found unchanged in the planned new registry (**0 lost**); 2 unconfirmed seed suggestions are added in a new column. **No populated registry value is silently discarded:** any value that cannot be carried over unambiguously stops the migration and is listed instead.

**Limits of this confirmation:** it covers the export you uploaded, not your live spreadsheet (which may have changed since); the preview command is the authoritative check on the live sheet. (Release 2.0.2 below removed the clear step altogether.)

**Documentation corrected:** seed-mode default (`strict`), in-place rewrite and clearing of the Company Registry, scope of the CSV backup (displayed values only; no formulas, formatting, dropdowns, filter views, charts, notes, widths, tab state or version history), and `python main.py check` on an old workbook (fails by design with the migration message, writes nothing) or an interrupted migration (use `migrate-sheet`, not `check`).

## 6. Release 2.0.2 - Company Registry write atomicity and recovery (independent finding, fixed)
**Finding (confirmed, real):** in 2.0.0/2.0.1 `Migrator.apply()` cleared the Company Registry (`rw.clear()`) and then wrote it (`rw.update()`) as two operations. A failure between them (network loss, quota error, killed process) left the live registry **empty**, with the original data only in the local CSV backup, and nothing stopped a re-run from reading that empty registry as the original. The existing interruption test covered only a half-filled Jobs tab. The module docstring also still claimed "nothing is cleared".

**Fix (all in `integrations/migration.py` and the migrate command of `main.py`):**
1. **The failure window no longer exists:** the registry is written by ONE overwrite request that also blanks every leftover cell of the old content; there is no clear step. (Google applies a single request as a whole or not at all per its documentation - not exercised against a live sheet.)
2. **A re-run can no longer mistake a damaged registry for the original.** A journal (`migration-journal.json` beside the backups) stores the phase and SHA-256 fingerprints of the original and the planned registry. While a migration is unfinished the live registry must equal one of them; empty, partial or edited registries **block** (exit code 3) and nothing is written. Without a journal, an empty registry next to existing jobs also blocks (`--accept-empty-registry` overrides when it truly was empty).
3. **Reliable recovery:** `python main.py migrate-sheet --restore-registry <backup folder>` (preview) and `--apply --confirm RESTORE`: verifies `manifest.json` and the CSV's SHA-256, restores with one overwrite request, reads back and compares, refuses on any mismatch. Conflict blocking, custom-column preservation and post-write validation are unchanged and covered by the same tests.

**Tests (11 new, 48 in the migration suite):** the exact reviewed failure point (registry wiped, write never completes) - original not recognised, rerun blocked, no new backup, restore from backup restores every cell, then the migration completes with all populated values carried over; failure before the write lands (original untouched, rerun completes); crash after the write (migrated registry accepted); partially written registry; empty registry without journal; foreign-sheet journal ignored; tampered backup refused; restore read-back failure; fingerprint properties; one-request/no-clear assertion; blocked plan writes no journal. **Mutation check:** disabling the state guard makes 3 of these tests fail and re-adding a `clear()` makes 2 fail, so they do detect regressions.

**What is and is not guaranteed (no overclaim):** a re-run continues only from a state it recognises (original or migrated registry); anything else stops with restore instructions. It is *not* guaranteed that every interruption can be completed by re-running: later steps (job blocks, Run History, layout, hiding tabs) are designed to be idempotent and are validated afterwards, not proven. If the journal file is also lost, a partly written or edited registry cannot be detected; Google's version history is then the only recovery. All of this is verified with a mocked Google API only; nothing was run against your live sheet.

**Unresolved migration conflicts in the uploaded export:** still none (re-checked after this change: 0 blocking items, 897 registry companies, 1,125 jobs).
