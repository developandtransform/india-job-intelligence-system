"""Company normalisation, registry matching, suggestions and queueing."""
from datetime import date

import pytest

from core.textutil import company_keys
from processing.company_verification import CompanyRegistry, evaluate_company
from tests.helpers import run, mk, settings
from integrations.store import MemoryStore

GOOD = "Experience: 1-2 years. CTC 10 LPA."
D = date(2026, 11, 27)


@pytest.mark.parametrize("a,b", [("Lowe's India", "Lowes"), ("JPMorgan Chase & Co.", "JPMorganChase"), ("Flex (India)", "Flex Ltd"),
                                 ("Deloitte India Pvt. Ltd.", "Deloitte"), ("HCL Technologies Limited", "HCL Technologies")])
def test_name_variants_share_a_key(a, b):
    assert set(company_keys(a)) & set(company_keys(b))


def test_one_registry_row_matches_every_spelling():
    reg = CompanyRegistry()
    reg.load_sheet_rows([{"Company Name": "Flex", "Classification": "MNC", "Evidence URL": "https://flex.com/about"}])
    for n in ("Flex", "Flex Ltd", "FLEX (India)", "Flex India Pvt Ltd"):
        assert reg.lookup(n) is not None


def test_established_company_is_not_forced_through_startup_rules():
    reg = CompanyRegistry()
    reg.load_sheet_rows([{"Company Name": "Big Co", "Classification": "MNC", "Employee Count": "20"}])
    assert evaluate_company("Big Co", "", {}, reg, 5, 90, D).status == "Eligible"


@pytest.mark.parametrize("founded,emp,status", [(2022, 500, "Excluded"), (2023, 500, "Excluded"), (2015, 89, "Excluded"), (2015, 90, "Eligible"),
                                                (2015, 150, "Eligible"), (2015, 400, "Eligible"), (2015, "", "Verification Required"),
                                                ("", 500, "Verification Required")])
def test_startup_thresholds(founded, emp, status):
    reg = CompanyRegistry()
    reg.load_sheet_rows([{"Company Name": "S", "Classification": "Startup", "Founding Year": str(founded), "Employee Count": str(emp)}])
    assert evaluate_company("S", "", {}, reg, 5, 90, D).status == status


def test_year_only_founding_that_straddles_five_years_is_not_assumed_old_enough():
    reg = CompanyRegistry()
    reg.load_sheet_rows([{"Company Name": "S", "Classification": "Startup", "Founding Year": "2021", "Employee Count": "100"}])
    r = evaluate_company("S", "", {}, reg, 5, 90, date(2026, 11, 27))
    assert r.status == "Verification Required" and "straddles 5" in r.reason
    reg.load_sheet_rows([{"Company Name": "S", "Classification": "Startup", "Founding Year": "2020", "Employee Count": "100"}])
    assert evaluate_company("S", "", {}, reg, 5, 90, date(2026, 11, 27)).status == "Eligible"


def test_employee_count_bands_do_not_prove_the_threshold():
    reg = CompanyRegistry()
    r = evaluate_company("Unknown Co", "", {"employees": "51-200", "founded_year": 2010}, reg, 5, 90, D)
    assert r.status != "Eligible"                                    # 51-200 straddles 90
    r = evaluate_company("Unknown Co", "", {"employees": "11-50", "founded_year": 2010}, reg, 5, 90, D)
    assert r.status != "Eligible"


def test_recognised_name_alone_is_not_proof_in_strict_mode():
    out, _ = run([mk("1", company="Deloitte", desc=GOOD)], cfg=settings(company_seed_mode="strict"))
    assert out.jobs[0].category == "Company Verification Required" and "unverified bundled seed" in out.jobs[0].verification_flags


def test_strict_seed_company_is_queued_with_an_unconfirmed_suggestion():
    out, store = run([mk("1", company="Deloitte", desc=GOOD)], cfg=settings(company_seed_mode="strict"))
    row = next(r for r in store.registry if r["Company Name"] == "Deloitte")
    assert row["Suggested Classification"] and not row.get("Classification")
    assert out.jobs[0].category == "Company Verification Required"


def test_confirming_the_suggestion_makes_the_company_count_from_then_on():
    reg = [{"Company Name": "Deloitte", "Suggested Classification": "MNC", "Verification Status": "Verified"}]
    out, _ = run([mk("1", company="Deloitte", desc=GOOD)], MemoryStore(reg), cfg=settings(company_seed_mode="strict"))
    assert out.jobs[0].category == "Strong Matches"


def test_unconfirmed_suggestion_does_not_count():
    reg = [{"Company Name": "Deloitte", "Suggested Classification": "MNC", "Verification Status": "Unverified"}]
    out, _ = run([mk("1", company="Deloitte", desc=GOOD)], MemoryStore(reg), cfg=settings(company_seed_mode="strict"))
    assert out.jobs[0].category == "Company Verification Required"


def test_manual_registry_correction_overrides_the_seed_and_keeps_evidence():
    reg = [{"Company Name": "Infosys", "Classification": "Startup", "Founding Year": "2024", "Employee Count": "10", "Evidence URL": "https://example.com/e"}]
    out, _ = run([mk("1", company="Infosys", desc=GOOD)], MemoryStore(reg))
    assert not out.jobs and out.stats.rejected == 1          # v2.1.0: the corrected registry row makes it an ineligible startup -> never stored


def test_companies_behind_rejected_jobs_do_not_clutter_the_registry():
    _, store = run([mk("1", company="Zed Rejected Corp", desc="Experience: 8+ years. CTC 30 LPA."),
                    mk("2", title="Sales Executive", company="Zed Eligible Corp", desc=GOOD)])
    names = {r["Company Name"] for r in store.registry}
    assert "Zed Eligible Corp" in names and "Zed Rejected Corp" not in names


def test_registry_never_gets_duplicate_rows_for_spelling_variants():
    store = MemoryStore()
    n = store.add_registry_names(["Flex Ltd", "Flex (India)", "FLEX"], "2026-11-27")
    assert n == 1 and len(store.registry) == 1
