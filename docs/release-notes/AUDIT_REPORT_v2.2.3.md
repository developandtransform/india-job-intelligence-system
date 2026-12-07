# Audit report v2.2.3

## Cloudflare notices checked (read in this session from developers.cloudflare.com)
* 2026-05-08 notice: 18 models dated 2026-05-30. 16 are treated as text-generation LLMs and are guarded (the 14 from v2.2.2 plus phi-2 and
  sqlcoder-7b-2). `uform-gen2-qwen-500m` (Image-to-Text) and `bart-large-cnn` (Summarization) are intentionally not guarded.
  The page does not itself classify the models by type (that classification is by model name/function, mine), and it documents no error
  code; only kimi-k2.5 has a stated outcome: automatic alias to kimi-k2.6.
* 2026-07-28 notice: kimi-k2.6, kimi-k2.7-code and glm-5.2 require Workers Paid; Free-plan requests return HTTP 403 (error 5035).
* 2026-11-05 notice: 16 LLMs on 2026-11-20 -> HTTP 410 Gone, error 5028.

## Old-model references
All v2.2.2 audit dispositions stand (see AUDIT_REPORT_v2.2.2.md). In v2.2.3 the only reference changes are the new guard entries and
diagnostics in `integrations/ai_free.py`, docs, `.env.example` and tests; historical release notes are untouched.

## JSON mode
Cloudflare documents it: the Gemma 4 model page lists `response_format` as a supported parameter and a `choices[]` chat-completion response,
and the Workers AI JSON Mode page specifies `json_object`. This is DOCUMENTED, **not tested through a live account/API call** (no live call
was made in any release). On refusal or an invalid reply the router falls back to the next provider.

## Not verified
* Live behaviour of any Cloudflare model (HTTP codes, Gemma 4 availability and JSON mode on your account, plan = Free).
* What Cloudflare actually returns for the 2026-05-30 models today: undocumented, so the program makes no claim.
* Neuron-per-job figures remain estimates.
* Google Sheets, Gmail, Vercel, GitHub Actions: not touched.
