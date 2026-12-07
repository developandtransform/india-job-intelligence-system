# v2.2.3 - Cloudflare guard completed and diagnostics corrected

## Changes
1. **Guard completed.** Added `@cf/microsoft/phi-2` and `@cf/defog/sqlcoder-7b-2` (deprecated 2026-05-30). The May-30 text-generation list is now 16 models,
   the Nov-20 list 16. Left out on purpose (not text-generation LLMs): `@cf/unum/uform-gen2-qwen-500m` (Image-to-Text) and
   `@cf/facebook/bart-large-cnn` (Summarization). Both are in the same 2026-05-08 notice, which therefore lists 18 models.
2. **Diagnostics corrected.** v2.2.2 described every retired model as "HTTP 410". Per Cloudflare, only the 2026-11-20 notice documents
   HTTP 410 (error 5028); the 2026-05-30 notice documents no error behaviour. The program now reports three separate cases:
   * HTTP 410 - the 2026-11-20 models;
   * retired / aliased / unavailable with no documented code - the 2026-05-30 models (no code is claimed);
   * skipped to stay free-only - Workers Paid-only models (HTTP 403, error 5035 on Workers Free, since 2026-07-28: kimi-k2.6, kimi-k2.7-code, glm-5.2).
3. **Alias cannot bypass free-only.** `@cf/moonshotai/kimi-k2.5` is aliased by Cloudflare to `kimi-k2.6` (higher price; later Workers Paid-only
   and retired 2026-11-20). The guard follows the alias and checks the target, so kimi-k2.5 is skipped with an explicit "ALIASED" message.
4. Docs (`AI_PROVIDERS.md`, `AI_PARSING.md`, `.env.example`) and the JSON-mode note updated. +30 tests (`tests/test_v223_patch.py`; one wording assertion in `test_v222_patch.py`).

## Unchanged
Gemma 4 default, Nov-20 guard, 2048-token cap, 26 fields, fallback/load balancing, eligibility, Sheets/Gmail/Vercel, workflow, manual
production safeguards, `ENABLE_SCHEDULED_PRODUCTION` off by default.

Note: CHANGELOG-v2.2.2 (historical) says retired models return HTTP 410; that was too broad - corrected here.
