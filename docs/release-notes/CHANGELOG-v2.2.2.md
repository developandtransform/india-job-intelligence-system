# v2.2.2 - Cloudflare default model replaced (final provider patch)

## Why
Cloudflare retired 16 text models on **2026-11-20** (date moved from 2026-11-15); they now answer HTTP 410 Gone, error code 5028
(developers.cloudflare.com/changelog/post/2026-11-05-planned-model-deprecations). That includes the v2.2.1 default
`@cf/meta/llama-3.2-3b-instruct`.

## Changes
* **New default `CLOUDFLARE_MODEL=@cf/google/gemma-4-26b-a4b-it`** (settings default, settings loader fallback, `.env.example`).
* **Guard** (`integrations/ai_free.py`): `CLOUDFLARE_DEPRECATED` is now a model -> retirement-date map holding the 14 earlier
  (2026-05-30) entries plus all 16 LLMs of 2026-11-20. Match is case/whitespace-insensitive. A retired model is left out and the
  diagnostic says the date, "HTTP 410 Gone" and the default to use. Scope = text-generation LLMs only; the TTS, image, speech,
  vision and embedding models in the same Cloudflare notice are intentionally not listed.
* Docs (`AI_PROVIDERS.md`, `AI_PARSING.md`), the provider's error example, and tests updated. 66 new/updated tests (`tests/test_v222_patch.py`).
* Unchanged: AI-first parsing, 26 fields, evidence/second opinions, free-only providers, load balancing, cache, AI Processing Pending,
  company rules, job cap, 2048 token cap, eligibility filters, Sheets, digest, dashboard, workflow, security, config precedence,
  `ENABLE_SCHEDULED_PRODUCTION` off by default.

## Why Gemma 4 26B A4B
* Listed by Cloudflare as a current replacement; no deprecation note; exact ID confirmed on its model page; 256k context.
* Chat-completion style `choices[]` reply, which the provider already reads.
* Published rate 9,091 neurons/M input and 27,273/M output tokens, versus 40,909 / 290,909 for `@cf/qwen/qwen3.8-27b`.
  Estimate (not measured): about 40-50 neurons per job = roughly 200 jobs/day inside the 10,000-neuron Workers Free allocation;
  Qwen 3.8 27B would allow only about 30/day.
* Free tier: Workers Free = 10,000 neurons/day, requests fail (are not billed) beyond it. The Gemma page itself does not mention a
  free tier; the allocation is described on the platform pricing page. Staying on the Free plan is up to you; Workers Paid would bill.

## Historical
CHANGELOG-v2.2.1 and earlier notes still name `llama-3.1-8b-instruct` / `llama-3.2-3b-instruct`; those are historical and labelled deprecated.
