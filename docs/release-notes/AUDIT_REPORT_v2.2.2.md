# Audit report v2.2.2 - old Cloudflare model references

Search: `grep -rIn "llama-3.2-3b\|llama-3.1-8b\|llama-3.2-1b"` over the repo (excluding node_modules/.next).

| File | Reference | Handling |
|---|---|---|
| config/settings.py (2 places) | default `llama-3.2-3b-instruct` | replaced by gemma-4-26b-a4b-it |
| integrations/ai_free.py | 3.1-8b in 2026-05-30 list; old default in message | kept as dated entry; 3.2-3b added to the 2026-11-20 list; message now uses the new default |
| integrations/ai_providers.py | error example | replaced |
| .env.example | old default + comments | replaced, comments rewritten (free-plan wording kept) |
| docs/AI_PROVIDERS.md, docs/AI_PARSING.md | default / retirement text | updated |
| tests/test_ai_router.py, tests/test_v221_patch.py | old default as fixture/assertion | updated to new default; old IDs kept only as "must be rejected" cases |
| tests/test_v222_patch.py | old IDs as rejected cases | intentional |
| docs/release-notes/CHANGELOG-v2.2.1.md, AUDIT_REPORT_v2.2.1.md, AI_UPGRADE_REPORT_v2.2.0.md | historical mentions | left unchanged (historical; superseded by v2.2.2) |

## Not verified
* No live Cloudflare call was made: HTTP 410 behaviour, Gemma 4 availability on your account, and its response to
  `response_format: json_object` are from Cloudflare's documentation only (JSON-mode support is not explicitly documented).
  If it rejects JSON mode the router falls back to the next provider; set CLOUDFLARE_MODEL to another model if needed.
* Neuron-per-job figures are estimates from published per-token rates.
* Whether your Cloudflare account is on the Free plan (the program cannot see it).
* Whether the Gemma model page's pricing implies free-plan eligibility for this model: the pricing page states the 10,000/day allocation generally.
* Real Google Sheets, Gmail, Vercel, GitHub Actions: not touched.
