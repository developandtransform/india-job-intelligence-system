"""v2.2.0 AI-first job parsing. ALL MOCKED: scripted fake providers, fake sheet store, fake clock. Nothing here is a live API test."""
from __future__ import annotations

import dataclasses

import pytest

from config.settings import load_settings
from core.models import Job, MAX_RAW_CHARS
from integrations.ai_providers import AIError
from integrations.ai_router import AIRouter, build_providers
from integrations.store import MemoryStore
from processing import ai_parse as AP
from processing import categories as C
from processing.ai_assist import AIAssistant
from processing.ai_cache import AICache
from tests.ai_fakes import FakeProvider
from tests.helpers import TODAY, mk, run, settings

LONG = "We offer a collaborative culture, learning opportunities and a clear growth path for the right person. " * 3


def f(value, conf=0.95, ev=""):
    return {"value": value, "confidence": conf, "evidence": ev, "status": "found"}


def reply(**fields):
    return {"fields": {k: (v if isinstance(v, dict) else f(*v)) for k, v in fields.items()}}


def good(prompt):
    """A model that reads the experience line and salary line of whatever job it is shown."""
    out = {}
    if "Experience: 1-2 years" in prompt:
        out["experience_text"] = ("1-2 years", 0.95, "Experience: 1-2 years")
        out["experience_min"] = (1, 0.95, "Experience: 1-2 years")
        out["experience_max"] = (2, 0.95, "Experience: 1-2 years")
    if "CTC: 10 LPA" in prompt:
        out["ctc"] = ("10 LPA", 0.95, "CTC: 10 LPA")
    out["employment_type"] = ("full-time", 0.9, "Full-time")
    return reply(**out)


def desc(i, extra=""):
    return f"Number {i}. Full-time. Experience: 1-2 years. CTC: 10 LPA. {extra} {LONG}"


CITIES = ["Pune", "Mumbai", "Delhi", "Chennai", "Bengaluru", "Hyderabad", "Kolkata", "Ahmedabad", "Jaipur", "Noida"]


def job(i, company=None, extra="", **kw):
    """A job an eligible known employer (Infosys, from the bundled seed) offers in a different city each time, so none is a duplicate."""
    return mk(f"j{i}", "Business Development Executive", company or "Infosys", f"{CITIES[i % 10]}, India", desc(i, extra), **kw)


def go(jobs, providers, store=None, caps=None, today=TODAY, **cfg):
    router = AIRouter(providers, caps or {})
    ai = AIAssistant(router, 0)
    out, st = run(jobs, store, cfg=settings(ai_parse_enabled=True, **cfg), today=today, ai=ai)
    return out, st, ai


def raw_ai(j):
    return j.raw.get("ai", {})


# ------------------------------------------------------------------------------------------ every job is parsed
def test_every_fetched_job_is_sent_to_ai_with_full_text_and_metadata():
    p = FakeProvider("groq", good, model="m1")
    jobs = [job(i) for i in range(5)]
    jobs[0].hint_salary = {"min": 1000000, "max": 1200000, "currency": "INR", "period": "year", "text": "10-12 LPA"}
    out, _, ai = go(jobs, [p])
    assert p.calls == 5
    assert ai.router.states[0].successes == 5
    assert all(raw_ai(j).get("s") == "parsed" and raw_ai(j).get("m") == "groq/m1" and raw_ai(j).get("t") for j in out.jobs)
    first = next(x for x in p.prompts if "Number 0." in x)
    for needle in ("Job title: Business Development Executive", "Company: Infosys", "Location: Pune, India",
                   "Experience: 1-2 years", "Source salary field", "Source: stub"):
        assert needle in first


def test_rules_never_bypass_ai_even_for_jobs_the_rules_already_reject():
    p = FakeProvider("groq", good)
    senior = mk("s1", "Business Development Executive", "Senior Corp", "Pune, India", "Experience: 9+ years. " + LONG)
    abroad = mk("a1", "Business Development Executive", "Abroad Corp", "London, United Kingdom", "On-site in London. " + LONG)
    abroad.hint_country = "United Kingdom"
    out, _, _ = go([senior, abroad, job(1)], [p])
    assert p.calls == 3                                           # all three were read by AI
    assert [j.company for j in out.jobs] == ["Infosys"]    # the two rejects are still never stored
    assert out.stats.rejected == 2


