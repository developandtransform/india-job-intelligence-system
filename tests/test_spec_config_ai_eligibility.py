"""Apify limit chain + diagnostics, AI outage re-probe, eligibility precedence, configuration/security hygiene. All mocked."""
import dataclasses
import re
import zipfile
from pathlib import Path

import pytest
import yaml

from config.settings import APIFY_ACTORS, apify_report, explicit_keys, load_settings
from connectors.apify_connector import ApifyConnector
from integrations.ai_router import AIRouter
from processing import categories as C
from tests.ai_fakes import FakeProvider
from tests.helpers import mk, run, settings
from tests.test_apify_gemini_mocked import FakeHttp

ROOT = Path(__file__).resolve().parents[1]
NOPE = Path("/nonexistent/.env")


# ------------------------------------------------------------------------------------------- Apify limit chain
def test_built_in_defaults_are_the_intended_conservative_limits():
    s = load_settings(environ={}, env_path=NOPE)
    assert {a: s.apify_max_results[a] for a in ("linkedin", "naukri", "iimjobs", "google_jobs")} == {"linkedin": 20, "naukri": 20, "iimjobs": 20, "google_jobs": 20}
    assert s.apify_max_results["glassdoor"] == 50 and s.apify_max_results["workday"] == 200
    assert s.apify_max_usd_per_actor == 0.25 and s.apify_max_queries_per_actor == 1


def test_env_file_values_flow_to_settings_and_to_the_actor_input(tmp_path):
    env = tmp_path / ".env"
    env.write_text("APIFY_ENABLED=true\nAPIFY_TOKENS=tok_a\nAPIFY_APPROVED_MAX_USD_PER_RUN=1.00\nAPIFY_MAX_USD_PER_ACTOR=0.25\n"
                   "APIFY_ENABLE_NAUKRI=true\nAPIFY_MAX_RESULTS_NAUKRI=20\nAPIFY_MAX_QUERIES_PER_ACTOR=1\n", encoding="utf-8")
    s = dataclasses.replace(load_settings(env_path=env, environ={}), dry_run=False)
    assert s.apify_max_results["naukri"] == 20 and s.enabled_apify_actors() == ["naukri"]
    http = FakeHttp(items=[{"title": f"t{i}"} for i in range(100)])                  # the actor "returns" 100 rows
    res = ApifyConnector(s, http).run()
    posts = [c for c in http.calls if c[0] == "POST" and "/runs" in c[1]]
    assert len(posts) == 1                                                            # one query per actor
    assert posts[0][2]["params"]["maxItems"] <= 20 and posts[0][2]["params"]["maxTotalChargeUsd"] <= 0.25
    assert res.raw_count <= 20                                                        # extra rows from the actor are never accepted
    assert res.source_stats["apify:naukri"]["requests"] == 1


def test_template_values_50_and_100_explain_the_production_discrepancy():
    """Production returned LinkedIn 50 / Naukri 100: the old .env.example shipped exactly those numbers (50, 100)."""
    s = load_settings(environ={"APIFY_MAX_RESULTS_LINKEDIN": "50", "APIFY_MAX_RESULTS_NAUKRI": "100"}, env_path=NOPE)
    assert s.apify_max_results["linkedin"] == 50 and s.apify_max_results["naukri"] == 100
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    for a in ("LINKEDIN", "NAUKRI", "IIMJOBS", "GOOGLE_JOBS"):
        assert re.search(rf"^APIFY_MAX_RESULTS_{a}=20$", text, re.M)                  # the shipped template now carries the intended limits


def test_apify_report_marks_defaults_vs_configured_and_never_prints_a_token():
    s = dataclasses.replace(load_settings(environ={}, env_path=NOPE), apify_token="SUPERSECRETTOKEN123", apify_enabled=True,
                            apify_approved_max_usd_per_run=1.0, apify_enable={"naukri": True})
    lines = "\n".join(apify_report(s, {"APIFY_ENABLED"}))
    assert "SUPERSECRETTOKEN123" not in lines and "tokens configured = 1" in lines
    assert "[DEFAULT - not set]" in lines and "[set in .env / secret]" in lines
    assert re.search(r"naukri\s+enable=ON\s+max_results=20\b.*WILL RUN", lines) and re.search(r"linkedin\s+enable=off.*will not run", lines)


