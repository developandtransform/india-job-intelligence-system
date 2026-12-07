# Audit report - v2.2.1

Scope: review of v2.2.0 against the three reported issues, plus whatever those fixes touch. Method: code review, mocked tests, and reading Cloudflare's published documentation. **No live API, sheet, website, GitHub or Vercel access; no credentials read or changed.**

| # | Severity | Finding | Result |
|---|---|---|---|
| 1 | High (Cloudflare unusable) | Default `@cf/meta/llama-3.1-8b-instruct` deprecated by Cloudflare on 2026-05-30 (changelog 2026-05-08). Requests would fail; the provider would be switched off at runtime | **Fixed**: new default, deprecated-model guard with a clear message, docs/tests updated |
| 1b | High (found during the fix) | Cloudflare request capped output at 600 tokens; the 26-field parse reply would be truncated -> invalid JSON on every job | **Fixed**: 2048 |
| 2 | Medium | `company_type` / `company_age_years` extracted but never applied to company eligibility (jobs from MNCs or old startups stayed in Company Verification) | **Fixed** within the existing rule (see changelog); no threshold relaxed |
| 3 | Medium | Job cap counted successful replies including second opinions, so the cap allowed fewer jobs than configured and ignored failed attempts | **Fixed**: separate per-job counter |

## Checks that nothing was weakened
* Startup limits unchanged: age >= 5 and employees >= 90; an unknown or contradictory age/headcount still gives Verification Required. Tests cover 5 years (not proven), "over 5 years" (proven), 12 years with unknown/straddling/low headcount, 2 years (rejected), and age-vs-founding-year contradiction.
* Registry authority: registry classification, registry founding year, and the strict-mode seed check all take precedence over AI-read company facts (tests).
* MNC evidence: the quote must exist in the posting and itself name the class; invented quotes, vague wording, startup self-description, and disagreeing models all stay in verification (tests).
* The v2.2.0 rule-preservation table (14 boundary cases, with and without a model) and all 913 earlier tests still pass unchanged.

## Residual risks (none block use)
* **Model quality (Cloudflare).** `llama-3.2-3b-instruct` is a small model; weaker extraction is caught by evidence validation, the second-model check and the rules, but more fields may come back low-confidence. Choose a larger current model in `CLOUDFLARE_MODEL` if you prefer, within the free allocation.
* **Model name not exercised live.** I confirmed from Cloudflare's documentation that the chosen model is in the current catalogue and not on the deprecation list; whether it supports JSON mode on your account was not tested. If Cloudflare answers "JSON Mode couldn't be met" the router moves to the next provider (existing behaviour).
* **Free tier changes.** Cloudflare's neuron price/limits are as published when read (10,000 Neurons/day free; Workers Free has no paid rate). They can change; the program cannot see your plan. Keep Cloudflare on the Free plan.
* A statement such as "12 years" the model attributes to the company age is accepted if the quote has the word years and no experience wording; a misleading sentence could still be misread. Headcount >= 90 must also be proven, and the result is shown in the Company Evidence/Age columns ("stated") for your review.
* All earlier documented limitations (DNS rebinding, npm advisories, live behaviour untested) are unchanged.

Sources: Cloudflare "Planned model deprecations" changelog (developers.cloudflare.com/changelog/post/2026-05-08-planned-model-deprecations/), Workers AI pricing (developers.cloudflare.com/workers-ai/platform/pricing/), Workers AI model catalogue (developers.cloudflare.com/workers-ai/models/).
