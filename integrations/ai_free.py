"""Free-tier eligibility of each configured AI provider/model (v2.2.0).

The program must never use a paid AI service. It cannot see your billing settings at the vendor, so it works only from
what the CONFIGURATION shows, and it errs on the side of leaving a provider OUT:

* groq, gemini, cloudflare  - (cloudflare: a model Cloudflare has deprecated is left out) each vendor offers a free tier that needs no payment method. They are used, but ONLY if you have
  not switched on billing / a paid plan for that key or account (the program cannot check this; see docs/AI_PARSING.md).
  A Gemini model whose name contains "pro" is left out: those models are not part of the normal free tier.
* openrouter                 - only the free router ``openrouter/free`` or a model whose id ends in ``:free``.
* custom                     - unknown vendor, so free eligibility cannot be established from configuration: left out unless you
  state it yourself with CUSTOM_FREE_CONFIRMED=true.
"""
from __future__ import annotations

from typing import Any


# Cloudflare Workers AI TEXT-GENERATION (LLM) models that are retired, mapped to the date Cloudflare stopped serving them.
# SCOPE: text-generation LLMs only - the models this program could be configured to use for parsing. Cloudflare's notices also retire
# non-LLM models (text-to-speech, image, speech-recognition, vision, embedding); those are deliberately NOT listed because
# CLOUDFLARE_MODEL is never one of them.
# What happens after retirement is documented differently per notice, and the diagnostic only states what Cloudflare documents:
#   * 2026-11-20 notice: the models "stop returning responses" - HTTP 410 Gone, error code 5028.
#   * 2026-05-30 notice: no post-retirement behaviour is documented, except kimi-k2.5, which Cloudflare ALIASES to kimi-k2.6.
# Either way an old CLOUDFLARE_MODEL in your .env is left out with a clear message instead of being used.
# Paid-only (developers.cloudflare.com/changelog/post/2026-07-28-models-require-workers-paid): since 2026-07-28 these answer HTTP 403
# (internal error 5035) on the Workers Free plan. They are also on the 2026-11-20 list.
#   2026-05-30: developers.cloudflare.com/changelog/post/2026-05-08-planned-model-deprecations
#   2026-11-20: developers.cloudflare.com/changelog/post/2026-11-05-planned-model-deprecations (date moved from 2026-11-15)
CLOUDFLARE_DEPRECATED_2026_05_30 = (
    "@cf/meta/llama-3.1-8b-instruct", "@cf/meta/llama-3.1-8b-instruct-awq", "@cf/meta/llama-3.1-70b-instruct",
    "@cf/meta/llama-3-8b-instruct", "@cf/meta/llama-3-8b-instruct-awq", "@hf/meta-llama/meta-llama-3-8b-instruct",
    "@cf/meta/llama-2-7b-chat-int8", "@cf/meta/llama-2-7b-chat-fp16", "@cf/mistral/mistral-7b-instruct-v0.1",
    "@hf/mistral/mistral-7b-instruct-v0.2", "@hf/google/gemma-7b-it", "@cf/google/gemma-3-12b-it",
    "@hf/nousresearch/hermes-2-pro-mistral-7b", "@cf/moonshotai/kimi-k2.5",
    "@cf/microsoft/phi-2", "@cf/defog/sqlcoder-7b-2",                      # added in v2.2.3 (18 models in the May notice, 16 of them LLMs)
)
# In the same 2026-05-08 notice but NOT text-generation LLMs, so deliberately outside this guard (CLOUDFLARE_MODEL is never one of them):
#   @cf/unum/uform-gen2-qwen-500m  (Image-to-Text)      @cf/facebook/bart-large-cnn  (Summarization)
CLOUDFLARE_DEPRECATED_2026_11_20 = (
    "@cf/deepseek-ai/deepseek-r1-distill-qwen-32b", "@cf/nvidia/nemotron-3-120b-a12b",
    "@cf/deepseek-ai/deepseek-v4-pro-0813", "@cf/deepseek-ai/deepseek-v4-flash-0731", "@cf/qwen/qwq-32b",
    "@cf/qwen/qwen3-30b-a3b-fp8", "@cf/moonshotai/kimi-k2.6", "@cf/moonshotai/kimi-k2.7-code",
    "@cf/zai-org/glm-5.2", "@cf/zai-org/glm-5.3-flash", "@cf/meta-llama/llama-2-7b-chat-hf-lora",
    "@cf/google/gemma-2b-it-lora", "@cf/google/gemma-7b-it-lora", "@cf/meta/llama-3.1-8b-instruct-fp8",
    "@cf/meta/llama-3.2-1b-instruct", "@cf/meta/llama-3.2-3b-instruct",
)
CLOUDFLARE_DEPRECATED: dict[str, str] = {
    **{m: "2026-05-30" for m in CLOUDFLARE_DEPRECATED_2026_05_30},
    **{m: "2026-11-20" for m in CLOUDFLARE_DEPRECATED_2026_11_20},
}
CLOUDFLARE_DEFAULT_MODEL = "@cf/google/gemma-4-26b-a4b-it"
# Cloudflare redirects the key to the value. The alias is followed ONLY to apply the free-only checks to the TARGET: an aliased model
# can never be used just because its own name is not on a list.
CLOUDFLARE_ALIASES: dict[str, str] = {"@cf/moonshotai/kimi-k2.5": "@cf/moonshotai/kimi-k2.6"}
CLOUDFLARE_PAID_ONLY = ("@cf/moonshotai/kimi-k2.6", "@cf/moonshotai/kimi-k2.7-code", "@cf/zai-org/glm-5.2")
_DEPRECATED_LOWER = {k.lower(): v for k, v in CLOUDFLARE_DEPRECATED.items()}
_PAID_LOWER = {m.lower() for m in CLOUDFLARE_PAID_ONLY}
_ALIAS_LOWER = {k.lower(): v for k, v in CLOUDFLARE_ALIASES.items()}