def test_explicit_keys_distinguish_configured_from_default(tmp_path):
    env = tmp_path / ".env"
    env.write_text("APIFY_MAX_RESULTS_NAUKRI=20\nAPIFY_MAX_RESULTS_LINKEDIN=\n", encoding="utf-8")
    keys = explicit_keys(env, environ={})
    assert "APIFY_MAX_RESULTS_NAUKRI" in keys and "APIFY_MAX_RESULTS_LINKEDIN" not in keys


def test_disabled_actors_never_start_and_global_ceiling_holds():
    s = dataclasses.replace(settings(), apify_enabled=True, apify_token="t", apify_approved_max_usd_per_run=0.30, apify_max_usd_per_actor=0.25,
                            apify_enable={a: True for a in APIFY_ACTORS if a not in ("glassdoor", "workday")},
                            apify_max_queries_per_actor=1, dry_run=False)
    http = FakeHttp(items=[{"title": "x"}], cost=0.2)
    ApifyConnector(s, http).run()
    posts = [c for c in http.calls if c[0] == "POST" and "/runs" in c[1]]
    urls = " ".join(c[1] for c in posts)
    assert "glassdoor" not in urls and "workday" not in urls
    assert sum(c[2]["params"]["maxTotalChargeUsd"] for c in posts) <= 0.30 + 1e-9 or len(posts) <= 2


# ----------------------------------------------------------------------------------------------- AI fallback
def test_a_provider_with_a_transient_outage_is_paused_then_probed_once_and_recovers():
    from tests.ai_fakes import R, gemini_body, jerr
    from tests.test_ai_router import OKJ, gem, groq, router
    t = [0.0]
    g = gem(jerr(503, "overloaded"), jerr(503, "overloaded"), R(200, gemini_body(OKJ)), max_retries=0)
    m = groq(R(200, {"choices": [{"message": {"content": OKJ}, "finish_reason": "stop"}]}))
    r = router(g, m, clock=lambda: t[0])
    for _ in range(4):
        r.complete_json("x")                                                          # Gemini fails twice -> paused; Groq answers every time
    assert r.usage()["gemini"]["disabled"] and len(g.http.calls) == 2                 # the paused provider is not hammered
    t[0] += 301
    out, name = r.complete_json("y")
    assert name == "gemini" and not r.usage()["gemini"]["disabled"]                   # one probe after the cool-down, then back in service


def test_a_bad_key_stays_off_for_the_whole_run_even_after_the_cooldown():
    from tests.ai_fakes import R, gemini_body, jerr
    from tests.test_ai_router import OKJ, gem, groq, router
    t = [0.0]
    g = gem(jerr(401, "Invalid API Key"), R(200, gemini_body(OKJ)))
    r = router(g, groq(R(200, {"choices": [{"message": {"content": OKJ}, "finish_reason": "stop"}]})), clock=lambda: t[0])
    r.complete_json("a")
    t[0] += 99999
    r.complete_json("b")
    assert len(g.http.calls) == 1 and r.usage()["gemini"]["disabled"]


# -------------------------------------------------------------------------------------- eligibility precedence
EXP = "Experience: 1-2 years. "


@pytest.mark.parametrize("desc,title,company_reg,forbidden", [
    (EXP + "CTC 4 LPA", "Marketing Executive", None, {C.STRONG, C.POSSIBLE, C.INTERNSHIP}),
    ("Experience: 6-8 years. CTC 25 LPA", "Marketing Executive", None, {C.STRONG, C.POSSIBLE, C.INTERNSHIP}),
    ("Lead the marketing function. CTC 12 LPA.", "Associate Director Marketing", None, {C.STRONG, C.POSSIBLE, C.INTERNSHIP}),
    ("Experience: 0 years. Unpaid internship", "Marketing Intern", None, {C.STRONG, C.POSSIBLE, C.INTERNSHIP}),
    ("Experience: 0 years. Stipend: Rs 5,000 per month", "Marketing Intern", None, {C.STRONG, C.POSSIBLE, C.INTERNSHIP}),
])
def test_a_clearly_failed_hard_rule_can_never_land_in_a_qualifying_category(desc, title, company_reg, forbidden):
    out, _ = run([mk("1", title=title, desc=desc)])
    assert not out.jobs and out.stats.rejected == 1          # v2.1.0: a failed hard rule means the job is not stored at all