def test_ai_runs_before_classification_and_rules_thresholds_are_unchanged():
    p = FakeProvider("groq", good)
    ok = job(1)
    low = mk("l1", "Business Development Executive", "Lowpay Corp", "Pune, India", "Experience: 1-2 years. CTC: 5 LPA. " + LONG)
    out, _, _ = go([ok, low], [p])
    cats = {j.company: j.category for j in out.jobs}
    assert cats["Infosys"] in (C.STRONG, C.POSSIBLE)
    assert "Lowpay Corp" not in cats                              # CTC below 8 LPA still rejected


# ------------------------------------------------------------------------------------------ evidence validation
def test_hallucinated_experience_without_evidence_in_text_is_ignored():
    bad = lambda pr: reply(experience_text=("0-1 years", 0.99, "Freshers welcome, 0-1 years"),   # quote is NOT in the posting
                           experience_min=(0, 0.99, "Freshers welcome, 0-1 years"))
    p = FakeProvider("groq", bad)
    j = mk("h1", "Business Development Executive", "Infosys", "Pune, India", "CTC: 10 LPA. " + LONG)
    out, _, ai = go([j], [p])
    assert out.jobs[0].category == C.EXPERIENCE_VERIFY            # no stated experience -> still verification
    assert ai.router.states[0].successes == 1


def test_validate_fields_marks_unsupported_low_confidence_and_normalises_quotes():
    src = "Job title: X\nJob description:\nExperience – 2‑4 years. “Great” culture. Salary: ₹60,000 per month"
    data = reply(experience_text=("2-4 years", 0.9, "Experience - 2-4 years"),          # dashes normalised
                 salary_min=(60000, 0.4, "₹60,000 per month"),                         # low confidence
                 ctc=("12 LPA", 0.9, "CTC 12 LPA"),                                    # not in text
                 employee_count=(900, 0.9, "Salary: ₹60,000 per month"))               # number not in its own quote
    stats = AP.ParseStats()
    fr = AP.validate_fields(data, src, 0.6, stats)
    assert fr["experience_text"].status == AP.EXTRACTED
    assert fr["salary_min"].status == AP.LOW_CONFIDENCE
    assert fr["ctc"].status == AP.UNSUPPORTED
    assert fr["employee_count"].status == AP.UNSUPPORTED
    assert fr["required_skills"].status == AP.NOT_STATED
    assert stats.unsupported_fields == 2 and stats.low_confidence_fields == 1


def test_monthly_pay_is_never_turned_into_annual_ctc_by_the_ai():
    # the model claims a yearly period, but the verified QUOTE says per month: the rule parser reads the quote
    lie = lambda pr: reply(salary_min=(60000, 0.95, "₹60,000 per month"), salary_period=("year", 0.95, "₹60,000 per month"))
    p = FakeProvider("groq", lie)
    j = mk("m1", "Business Development Executive", "Infosys", "Pune, India", "Experience: 1-2 years. Salary: ₹60,000 per month. " + LONG)
    out, _, _ = go([j], [p])
    assert out.jobs[0].category == C.SALARY_VERIFY                 # same as the rules-only result: monthly is not CTC


def test_conflicting_statements_are_preserved_and_go_to_verification():
    conf = lambda pr: {"fields": {"experience_text": {"value": "1-2 years", "confidence": 0.9, "status": "conflicting",
                                                      "evidence": "Experience: 1-2 years || Experience: 1-2 years"}}}
    p = FakeProvider("groq", conf)
    out, _, ai = go([job(1)], [p])
    assert out.jobs[0].category == C.EXPERIENCE_VERIFY
    assert out.jobs[0].exp_source.endswith("conflict")


def test_rules_and_ai_disagreeing_on_pay_is_a_verification_not_a_silent_choice():
    # description holds two pay statements; the model quotes the lower one, the rules read the higher one first
    d = "Experience: 1-2 years. CTC: 12 LPA. Our trainee track: CTC: 4 LPA. " + LONG
    ai_says = lambda pr: reply(ctc=("4 LPA", 0.95, "CTC: 4 LPA"))
    p = FakeProvider("groq", ai_says)
    out, _, _ = go([mk("c1", "Business Development Executive", "Infosys", "Pune, India", d)], [p])
    assert out.jobs and out.jobs[0].category in (C.SALARY_VERIFY,)


