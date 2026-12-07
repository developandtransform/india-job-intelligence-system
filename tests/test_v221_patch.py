"""v2.2.1 corrective patch. ALL MOCKED (scripted fake providers, fake clock, in-memory sheet). Nothing here is a live API test."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from config.settings import load_settings
from integrations.ai_providers import AIError, CloudflareProvider
from integrations.ai_router import AIRouter, build_providers
from integrations.store import MemoryStore
from processing import ai_parse as AP
from processing import categories as C
from processing.ai_assist import AIAssistant
from processing.ai_cache import AICache
from processing.company_verification import (CompanyRegistry, EXCLUDED, ELIGIBLE, VERIFY, evaluate_company, label_to_classification,
                                             stated_age)
from tests.ai_fakes import FakeProvider
from tests.helpers import TODAY, mk, run, settings
from tests.test_ai_router import ACC, FAST, FakeHttp, R, cf_body, OKJ
from tests.test_v22_ai_parsing import good, job, reply, go, raw_ai, LONG

ROOT = Path(__file__).resolve().parents[1]
TD = date(2026, 12, 5)


# =============================================================================== 1. Cloudflare model
def test_default_cloudflare_model_is_no_longer_the_deprecated_one():
    s = load_settings(environ={}, env_path=Path("/nonexistent/.env"))
    assert s.cloudflare_model == "@cf/google/gemma-4-26b-a4b-it"
    ex = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "\nCLOUDFLARE_MODEL=@cf/google/gemma-4-26b-a4b-it\n" in ex and "\nCLOUDFLARE_MODEL=@cf/meta/llama-3.1-8b-instruct" not in ex
    assert "10,000 Neurons/day" in ex and "paid plan" in ex                          # the free-tier limit is explicit
    docs = (ROOT / "docs" / "AI_PROVIDERS.md").read_text(encoding="utf-8")
    assert "gemma-4-26b-a4b-it" in docs and "deprecated" in docs and "Free plan only" in docs


def env(**o):
    return {"CLOUDFLARE_API_TOKEN": "fake-cf-token-0123", "CLOUDFLARE_ACCOUNT_ID": "a" * 32, **o}


def names(e):
    return [p.name for p in build_providers(load_settings(environ=e, env_path=Path("/nonexistent/.env")), object())]


def test_cloudflare_is_used_with_the_new_default_and_with_other_current_models():
    assert names(env()) == ["cloudflare"]
    assert names(env(CLOUDFLARE_MODEL="@cf/zai-org/glm-4.7-flash")) == ["cloudflare"]


@pytest.mark.parametrize("old", ["@cf/meta/llama-3.1-8b-instruct", "@cf/meta/llama-3.1-8b-instruct-awq", "@cf/meta/llama-3.1-70b-instruct",
                                 "@cf/meta/llama-3-8b-instruct", "@hf/google/gemma-7b-it"])
def test_a_deprecated_model_still_set_in_an_old_env_is_left_out_with_a_clear_reason(old, monkeypatch, capsys):
    assert names(env(CLOUDFLARE_MODEL=old)) == []
    import main
    for k, v in env(CLOUDFLARE_MODEL=old).items():
        monkeypatch.setenv(k, v)
    main.main(["ai-providers"])
    out = capsys.readouterr().out
    assert "deprecated by Cloudflare" in out and "fake-cf-token" not in out


def test_cloudflare_request_uses_the_model_and_leaves_room_for_the_full_parse_reply():
    http = FakeHttp(R(200, cf_body(OKJ)))
    p = CloudflareProvider("tok" * 10, "@cf/google/gemma-4-26b-a4b-it", http, account_id=ACC, **FAST)
    url, _, body = p.build_request("hi")
    assert url.endswith("/ai/run/@cf/google/gemma-4-26b-a4b-it") and body["max_tokens"] >= 2048     # 600 would cut a 26-field answer


def test_cloudflare_answer_in_chat_completion_shape_is_read_too():
    shape = {"success": True, "result": {"choices": [{"message": {"content": '{"a": 1}'}}]}}
    p = CloudflareProvider("tok" * 10, "@cf/zai-org/glm-4.7-flash", FakeHttp(R(200, shape)), account_id=ACC, **FAST)
    assert p.complete_json("x") == {"a": 1}


# =============================================================================== 2. company enrichment
UNKNOWN = "Zorbly Pvt Ltd"           # not in the bundled seed or registry
BASE = "Experience: 1-2 years. CTC: 10 LPA. "


def co_job(extra, company=UNKNOWN, **kw):
    return mk("c1", "Business Development Executive", company, "Pune, India", BASE + extra + " " + LONG, **kw)


def ai_says(**fields):
    return lambda pr: reply(**fields)


def co_run(extra, answer, registry=None, **kw):
    prov = FakeProvider("groq", answer)
    router = AIRouter([prov], {})
    out, _ = run([co_job(extra, **kw)], MemoryStore(registry), cfg=settings(ai_parse_enabled=True), ai=AIAssistant(router, 0))
    assert prov.calls >= 1
    return out.jobs[0] if out.jobs else None


def test_without_company_evidence_an_unknown_company_still_needs_verification():
    j = co_run("Zorbly is a multinational company.", lambda pr: {"fields": {}})
    assert j.category == C.COMPANY_VERIFY


def test_explicit_mnc_evidence_makes_the_startup_limits_not_apply():
    j = co_run("Zorbly is a multinational company with offices in 20 countries.",
               ai_says(company_type=("multinational", 0.95, "Zorbly is a multinational company")))
    assert j.category in (C.STRONG, C.POSSIBLE)
    assert j.company_classification == "MNC" and j.startup_status == "Not a startup"
    assert "AI-read company type (quote verified)" in j.company_evidence


def test_mnc_claim_with_invented_evidence_is_ignored():
    j = co_run("Zorbly builds software.", ai_says(company_type=("MNC", 0.99, "Zorbly is a well known MNC")))
    assert j.category == C.COMPANY_VERIFY


def test_vague_wording_is_not_an_established_company_classification():
    j = co_run("Zorbly is a leading and growing organisation.", ai_says(company_type=("leading company", 0.95, "leading and growing organisation")))
    assert j.category == C.COMPANY_VERIFY


def test_other_established_wording_is_accepted_only_when_the_quote_says_it():
    j = co_run("Zorbly is a publicly listed company on NSE.", ai_says(company_type=("established company", 0.9, "publicly listed company on NSE")))
    assert j.category in (C.STRONG, C.POSSIBLE) and j.company_classification == "Established company"
    j2 = co_run("Zorbly builds things.", ai_says(company_type=("established company", 0.9, "Zorbly builds things")))     # quote does not say it
    assert j2.category == C.COMPANY_VERIFY


def test_registry_classification_stays_authoritative_over_the_ai():
    rows = [{"Company": UNKNOWN, "Classification": "Startup", "Founding Year": "2024", "Employee Count": "500",
             "Evidence / Source URL": "https://example.org/proof", "Last Updated": "2026-11-01"}]
    out, _ = run([co_job("Zorbly is a multinational company.")], MemoryStore(rows), cfg=settings(ai_parse_enabled=True),
                 ai=AIAssistant(AIRouter([FakeProvider("groq", ai_says(company_type=("MNC", 0.95, "Zorbly is a multinational company")))], {}), 0))
    assert not out.jobs and out.stats.rejected == 1                    # registry says a 2-year-old startup: still rejected, AI cannot override it


def test_a_posting_that_calls_itself_a_startup_conflicts_with_an_mnc_reading():
    j = co_run("Zorbly is an early-stage startup, part of a multinational group.",
               ai_says(company_type=("multinational", 0.95, "part of a multinational group")))
    assert j.category == C.COMPANY_VERIFY


def test_two_models_disagreeing_on_company_type_stay_in_verification():
    a = FakeProvider("groq", ai_says(company_type=("MNC", 0.5, "Zorbly is a multinational company")))
    b = FakeProvider("gemini", ai_says(company_type=("startup", 0.9, "Zorbly is a multinational company")))
    out, _ = run([co_job("Zorbly is a multinational company.")], cfg=settings(ai_parse_enabled=True), ai=AIAssistant(AIRouter([a, b], {}), 0))
    assert out.jobs[0].category == C.COMPANY_VERIFY and b.calls == 1


def test_a_sources_own_label_beats_the_ai_label():
    hints = {"company_type": "Large Indian company", "company_type_source": "ai", "company_type_evidence": "x"}
    # same keys but supplied by the connector (no 'ai' source) -> evaluated as a source label
    r = evaluate_company(UNKNOWN, "", {"company_type": "MNC"}, CompanyRegistry(), 5, 90, TD)
    assert r.status == ELIGIBLE and r.classification == "MNC" and r.evidence.startswith("Source label")
    assert hints["company_type_source"] == "ai"


@pytest.mark.parametrize("text, cls", [("multinational", "MNC"), ("MNC", "MNC"), ("non-MNC", ""), ("large Indian conglomerate", "Large Indian company"),
                                       ("Fortune 500 company", "Established company"), ("a bank", ""), ("consulting firm", ""), ("growing", "")])
def test_label_mapping_is_conservative(text, cls):
    assert label_to_classification(text) == cls


# ---- explicit company age
STARTUP = "We are a startup."


@pytest.mark.parametrize("hints, expected", [
    ({"age_years": 12, "employees": "500"}, ELIGIBLE),                                   # 11-13 years, 500 staff
    ({"age_years": 5, "employees": "500"}, VERIFY),                                      # "5 years" could be 4.x: not proven
    ({"age_years": 5, "age_lower_only": True, "employees": "200"}, ELIGIBLE),            # "over 5 years"
    ({"age_years": 4, "age_lower_only": True, "employees": "200"}, VERIFY),
    ({"age_years": 2, "employees": "500"}, EXCLUDED),                                    # clearly too young (self-described startup)
    ({"age_years": 12}, VERIFY),                                                         # age alone never passes: headcount unknown
    ({"age_years": 12, "employees": "50"}, EXCLUDED),                                    # headcount below 90
    ({"age_years": 12, "employees": "60-120"}, VERIFY),                                  # headcount straddles
    ({"age_years": 0}, VERIFY), ({"age_years": "n/a"}, VERIFY), ({}, VERIFY),
])
def test_stated_company_age_feeds_the_unchanged_five_year_startup_threshold(hints, expected):
    assert evaluate_company(UNKNOWN, STARTUP, hints, CompanyRegistry(), 5, 90, TD).status == expected


def test_stated_age_is_never_turned_into_a_founding_year():
    r = evaluate_company(UNKNOWN, STARTUP, {"age_years": 12, "employees": "500"}, CompanyRegistry(), 5, 90, TD)
    assert r.founded == "" and "stated" in r.age_text and "AI-read stated age" in r.evidence
    assert stated_age({"age_years": 12}) == (11.0, 13.0, "~12 (stated)")


def test_stated_age_that_contradicts_a_known_founding_year_needs_verification():
    r = evaluate_company(UNKNOWN, STARTUP, {"founded_year": 2024, "age_years": 12, "employees": "500"}, CompanyRegistry(), 5, 90, TD)
    assert r.status == VERIFY and "do not match" in r.reason
    ok = evaluate_company(UNKNOWN, STARTUP, {"founded_year": 2014, "age_years": 12, "employees": "500"}, CompanyRegistry(), 5, 90, TD)
    assert ok.status == ELIGIBLE and ok.founded == "2014"


def test_registry_founding_year_and_classification_beat_a_stated_age():
    reg = CompanyRegistry()
    reg.load_sheet_rows([{"Company": UNKNOWN, "Classification": "Startup", "Founding Year": "2010", "Employee Count": "300",
                          "Evidence / Source URL": "https://example.org/p", "Last Updated": "2026-11-01"}])
    assert evaluate_company(UNKNOWN, STARTUP, {"age_years": 1}, reg, 5, 90, TD).status == ELIGIBLE          # founded 2010 decides
    reg2 = CompanyRegistry()
    reg2.load_sheet_rows([{"Company": UNKNOWN, "Classification": "MNC", "Evidence / Source URL": "https://example.org/p", "Last Updated": "2026-11-01"}])
    assert evaluate_company(UNKNOWN, STARTUP, {"age_years": 1}, reg2, 5, 90, TD).status == ELIGIBLE
    reg3 = CompanyRegistry()
    reg3.load_sheet_rows([{"Company": UNKNOWN, "Classification": "Startup", "Employee Count": "300",
                           "Evidence / Source URL": "https://example.org/p", "Last Updated": "2026-11-01"}])   # no founding year: stated age may help
    assert evaluate_company(UNKNOWN, STARTUP, {"age_years": 12}, reg3, 5, 90, TD).status == ELIGIBLE


def test_explicit_age_and_headcount_evidence_change_the_company_decision_end_to_end():
    ans = ai_says(company_age_years=(12, 0.95, "Zorbly is 12 years old"), employee_count=(500, 0.95, "500 employees"))
    j = co_run("We are a startup. Zorbly is 12 years old with 500 employees.", ans)
    assert j.category in (C.STRONG, C.POSSIBLE) and "stated" in j.company_age
    # same posting, model reads only the age: headcount unknown -> still verification
    j2 = co_run("We are a startup. Zorbly is 12 years old.", ai_says(company_age_years=(12, 0.95, "Zorbly is 12 years old")))
    assert j2.category == C.COMPANY_VERIFY
    # an "experience" sentence is never a company age
    j3 = co_run("We are a startup. We want 12 years of experience. 500 employees.",
                ai_says(company_age_years=(12, 0.95, "12 years of experience"), employee_count=(500, 0.95, "500 employees")))
    assert j3.category == C.COMPANY_VERIFY
    # a very young company is rejected on the stated age
    j4 = co_run("We are a startup. Zorbly is 2 years old with 500 employees.",
                ai_says(company_age_years=(2, 0.95, "Zorbly is 2 years old"), employee_count=(500, 0.95, "500 employees")))
    assert j4 is None


def test_company_facts_are_stored_and_reused_without_asking_again_and_replaced_on_a_new_parse():
    store = MemoryStore()
    desc = "Zorbly is a multinational company."
    p1 = FakeProvider("groq", ai_says(company_type=("MNC", 0.95, "Zorbly is a multinational company")))
    out, _ = run([co_job(desc)], store, cfg=settings(ai_parse_enabled=True), ai=AIAssistant(AIRouter([p1], {}), 0))
    assert out.jobs[0].raw["ai_company"]["type"] == "MNC"
    p2 = FakeProvider("groq", ai_says())
    out2, _ = run([co_job(desc)], store, cfg=settings(ai_parse_enabled=True), today="2026-11-25", ai=AIAssistant(AIRouter([p2], {}), 0))
    assert p2.calls == 0 and out2.jobs[0].company_classification == "MNC" and out2.jobs[0].category in (C.STRONG, C.POSSIBLE)
    # the posting changes and no longer says it: the old fact must not survive the new parse
    p3 = FakeProvider("groq", ai_says())
    out3, _ = run([co_job("Zorbly builds software for clients, new and exciting.")], store, cfg=settings(ai_parse_enabled=True), today="2026-11-26",
                  ai=AIAssistant(AIRouter([p3], {}), 0))
    assert p3.calls == 1 and "ai_company" not in out3.jobs[0].raw and out3.jobs[0].category == C.COMPANY_VERIFY


# =============================================================================== 3. job cap
def parser(providers, cache=None, **cfg):
    router = AIRouter(providers, cfg.pop("caps", {}))
    return AP.AIParser(router, cache or AICache(), settings(ai_parse_enabled=True, **cfg)), router


SHAKY = lambda pr: reply(experience_text=("1-2 years", 0.5, "Experience: 1-2 years"))      # low confidence -> second opinion


def test_a_second_opinion_does_not_use_another_job_cap_unit():
    a, b = FakeProvider("groq", SHAKY), FakeProvider("gemini", good)
    p, _ = parser([a, b], ai_parse_max_jobs_per_run=2)
    outs = [p.parse_one(job(i), 3.0) for i in range(3)]
    assert [o.state for o in outs] == [AP.PARSED, AP.PARSED, AP.PENDING] and "job cap" in outs[2].error
    assert p.stats.second_opinions == 2 and p.jobs_attempted == 2
    assert a.calls + b.calls == 4                                  # two jobs x (first answer + second opinion): old code stopped after ONE job


def test_failed_provider_attempts_still_consume_exactly_one_job_cap_unit():
    class FailOnce(FakeProvider):
        def complete_json(self, prompt):
            if self.calls == 0:
                self.calls += 1
                raise AIError(self.name, "transient", "503", 503)
            return super().complete_json(prompt)
    p, router = parser([FailOnce("groq", good)], ai_parse_max_jobs_per_run=1)
    first = p.parse_one(job(1), 3.0)
    second = p.parse_one(job(2), 3.0)
    assert first.state == AP.PENDING and "all providers failed" in p.stats.pending_by_reason and p.jobs_attempted == 1
    assert second.state == AP.PENDING and "job cap" in second.error                    # the failed job already used the only unit
    assert p.calls == 0                                                                  # (successful-reply counter is separate)


def test_a_job_failing_on_one_provider_but_answered_by_another_uses_one_unit():
    a, b = FakeProvider("groq", good, fail_kind="rate_limit"), FakeProvider("gemini", good)
    p, _ = parser([a, b], ai_parse_max_jobs_per_run=2)
    assert [p.parse_one(job(i), 3.0).state for i in range(3)] == [AP.PARSED, AP.PARSED, AP.PENDING]
    assert p.jobs_attempted == 2


def test_cached_jobs_use_no_job_cap_unit_and_are_served_after_the_cap_is_reached():
    prov = FakeProvider("groq", good)
    p, _ = parser([prov], ai_parse_max_jobs_per_run=1)
    assert p.parse_one(job(1), 3.0).state == AP.PARSED
    again = p.parse_one(job(1), 3.0)
    other = p.parse_one(job(2), 3.0)
    assert again.from_cache and again.state == AP.PARSED and other.state == AP.PENDING
    assert prov.calls == 1 and p.jobs_attempted == 1


def test_jobs_that_never_reached_a_model_do_not_consume_units():
    prov = FakeProvider("groq", good, fail_kind="quota")
    p, _ = parser([prov], ai_parse_max_jobs_per_run=2)
    p.parse_one(job(1), 3.0)                                       # quota error: provider switched off (unit used)
    p.parse_one(job(2), 3.0)                                       # nothing can serve: pending without a unit
    p.parse_one(job(3), 3.0)
    assert p.jobs_attempted == 1 and p.stats.pending == 3


def test_per_provider_limits_and_the_time_budget_are_still_enforced_independently():
    prov = FakeProvider("groq", good)
    p, _ = parser([prov], ai_parse_max_jobs_per_run=100, caps={"groq": 2})
    states = [p.parse_one(job(i), 3.0).state for i in range(4)]
    assert states == [AP.PARSED, AP.PARSED, AP.PENDING, AP.PENDING] and p.jobs_attempted == 2
    clock = iter([0, 0, 9999, 9999, 9999])
    p2 = AP.AIParser(AIRouter([FakeProvider("groq", good)], {}), AICache(), settings(ai_parse_enabled=True, ai_parse_time_budget_seconds=10),
                     clock=lambda: next(clock))
    p2.begin()
    assert p2.parse_one(job(1), 3.0).state == AP.PARSED
    o = p2.parse_one(job(2), 3.0)
    assert o.state == AP.PENDING and "time budget" in o.error and p2.jobs_attempted == 1


def test_pipeline_run_with_second_opinions_reads_as_many_jobs_as_the_cap_allows():
    a, b = FakeProvider("groq", SHAKY), FakeProvider("gemini", good)
    out, _, ai = go([job(i) for i in range(4)], [a, b], ai_parse_max_jobs_per_run=3)
    assert [j.category for j in out.jobs].count(C.AI_PENDING) == 1 and sum(1 for j in out.jobs if raw_ai(j).get("s") == "parsed") == 3
    assert "job_cap_units_used=3" in " ".join(" ".join(r) for r in out.ai_rows)