def test_high_score_never_promotes_a_job_with_a_missing_critical_fact():
    out, _ = run([mk("1", title="Digital Marketing Executive", desc="SEO, SEM, social media, brand marketing, campaigns, analytics, content. CTC 12 LPA.")])
    j = out.jobs[0]
    assert j.match_score >= 50 and j.category == C.EXPERIENCE_VERIFY


def test_multiple_uncertainties_are_all_preserved_in_flags_and_tags():
    out, _ = run([mk("1", title="Marketing Executive", company="Zzyzx Unheard Ltd", desc="Great role in brand marketing and campaigns.")])
    j = out.jobs[0]
    assert j.category == C.EXPERIENCE_VERIFY                                          # primary category decided by precedence
    for tag in ("Experience", "Company", "Salary"):
        assert tag in j.verify_tags
    assert "Experience:" in j.verification_flags and "Company:" in j.verification_flags and "Salary:" in j.verification_flags


def test_strong_match_requires_every_hard_rule_to_be_confirmed():
    from integrations.store import MemoryStore
    reg = MemoryStore([{"Company": "Infosys", "Classification": "MNC", "Evidence / Source URL": "https://infosys.com/about"}])
    out, _ = run([mk("1", title="Sales Executive", desc="Experience: 1-2 years. CTC 10 LPA. Lead generation, client outreach, B2B sales.")], reg)
    j = out.jobs[0]
    assert j.category == C.STRONG and not j.exclusion_reason and j.verify_tags == ""


def test_remote_job_restricted_to_another_country_is_not_accepted():
    out, _ = run([mk("1", title="Sales Executive", location="Remote - United States only", desc="Experience: 1-2 years. CTC 10 LPA. US candidates only.")])
    assert not out.jobs or out.jobs[0].category in (C.EXCLUDED, C.LOCATION_VERIFY)


def test_categories_in_sheet_and_digest_come_from_one_definition():
    out, store = run([mk("1", title="Sales Executive", desc="Experience: 1-2 years. CTC 10 LPA.")])
    assert next(iter(store.master.values()))["Category"] in C.ALL_CATEGORIES


# ----------------------------------------------------------------------------------------- hygiene / security
def test_every_documented_env_variable_is_read_by_the_settings_loader():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    names = set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]{3,})=", text, re.M))
    src = (ROOT / "config" / "settings.py").read_text(encoding="utf-8") + (ROOT / "integrations" / "ai_providers.py").read_text(encoding="utf-8") + \
        (ROOT / "main.py").read_text(encoding="utf-8")
    missing = [n for n in names if n not in src and not any(n.startswith(p) and f'f"{p}' in src for p in ("APIFY_MAX_RESULTS_", "APIFY_ENABLE_", "APIFY_INPUT_JSON_"))]
    assert missing == [], missing


def test_env_example_contains_no_real_looking_secret():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    for line in text.splitlines():
        m = re.match(r"^(GMAIL_APP_PASSWORD|GEMINI_API_KEY|GROQ_API_KEY|APIFY_TOKEN|APIFY_TOKENS|GOOGLE_SERVICE_ACCOUNT_JSON|CLOUDFLARE_API_TOKEN)=(.*)$", line)
        if m:
            assert m.group(2).strip() == "", line


def test_scheduled_production_stays_gated_and_manual_dry_run_remains():
    y = yaml.safe_load((ROOT / ".github/workflows/daily_jobs.yml").read_text(encoding="utf-8"))
    on = y.get("on", y.get(True))
    assert on["schedule"][0]["cron"] == "30 3 * * *"
    assert on["workflow_dispatch"]["inputs"]["mode"]["default"] == "dry-run"
    raw = (ROOT / ".github/workflows/daily_jobs.yml").read_text(encoding="utf-8")
    assert "ENABLE_SCHEDULED_PRODUCTION" in raw and "APP_ENV_FILE" in raw
    assert "ENABLE_SCHEDULED_PRODUCTION: true" not in raw and "ENABLE_SCHEDULED_PRODUCTION=true" not in raw.replace('"true"', "")