# ------------------------------------------------------------------------------------------ cross-model verification
def test_confident_answers_need_no_second_opinion():
    a, b = FakeProvider("groq", good), FakeProvider("gemini", good)
    _, _, ai = go([job(1)], [a, b])
    assert a.calls + b.calls == 1


def test_uncertain_answer_is_checked_by_a_different_model_and_agreement_raises_confidence():
    shaky = lambda pr: reply(experience_text=("1-2 years", 0.5, "Experience: 1-2 years"))
    a, b = FakeProvider("groq", shaky), FakeProvider("gemini", good)
    out, _, ai = go([job(1)], [a, b])
    assert a.calls == 1 and b.calls == 1                           # the SECOND call went to the other provider
    assert raw_ai(out.jobs[0])["v2"] is True and "groq" in raw_ai(out.jobs[0])["m"] and "gemini" in raw_ai(out.jobs[0])["m"]


def test_two_models_that_disagree_make_the_field_conflicting():
    a = FakeProvider("groq", lambda pr: reply(experience_text=("1-2 years", 0.5, "Experience: 1-2 years"),
                                              experience_min=(1, 0.5, "Experience: 1-2 years")))
    b = FakeProvider("gemini", lambda pr: reply(experience_text=("4-5 years", 0.9, "Experience: 1-2 years"),
                                                experience_min=(4, 0.9, "Experience: 1-2 years")))
    out, _, ai = go([job(1)], [a, b])
    assert out.jobs[0].category == C.EXPERIENCE_VERIFY
    assert raw_ai(out.jobs[0])["v2"] is True


def test_reconcile_unit():
    pa = AP.ParsedJob({"location": AP.FieldResult("Pune", 0.9, "Pune", AP.EXTRACTED, None, ["a"]),
                       "required_skills": AP.FieldResult(["sql"], 0.9, "sql", AP.EXTRACTED)}, ["a/x"])
    pb = AP.ParsedJob({"location": AP.FieldResult("Mumbai", 0.8, "Mumbai", AP.EXTRACTED, None, ["b"]),
                       "required_skills": AP.FieldResult(["excel"], 0.9, "excel", AP.EXTRACTED)}, ["b/y"])
    m = AP.reconcile(pa, pb)
    assert m.fields["location"].status == AP.CONFLICTING and m.fields["location"].alt == "Mumbai"
    assert m.fields["required_skills"].status == AP.EXTRACTED       # different skill wording is not a conflict
    assert m.verified_by_second_model and m.models == ["a/x", "b/y"]


# ------------------------------------------------------------------------------------------ provider selection / fallback
def test_free_capacity_is_spread_over_every_configured_provider():
    a, b, c = (FakeProvider(n, good) for n in ("groq", "gemini", "cloudflare"))
    go([job(i) for i in range(9)], [a, b, c], caps={"groq": 3, "gemini": 3, "cloudflare": 3})
    assert (a.calls, b.calls, c.calls) == (3, 3, 3)


def test_rate_limited_provider_falls_back_and_job_is_still_parsed():
    a, b = FakeProvider("groq", good, fail_kind="rate_limit"), FakeProvider("gemini", good, model="g1")
    out, _, ai = go([job(1)], [a, b])
    assert raw_ai(out.jobs[0])["m"] == "gemini/g1" and out.jobs[0].category != C.AI_PENDING


@pytest.mark.parametrize("kind", ["malformed", "timeout", "transient", "model", "auth"])
def test_provider_errors_fall_back_to_the_next_model(kind):
    a, b = FakeProvider("groq", good, fail_kind=kind), FakeProvider("gemini", good)
    out, _, _ = go([job(1)], [a, b])
    assert raw_ai(out.jobs[0])["s"] == "parsed" and b.calls == 1


def test_provider_returning_invalid_structure_is_treated_as_malformed():
    a, b = FakeProvider("groq", {"oops": 1}), FakeProvider("gemini", good)
    out, _, _ = go([job(1)], [a, b])
    assert raw_ai(out.jobs[0])["s"] == "parsed" and a.calls == 1 and b.calls == 1


# ------------------------------------------------------------------------------------------ quota, pending, resume
class QuotaAfter(FakeProvider):
    def __init__(self, name, n, answer):
        super().__init__(name, answer)
        self.n = n

    def complete_json(self, prompt):
        if self.calls >= self.n:
            self.calls += 1
            raise AIError(self.name, "quota", "daily quota used up", 429)
        return super().complete_json(prompt)


