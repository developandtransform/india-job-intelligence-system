"""v2.2.3: complete May-30 guard, accurate diagnostics, alias cannot bypass free-only (all mocked)."""
from __future__ import annotations

from pathlib import Path

import pytest

from config.settings import load_settings
from integrations.ai_free import (CLOUDFLARE_ALIASES, CLOUDFLARE_DEPRECATED, CLOUDFLARE_PAID_ONLY, cloudflare_model_problem, free_eligibility)
from integrations.ai_router import build_providers

ROOT = Path(__file__).resolve().parent.parent
ACC = "a" * 32
NEW = "@cf/google/gemma-4-26b-a4b-it"


def settings(**e):
    return load_settings(environ={"CLOUDFLARE_API_TOKEN": "fake-cf-token-0123", "CLOUDFLARE_ACCOUNT_ID": ACC, **e}, env_path=Path("/nonexistent/.env"))


def elig(m):
    return free_eligibility("cloudflare", {"model": m}, settings())


MAY_30_LLMS = [
    "@hf/meta-llama/meta-llama-3-8b-instruct", "@cf/meta/llama-3-8b-instruct", "@cf/meta/llama-3-8b-instruct-awq", "@cf/meta/llama-3.1-8b-instruct",
    "@cf/meta/llama-3.1-8b-instruct-awq", "@cf/meta/llama-3.1-70b-instruct", "@cf/meta/llama-2-7b-chat-int8", "@cf/meta/llama-2-7b-chat-fp16",
    "@cf/mistral/mistral-7b-instruct-v0.1", "@hf/mistral/mistral-7b-instruct-v0.2", "@hf/google/gemma-7b-it", "@cf/google/gemma-3-12b-it",
    "@hf/nousresearch/hermes-2-pro-mistral-7b", "@cf/moonshotai/kimi-k2.5", "@cf/microsoft/phi-2", "@cf/defog/sqlcoder-7b-2",
]


@pytest.mark.parametrize("m", ["@cf/microsoft/phi-2", "@cf/defog/sqlcoder-7b-2"])
def test_the_two_models_missing_in_v222_are_rejected_with_the_may_30_date(m):
    assert CLOUDFLARE_DEPRECATED[m] == "2026-05-30"
    ok, why = elig(m)
    assert ok is False and "2026-05-30" in why and m in why and NEW in why
    assert build_providers(settings(CLOUDFLARE_MODEL=m.upper()), object()) == []


def test_all_sixteen_may_30_llms_are_guarded_with_that_date():
    for m in MAY_30_LLMS:
        assert CLOUDFLARE_DEPRECATED[m] == "2026-05-30", m


@pytest.mark.parametrize("m", ["@cf/unum/uform-gen2-qwen-500m", "@cf/facebook/bart-large-cnn"])
def test_non_llm_models_from_the_may_notice_stay_outside_the_guard(m):
    assert m not in CLOUDFLARE_DEPRECATED and cloudflare_model_problem(m) is None


@pytest.mark.parametrize("m", MAY_30_LLMS)
def test_may_30_diagnostic_does_not_claim_an_http_410(m):
    if m == "@cf/moonshotai/kimi-k2.5":
        return
    assert "410" not in cloudflare_model_problem(m)


def test_kimi_k25_is_reported_as_aliased_and_is_skipped_for_free_only():
    assert CLOUDFLARE_ALIASES["@cf/moonshotai/kimi-k2.5"] == "@cf/moonshotai/kimi-k2.6"
    ok, why = elig("@cf/moonshotai/kimi-k2.5")
    assert ok is False
    assert "ALIASED" in why and "kimi-k2.6" in why and "2026-05-30" in why and "free-only" in why
    assert "Workers Paid" in why                       # the target is paid-only
    assert not why.startswith("model '@cf/moonshotai/kimi-k2.5' was deprecated by Cloudflare on 2026-05-30 and now returns HTTP 410")
    assert build_providers(settings(CLOUDFLARE_MODEL="@cf/moonshotai/kimi-k2.5"), object()) == []


def test_an_alias_to_a_model_that_is_fine_would_still_be_checked_but_a_paid_target_never_passes(monkeypatch):
    import integrations.ai_free as f
    monkeypatch.setitem(f._ALIAS_LOWER, "@cf/x/old", "@cf/moonshotai/kimi-k2.6")
    assert cloudflare_model_problem("@cf/x/old") is not None


@pytest.mark.parametrize("m", CLOUDFLARE_PAID_ONLY)
def test_paid_only_models_are_labelled_and_skipped(m):
    why = elig(m)[1]
    assert elig(m)[0] is False and "Workers Paid" in why and "403" in why


def test_november_20_checks_still_pass_with_410_wording():
    ok, why = elig("@cf/meta/llama-3.2-3b-instruct")
    assert ok is False and "2026-11-20" in why and "HTTP 410 Gone" in why
    assert sum(1 for v in CLOUDFLARE_DEPRECATED.values() if v == "2026-11-20") == 16


def test_gemma_4_default_unchanged_and_accepted():
    assert load_settings(environ={}, env_path=Path("/nonexistent/.env")).cloudflare_model == NEW
    assert elig(NEW)[0] is True and cloudflare_model_problem(NEW) is None


def test_diagnostic_output_for_kimi_k25_is_printed_without_keys(monkeypatch, capsys):
    import main
    for k, v in {"CLOUDFLARE_API_TOKEN": "fake-cf-token-0123", "CLOUDFLARE_ACCOUNT_ID": ACC, "CLOUDFLARE_MODEL": "@cf/moonshotai/kimi-k2.5"}.items():
        monkeypatch.setenv(k, v)
    main.main(["ai-providers"])
    out = capsys.readouterr().out
    assert "ALIASED" in out and "fake-cf-token" not in out


def test_docs_describe_the_three_cases_and_the_scope():
    d = (ROOT / "docs" / "AI_PROVIDERS.md").read_text(encoding="utf-8")
    assert "text-generation LLMs only" in d and "uform-gen2-qwen-500m" in d and "bart-large-cnn" in d and "Aliased" in d
    assert "NOT been tested through a live account/API call" in d
