# Changelog - v2.2.1 (consolidated corrective release)

Targeted patch on v2.2.0. Unchanged: eligibility thresholds and rules (5-year / 90-employee startup limits included), evidence checks, salary handling, cache behaviour, pending queue, free-only provider selection, Google Sheets design and migration, email, Apify budgets, GitHub workflow and its gates, website.

## 1. Cloudflare model
* Cloudflare deprecated `@cf/meta/llama-3.1-8b-instruct` (and `-awq`, `llama-3.1-70b`, `llama-3-8b`, `mistral-7b`, `gemma-7b` and others) on **30 May 2026** (Cloudflare changelog "Planned model deprecations", 2026-05-08).
* New default: **`@cf/meta/llama-3.2-3b-instruct`** (listed in the current Workers AI catalogue, not on the deprecation list, same answer format as before, lowest published neuron price per input token among the small text models; the job parse is input-heavy: roughly 30-40 neurons per job). Cloudflare's own suggested successors (`@cf/zai-org/glm-4.7-flash`, `@cf/google/gemma-4-26b-a4b-it`) can be set in `CLOUDFLARE_MODEL`.
* **Free-tier limit stated explicitly** (`.env.example`, `docs/AI_PROVIDERS.md`): Workers **Free** plan = 10,000 Neurons/day, resets 00:00 UTC; above that requests *fail* - they are not billed unless you move to the paid Workers plan, which you must not do for this project.
* A deprecated model still set in an existing `.env` is now **left out with a clear message** (`python main.py ai-providers`) instead of failing on every request. Nothing is switched silently.
* Related defect found while testing: the Cloudflare request capped replies at **600 tokens**, too small for the 26-field v2.2.0 parse (it would have been cut off mid-JSON). Raised to 2048.
* Cloudflare answers in chat-completion shape (`choices[0].message.content`, used by newer models) are now read too.

## 2. Company enrichment (`company_type`, `company_age_years`)
* **Company type.** An evidence-verified, explicit statement that the company is an **MNC / multinational**, **large Indian company** or **established/listed/Fortune-ranked company** is passed to the existing company rule, where the non-startup path applies (no age/headcount limit). Rules: the quote itself must name the class; vague words never qualify; banks/consultancies are never inferred from wording; the Company Registry (including the strict-mode seed check) is decided first and stays authoritative; a source's own label beats the AI's; a posting that calls itself a startup, or two models that disagree, stays in verification.
* **Company age.** An explicit "N years old" statement counts toward the unchanged 5-year threshold only when **no founding year** is known; it is never turned into a founding year and never passes alone (headcount >= 90 must also be proven). "over N years" = lower bound; plain "N years" is read with +/-1 year of slack (so "5 years" still needs verification). Text about work experience is never accepted. A stated age that contradicts a known founding year = verification. A registry founding year always wins.
* Company facts are rebuilt on every fresh parse (a changed posting cannot keep stale facts) and persist in Raw Data like the other AI company facts. `company_type` and `company_age_years` now also count as critical fields for the second-model check.

## 3. AI parsing job cap
`AI_PARSE_MAX_JOBS_PER_RUN` now uses its own counter (`jobs_attempted`): **one unit per job sent to the models** - a second opinion costs no extra unit, a failed attempt still costs its one unit, cache hits and jobs that never reached a model cost none. Per-provider call limits and the time budget are enforced separately and unchanged. The Source Statistics `AI / parsing` row shows `job_cap_units_used`.

## Tests (all mocked)
`tests/test_v221_patch.py` (49). Python total **962 passed**; website **67 passed** (website code unchanged). Not tested against any live service.