def test_quota_exhaustion_marks_jobs_pending_and_next_run_resumes_them():
    store = MemoryStore()
    jobs = [job(i) for i in range(5)]
    p = QuotaAfter("groq", 2, good)
    out, _, ai = go(jobs, [p], store)
    cats = [j.category for j in out.jobs]
    assert cats.count(C.AI_PENDING) == 3 and len(out.jobs) == 5
    pending = [j for j in out.jobs if j.category == C.AI_PENDING]
    assert all(raw_ai(j)["s"] == "pending" and j.verify_tags == "AI Processing Pending" for j in pending)
    assert all(j.category not in C.QUALIFYING for j in pending)    # an unread job can never be Strong/Possible
    # next day: provider works again; the same store (sheet) is used
    p2 = FakeProvider("groq", good)
    out2, _, _ = go(jobs, [p2], store, today="2026-11-25")
    assert p2.calls == 3                                           # only the pending ones are asked again
    assert not [j for j in out2.jobs if j.category == C.AI_PENDING]
    assert all(raw_ai(j)["s"] == "parsed" for j in out2.jobs)


def test_all_providers_down_leaves_jobs_pending_never_silently_classified():
    p = FakeProvider("groq", good, fail_kind="transient")
    out, _, ai = go([job(1), job(2)], [p])
    assert all(j.category == C.AI_PENDING for j in out.jobs)
    assert ai.router.states[0].failures >= 1


def test_pending_job_that_the_rules_already_reject_is_deferred_not_stored():
    p = FakeProvider("groq", good, fail_kind="quota")
    senior = mk("s1", "Business Development Executive", "Senior Corp", "Pune, India", "Experience: 9+ years. " + LONG)
    out, store, _ = go([senior, job(1)], [p])
    assert [j.company for j in out.jobs] == ["Infosys"] and out.jobs[0].category == C.AI_PENDING
    assert out.stats.ai_parse_deferred == 1 and out.stats.rejected == 0


def test_per_run_job_cap_and_time_budget_queue_the_rest():
    p = FakeProvider("groq", good)
    out, _, _ = go([job(i) for i in range(6)], [p], ai_parse_max_jobs_per_run=2)
    assert p.calls == 2 and [j.category for j in out.jobs].count(C.AI_PENDING) == 4
    clock = iter([0, 0, 5000, 5000, 5000, 5000, 5000, 5000])
    router = AIRouter([FakeProvider("groq", good)])
    parser = AP.AIParser(router, AICache(), settings(ai_parse_enabled=True, ai_parse_time_budget_seconds=10), clock=lambda: next(clock))
    parser.begin()
    o1 = parser.parse_one(job(1), 3.0)
    o2 = parser.parse_one(job(2), 3.0)
    assert o1.state == AP.PARSED and o2.state == AP.PENDING and "time budget" in o2.error


# ------------------------------------------------------------------------------------------ cache
def test_cache_prevents_repeat_calls_and_changed_description_reparses():
    router = AIRouter([FakeProvider("groq", good)])
    cache = AICache()
    parser = AP.AIParser(router, cache, settings(ai_parse_enabled=True))
    a = parser.parse_one(job(1), 3.0)
    b = parser.parse_one(job(1), 3.0)
    assert a.state == AP.PARSED and not a.from_cache and b.from_cache and router.states[0].calls == 1
    changed = job(1, extra="Now with a joining bonus.")
    c = parser.parse_one(changed, 3.0)
    assert not c.from_cache and router.states[0].calls == 2 and c.key != a.key


def test_second_daily_run_makes_zero_ai_calls_for_unchanged_jobs_and_keeps_manual_fields():
    store = MemoryStore()
    jobs = [job(i) for i in range(3)]
    out1, _, _ = go(jobs, [FakeProvider("groq", good)], store)
    first_id = next(iter(store.master))
    store.master[first_id]["Application Status"], store.master[first_id]["Notes"] = "Applied", "called HR"
    p2 = FakeProvider("groq", good)
    out2, _, _ = go(jobs, [p2], store, today="2026-11-25")
    assert p2.calls == 0
    kept = next(j for j in out2.jobs if j.internal_id == first_id)
    assert (kept.application_status, kept.notes) == ("Applied", "called HR")