def cloudflare_model_problem(model: str, _depth: int = 0) -> str | None:
    """Why this CLOUDFLARE_MODEL must not be used, or None. Three distinct situations, never conflated:
    (1) retired and answering HTTP 410 (2026-11-20 notice); (2) retired/aliased/unavailable with no documented 410;
    (3) skipped to keep the program free-only (Workers Paid-only target). Aliases are resolved first."""
    m = (model or "").strip()
    low = m.lower()
    fix = f"set CLOUDFLARE_MODEL to a current free-plan model (default: {CLOUDFLARE_DEFAULT_MODEL})"
    target = _ALIAS_LOWER.get(low)
    if target and _depth < 3:
        why = cloudflare_model_problem(target, _depth + 1)
        when = _DEPRECATED_LOWER.get(low, "2026-05-30")
        tail = f" and that target is not usable here ({why.split(' - ')[0]})" if why else ""
        return (f"model '{m}' was deprecated by Cloudflare on {when} and is now ALIASED by Cloudflare to '{target}'"
                f"{tail}. Skipped so the free-only requirement cannot be bypassed through an alias - {fix}")
    when = _DEPRECATED_LOWER.get(low)
    paid = low in _PAID_LOWER
    if when == "2026-11-20":
        extra = "; it also requires the Workers Paid plan (HTTP 403, error 5035 on Workers Free)" if paid else ""
        return f"model '{m}' was deprecated by Cloudflare on {when} and now returns HTTP 410 Gone (error 5028){extra} - {fix}"
    if when:
        return (f"model '{m}' was deprecated by Cloudflare on {when} (Cloudflare documents no post-retirement behaviour for it, "
                f"so it is treated as unavailable and skipped) - {fix}")
    if paid:
        return f"model '{m}' requires the Workers Paid plan (HTTP 403, error 5035 on Workers Free) - skipped to keep the program free-only - {fix}"
    return None


def free_eligibility(name: str, cfg: dict[str, Any], settings: Any) -> tuple[bool, str]:
    model = str(cfg.get("model") or "").strip()
    if name == "openrouter":
        if model == "openrouter/free" or model.endswith(":free"):
            return True, "free router / ':free' model"
        return False, f"model '{model}' is not a free model (use openrouter/free or an id ending in ':free')"
    if name == "gemini":
        if "pro" in model.lower().replace("-preview", ""):
            return False, f"model '{model}' looks like a 'pro' model, which is not part of the free tier"
        return True, "Gemini API free tier (only while billing is NOT enabled on the key's project)"
    if name == "groq":
        return True, "Groq free plan (only while no paid/Developer plan is enabled on the account)"
    if name == "cloudflare":
        bad = cloudflare_model_problem(model)
        if bad:
            return False, bad
        return True, "Workers AI free daily allocation (only on the Workers Free plan)"
    if name == "custom":
        if getattr(settings, "custom_free_confirmed", False):
            return True, "you confirmed it is free (CUSTOM_FREE_CONFIRMED=true)"
        return False, "free eligibility of a custom service cannot be established; set CUSTOM_FREE_CONFIRMED=true only if you know it is free"
    return False, "unknown provider"
