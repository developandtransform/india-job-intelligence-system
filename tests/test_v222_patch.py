"""v2.2.2: Cloudflare default model + the 2026-11-20 deprecation guard (all mocked; no network)."""
from __future__ import annotations

from pathlib import Path

import pytest

from config.settings import load_settings
from integrations.ai_free import (CLOUDFLARE_DEFAULT_MODEL, CLOUDFLARE_DEPRECATED, free_eligibility)
from integrations.ai_providers import CloudflareProvider
from integrations.ai_router import build_providers
from tests.ai_fakes import FakeHttp, R

ROOT = Path(__file__).resolve().parent.parent
ACC = "a" * 32
NEW = "@cf/google/gemma-4-26b-a4b-it"

DEPRECATED_2026_11_20 = [
    "@cf/deepseek-ai/deepseek-r1-distill-qwen-32b", "@cf/nvidia/nemotron-3-120b-a12b", "@cf/deepseek-ai/deepseek-v4-pro-0813",
    "@cf/deepseek-ai/deepseek-v4-flash-0731", "@cf/qwen/qwq-32b", "@cf/qwen/qwen3-30b-a3b-fp8", "@cf/moonshotai/kimi-k2.6",
    "@cf/moonshotai/kimi-k2.7-code", "@cf/zai-org/glm-5.2", "@cf/zai-org/glm-5.3-flash", "@cf/meta-llama/llama-2-7b-chat-hf-lora",
    "@cf/google/gemma-2b-it-lora", "@cf/google/gemma-7b-it-lora", "@cf/meta/llama-3.1-8b-instruct-fp8",
    "@cf/meta/llama-3.2-1b-instruct", "@cf/meta/llama-3.2-3b-instruct",
]
ACTIVE = [NEW, "@cf/qwen/qwen3.8-27b", "@cf/deepseek-ai/deepseek-v4.1-flash-1017", "@cf/zai-org/glm-5.3", "@cf/zai-org/glm-4.7-flash"]
NON_LLM_OUT_OF_SCOPE = ["@cf/myshell-ai/melotts", "@cf/openai/whisper-tiny-en", "@cf/llava-hf/llava-1.5-7b-hf", "@cf/google/embeddinggemma-300m"]


def settings(**e):
    return load_settings(environ={"CLOUDFLARE_API_TOKEN": "fake-cf-token-0123", "CLOUDFLARE_ACCOUNT_ID": ACC, **e},
                         env_path=Path("/nonexistent/.env"))


def elig(model):
    return free_eligibility("cloudflare", {"model": model}, settings())


def test_default_is_gemma_4_everywhere_it_is_defined():
    assert load_settings(environ={}, env_path=Path("/nonexistent/.env")).cloudflare_model == NEW == CLOUDFLARE_DEFAULT_MODEL
    assert "\nCLOUDFLARE_MODEL=" + NEW + "\n" in (ROOT / ".env.example").read_text(encoding="utf-8")
    assert elig(NEW)[0] is True


def test_the_default_is_not_on_any_deprecation_list():
    assert NEW.lower() not in {k.lower() for k in CLOUDFLARE_DEPRECATED}


def test_all_sixteen_models_listed_for_2026_11_20_are_in_the_guard_with_that_date():
    assert len(set(DEPRECATED_2026_11_20)) == 16
    for m in DEPRECATED_2026_11_20:
        assert CLOUDFLARE_DEPRECATED[m] == "2026-11-20", m


@pytest.mark.parametrize("model", DEPRECATED_2026_11_20)
def test_each_retired_model_is_rejected_with_a_clear_reason(model):
    ok, why = elig(model)
    assert ok is False
    assert model in why and "2026-11-20" in why and "HTTP 410" in why and NEW in why


@pytest.mark.parametrize("model", DEPRECATED_2026_11_20)
def test_rejection_is_case_and_whitespace_insensitive(model):
    assert elig("  " + model.upper() + " ")[0] is False


@pytest.mark.parametrize("model", ACTIVE)
def test_current_models_are_not_rejected(model):
    assert elig(model)[0] is True


@pytest.mark.parametrize("model", NON_LLM_OUT_OF_SCOPE)
def test_guard_scope_is_text_generation_only(model):
    assert model not in CLOUDFLARE_DEPRECATED


def test_earlier_2026_05_30_entries_are_kept_with_their_own_date():
    ok, why = elig("@cf/meta/llama-3.1-8b-instruct")
    assert ok is False and "2026-05-30" in why


def test_empty_model_falls_back_to_default_and_garbage_model_is_a_config_error():
    assert settings(CLOUDFLARE_MODEL="").cloudflare_model == NEW
    from integrations.ai_providers import AIError
    p = CloudflareProvider("tok" * 10, "bad model!", FakeHttp(), account_id=ACC)
    with pytest.raises(AIError) as e:
        p.build_request("x")
    assert NEW in str(e.value)


def test_environment_override_still_wins_over_the_default():
    assert settings(CLOUDFLARE_MODEL="@cf/qwen/qwen3.8-27b").cloudflare_model == "@cf/qwen/qwen3.8-27b"
    names = [p.name for p in build_providers(settings(CLOUDFLARE_MODEL="@cf/qwen/qwen3.8-27b"), object())]
    assert names == ["cloudflare"]


@pytest.mark.parametrize("model", DEPRECATED_2026_11_20)
def test_provider_is_not_built_for_a_retired_model(model):
    assert [p.name for p in build_providers(settings(CLOUDFLARE_MODEL=model), object())] == []


def test_ai_providers_diagnostic_explains_a_retired_model_and_hides_keys(monkeypatch, capsys):
    import main
    for k, v in {"CLOUDFLARE_API_TOKEN": "fake-cf-token-0123", "CLOUDFLARE_ACCOUNT_ID": ACC,
                 "CLOUDFLARE_MODEL": "@cf/meta/llama-3.2-3b-instruct"}.items():
        monkeypatch.setenv(k, v)
    main.main(["ai-providers"])
    out = capsys.readouterr().out
    assert "deprecated by Cloudflare on 2026-11-20" in out and "fake-cf-token" not in out


def test_request_still_uses_the_model_url_and_the_2048_token_cap_and_reads_choices_shape():
    shape = {"success": True, "result": {"choices": [{"message": {"content": '{"a": 1}'}}]}}
    p = CloudflareProvider("tok" * 10, NEW, FakeHttp(R(200, shape)), account_id=ACC)
    url, _, body = p.build_request("hi")
    assert url.endswith("/ai/run/" + NEW) and body["max_tokens"] == 2048
    assert p.complete_json("x") == {"a": 1}


def test_scheduled_production_gate_in_the_workflow_is_unchanged():
    wf = (ROOT / ".github" / "workflows" / "daily_jobs.yml").read_text(encoding="utf-8")
    assert "ENABLE_SCHEDULED_PRODUCTION: ${{ vars.ENABLE_SCHEDULED_PRODUCTION }}" in wf
    assert '[ "$ENABLE_SCHEDULED_PRODUCTION" = "true" ]' in wf and 'cron: "30 3 * * *"' in wf