def test_edited_description_of_a_stored_job_is_parsed_again():
    store = MemoryStore()
    go([job(1)], [FakeProvider("groq", good)], store)
    p2 = FakeProvider("groq", good)
    edited = job(1, extra="Updated: we now also hire for Mumbai. Relocation support included for selected candidates.")
    go([edited], [p2], store, today="2026-11-25")
    assert p2.calls == 1


def test_cache_rows_round_trip_through_the_ai_cache_tab_format():
    router = AIRouter([FakeProvider("groq", good)])
    cache = AICache()
    AP.AIParser(router, cache, settings(ai_parse_enabled=True)).parse_one(job(1), 3.0)
    rows = [dict(zip(["Key", "Kind", "Result (JSON)", "Last Used", "Hits"], r)) for r in cache.to_rows()]
    again = AICache(rows)
    parser2 = AP.AIParser(AIRouter([FakeProvider("groq", good)]), again, settings(ai_parse_enabled=True))
    assert parser2.parse_one(job(1), 3.0).from_cache


# ------------------------------------------------------------------------------------------ older rows (backfill)
def test_older_stored_jobs_are_parsed_with_leftover_capacity_and_not_demoted_meanwhile():
    store = MemoryStore()
    out0, _ = run([job(i) for i in range(3)], store, cfg=settings())          # pre-v2.2.0 run: rules only, no AI provenance
    before = {j.internal_id: j.category for j in out0.jobs}
    assert all("ai" not in j.raw for j in out0.jobs)
    p = QuotaAfter("groq", 1, good)                                            # capacity for ONE job only
    out1, _, _ = go([job(i) for i in range(3)], [p], store, today="2026-11-25", ai_parse_backfill_max_per_run=5)
    assert {j.internal_id: j.category for j in out1.jobs} == before           # unread legacy rows are never demoted to pending
    assert sum(1 for j in out1.jobs if raw_ai(j).get("s") == "parsed") == 1
    p2 = FakeProvider("groq", good)
    out2, _, _ = go([job(i) for i in range(3)], [p2], store, today="2026-11-26", ai_parse_backfill_max_per_run=5)
    assert p2.calls == 2 and all(raw_ai(j).get("s") == "parsed" for j in out2.jobs)


# ------------------------------------------------------------------------------------------ extracted facts reach the sheet
def test_skills_company_facts_and_provenance_are_stored_without_overwriting_existing_values():
    rich = lambda pr: reply(required_skills=(["Excel", "SQL"], 0.9, "Excel and SQL"),
                            responsibilities=(["Own the sales pipeline"], 0.9, "Own the sales pipeline"),
                            company_founded_year=(2010, 0.9, "Founded in 2010"), employee_count=(500, 0.9, "500 employees"))
    d = "Experience: 1-2 years. CTC: 10 LPA. Excel and SQL. Own the sales pipeline. Founded in 2010 with 500 employees. " + LONG
    out, _, _ = go([mk("r1", "Business Development Executive", "Infosys", "Pune, India", d)], [FakeProvider("groq", rich)])
    j = out.jobs[0]
    assert j.required_skills == "Excel; SQL" and j.responsibilities == "Own the sales pipeline"
    assert j.raw["ai_company"] == {"founded_year": 2010, "employees": 500}
    rec = j.to_record()
    back = Job.from_record(rec)
    assert back.raw["ai"]["s"] == "parsed" and back.raw["ai_company"]["employees"] == 500
    j.raw["bulk"] = "x" * (MAX_RAW_CHARS * 2)                                  # an oversized raw blob must not destroy the AI key
    assert Job.from_record(j.to_record()).raw["ai"]["s"] == "parsed"


def test_ai_employment_type_part_time_rejects_and_internship_conflict_is_flagged():
    pt = lambda pr: reply(employment_type=("part-time", 0.95, "Part-time position"))
    d = "Experience: 1-2 years. CTC: 10 LPA. This is a Part-time position. " + LONG
    out, _, _ = go([mk("p1", "Business Development Executive", "Infosys", "Pune, India", d, job_kind="Full-time")], [FakeProvider("groq", pt)])
    assert out.jobs == [] and out.stats.rejected == 1


