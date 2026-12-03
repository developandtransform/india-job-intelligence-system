"""v2.1.0: strict eligibility gate (rejected jobs never stored) and the write-once Run Date."""
from __future__ import annotations

import dataclasses

from core.models import Job
from integrations.store import MemoryStore
from processing.lifecycle import backfill_run_dates
from tests.helpers import mk, run, settings

GOOD = "Experience: 1-2 years. CTC 12 LPA. Lead generation, CRM, client outreach, negotiation, excel."
DEFAULT_COMPANY = "Infosys"      # tests use the bundled seed in 'flag' mode (helpers.settings), as the other rule tests do


def stored(store):
    return {r["Internal Job ID"]: r for r in store.master.values()}


def test_eligible_job_is_stored_with_run_date_today():
    out, store = run([mk("1", desc=GOOD)])
    rec = next(iter(store.master.values()))
    assert rec["Category"] in ("Strong Matches", "Possible Matches") and rec["Run Date"] == "2026-11-24"
    assert out.stats.eligible_added == 1 and out.stats.rejected == 0


def test_job_below_minimum_salary_is_rejected_and_never_stored():
    out, store = run([mk("1", desc="Experience: 1-2 years. CTC 5 LPA. Lead generation, CRM, sales.")])
    assert store.master == {} and out.stats.rejected == 1
    assert any("salary" in k.lower() for k in out.stats.rejected_by_reason)


def test_job_above_maximum_experience_is_rejected():
    out, store = run([mk("1", desc="Experience: 6-8 years. CTC 20 LPA. Lead generation, CRM, sales.")])
    assert store.master == {} and out.stats.rejected == 1
    assert any("Experience" in k for k in out.stats.rejected_by_reason)


def test_ineligible_startup_is_rejected():
    reg = [{"Company": "Tiny Labs", "Classification": "Startup", "Founded Year": "2024", "Employee Count": "20", "Verification Status": "Verified"}]
    out, store = run([mk("1", company="Tiny Labs", desc=GOOD)], MemoryStore(reg))
    assert store.master == {} and out.stats.rejected == 1


def test_unverified_company_goes_to_verification_not_rejected_and_is_counted():
    cfg = settings(company_seed_mode="strict")
    out, store = run([mk("1", company="Mystery Startup Pvt Ltd", desc=GOOD)], cfg=cfg)
    rec = next(iter(store.master.values()))
    assert rec["Category"] == "Company Verification Required"
    assert out.stats.needs_verification == 1 and out.stats.eligible_added == 0 and out.stats.rejected == 0


def test_verification_jobs_can_be_switched_off():
    cfg = settings(company_seed_mode="strict", persist_verification_jobs=False)
    out, store = run([mk("1", company="Mystery Startup Pvt Ltd", desc=GOOD)], cfg=cfg)
    assert store.master == {} and out.stats.needs_verification == 1 and out.stats.verification_not_stored == 1


def test_missing_salary_is_salary_undisclosed_and_missing_experience_needs_verification():
    _, s1 = run([mk("1", desc="Experience: 1-2 years. Lead generation, CRM, client outreach, sales.")])
    assert next(iter(s1.master.values()))["Category"] == "Salary Undisclosed"
    _, s2 = run([mk("2", desc="CTC 12 LPA. Lead generation, CRM, client outreach, sales.")])
    assert next(iter(s2.master.values()))["Category"] == "Experience Verification Required"


def test_high_relevance_cannot_rescue_a_failed_rule_even_for_a_possible_match_title():
    desc = "Experience: 5-7 years. CTC 25 LPA. Lead generation, CRM, client outreach, negotiation, excel, sql, marketing."
    out, store = run([mk("1", title="Marketing Manager", desc=desc)])
    assert store.master == {} and out.stats.rejected == 1


def test_run_date_is_preserved_when_the_job_is_seen_again_on_a_later_day():
    store = MemoryStore()
    run([mk("1", desc=GOOD)], store, today="2026-11-24")
    first = next(iter(store.master.values()))["Run Date"]
    run([mk("1", desc=GOOD)], store, today="2026-11-30")
    again = next(iter(store.master.values()))
    assert first == "2026-11-24" and again["Run Date"] == "2026-11-24" and again["Last Seen Date"] == "2026-11-30"


def test_store_never_overwrites_an_existing_run_date():
    store = MemoryStore()
    j = Job(internal_id="a1", title="x", company="y", run_date="2026-01-05")
    store.save_master([j])
    j2 = Job(internal_id="a1", title="x", company="y", run_date="2026-12-31")
    store.save_master([j2])
    assert store.master["a1"]["Run Date"] == "2026-01-05"


def test_historical_rows_get_run_date_only_from_real_first_seen_evidence():
    a = Job(internal_id="a", first_seen="2026-10-03")
    b = Job(internal_id="b", first_seen="")
    c = Job(internal_id="c", first_seen="03/10/2026")
    d = Job(internal_id="d", first_seen="2026-09-01", run_date="2026-09-02")
    n = backfill_run_dates({"a": a, "b": b, "c": c, "d": d})
    assert (a.run_date, b.run_date, c.run_date, d.run_date) == ("2026-10-03", "", "", "2026-09-02") and n == 1


def test_run_date_backfill_happens_in_a_pipeline_run_and_is_idempotent():
    store = MemoryStore()
    j = Job(internal_id="old1", title="Sales Executive", company="Infosys", location="Pune, India", job_url="https://e.com/1",
            category="Strong Matches", job_status="Active", first_seen="2026-10-03", description=GOOD, full_description=GOOD)
    j.source_keys = ["stub:old"]
    store.master["old1"] = j.to_record()
    run([], store, today="2026-12-01")
    assert store.master["old1"]["Run Date"] == "2026-10-03"
    run([], store, today="2026-12-02")
    assert store.master["old1"]["Run Date"] == "2026-10-03"


def test_run_history_records_rejections_and_counts():
    out, store = run([mk("1", desc=GOOD), mk("2", title="Marketing Manager", desc="Experience: 7+ years. CTC 30 LPA. sales crm")])
    row = next(r for r in store.run_history if r[1] == "Run")
    from integrations import sheet_schema as S
    h = {name: row[i] for i, name in enumerate(S.RUN_HEADERS)}
    assert h["Rejected Jobs"] == "1" and h["Eligible Jobs Added"] == "1" and "Experience" in h["Rejection Reasons"]