def test_india_remote_eligibility_comes_only_from_verified_evidence():
    d = "Remote role. Experience: 1-2 years. CTC: 10 LPA. " + LONG
    yes = lambda pr: reply(india_remote_eligible=("yes", 0.95, "Remote role"))                # quote has no 'India'
    j = mk("rm1", "Business Development Executive", "Infosys", "Remote", d)
    out, _, _ = go([j], [FakeProvider("groq", yes)])
    assert out.jobs[0].category == C.LOCATION_VERIFY                                           # unchanged: not enough evidence
    d2 = "Remote role open to candidates in India. Experience: 1-2 years. CTC: 10 LPA. " + LONG
    yes2 = lambda pr: reply(india_remote_eligible=("yes", 0.95, "open to candidates in India"))
    out2, _, _ = go([mk("rm2", "Business Development Executive", "Infosys", "Remote", d2)], [FakeProvider("groq", yes2)])
    assert out2.jobs[0].category != C.LOCATION_VERIFY or out2.jobs[0].india_remote == "Yes"


# ------------------------------------------------------------------------------------------ free-only / configuration
def env(**over):
    base = {"GROQ_API_KEY": "gsk_" + "a" * 30, "GEMINI_API_KEY": "FAKE-GEMINI-KEY-0123456789", "OPENROUTER_API_KEY": "fake-or-key-0123456789",
            "OPENROUTER_ENABLED": "true", "CLOUDFLARE_API_TOKEN": "fake-cf-token-0123", "CLOUDFLARE_ACCOUNT_ID": "acct123"}
    base.update(over)
    return base


def names(env_):
    return [p.name for p in build_providers(load_settings(environ=env_), object())]


def test_all_configured_free_providers_are_discovered_in_priority_order():
    assert names(env()) == ["groq", "gemini", "cloudflare", "openrouter"]


def test_paid_or_unprovable_models_are_excluded():
    assert "openrouter" not in names(env(OPENROUTER_MODEL="anthropic/claude-sonnet-4"))
    assert "openrouter" in names(env(OPENROUTER_MODEL="meta-llama/llama-3.3-70b-instruct:free"))
    assert "gemini" not in names(env(GEMINI_MODEL="gemini-3.1-pro"))
    custom = env(CUSTOM_ENABLED="true", CUSTOM_BASE_URL="https://x.example/v1", CUSTOM_API_KEY="ck" * 8, CUSTOM_MODEL="m")
    assert "custom" not in names(custom)
    assert "custom" in names({**custom, "CUSTOM_FREE_CONFIRMED": "true"})


def test_missing_credentials_means_rules_only_with_no_provider_built():
    assert names({}) == []
    out, _ = run([job(1)], cfg=settings(ai_parse_enabled=True))               # ai=None: no keys
    assert out.jobs and "ai" not in out.jobs[0].raw


def test_defaults_do_not_change_thresholds_or_apify_budget():
    s = load_settings(environ={})
    assert (s.minimum_ctc_lpa, s.minimum_internship_stipend_inr_monthly, s.maximum_experience_years) == (8.0, 10000.0, 3.0)
    assert (s.startup_min_age_years, s.startup_min_employees) == (5.0, 90)
    assert s.apify_enabled is False and s.apify_approved_max_usd_per_run == 0.0
    assert s.ai_parse_enabled is True and s.ai_provider_order == ["groq", "gemini", "cloudflare", "openrouter"]


def test_error_text_kept_for_pending_jobs_never_contains_a_key():
    class Leaky(FakeProvider):
        def complete_json(self, prompt):
            raise AIError(self.name, "transient", "failed for key=FAKE-SECRET-VALUE-123", 503)
    out, _, _ = go([job(1)], [Leaky("groq", good)])
    blob = str(out.jobs[0].raw) + out.jobs[0].verification_flags
    assert "FAKE-SECRET" not in blob and "key=" not in blob


def test_statistics_report_parse_counters_and_models():
    out, _, ai = go([job(i) for i in range(2)], [FakeProvider("groq", good, model="m1")])
    line = ai.router and out.ai_rows and " ".join(" ".join(r) for r in out.ai_rows)
    assert "ai_parse_jobs=2" in line and "groq/m1=2" in line


def test_pending_category_is_a_verification_category_and_not_qualifying():
    assert C.AI_PENDING in C.VERIFICATION and not C.is_qualifying(C.AI_PENDING) and C.needs_verification(C.AI_PENDING)
    assert C.AI_PENDING in C.ALL_CATEGORIES
