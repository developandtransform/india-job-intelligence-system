"""Experience interpretation - the spec table, evidence ranking, conflicts, senior titles, and the sheet round trip."""
import pytest

from core.models import Job
from processing import experience_filter as xf
from tests.helpers import category_of

ELI, VER, EXC = xf.ELIGIBLE, xf.VERIFY, xf.EXCLUDED


def ev(title="Analyst", desc="", **kw):
    return xf.evaluate_experience(title, desc, limit=3.0, **kw)


@pytest.mark.parametrize("desc,expected", [
    ("Freshers welcome. Entry level role.", ELI), ("Experience: 0 years", ELI), ("0-1 years of experience", ELI),
    ("1-2 years of experience", ELI), ("1-3 years of experience", ELI), ("Experience: 3 years", ELI),
    ("2+ years of experience", VER), ("3+ years of experience", VER), ("Minimum 3 years of experience", VER),
    ("3-5 years of experience", EXC), ("5-8 years of experience", EXC), ("12+ years of experience", EXC), ("4+ years of experience", EXC),
    ("We are a fast growing team that loves coffee.", VER),                     # missing
])
def test_spec_table(desc, expected):
    assert ev(desc=desc).status == expected


def test_open_ended_minimum_is_never_proof_of_a_maximum():
    r = ev(desc="2+ years of experience")
    assert r.status == VER and "upper bound is unknown" in r.reason and r.display == "2+ yrs"


def test_title_12_plus_is_not_diluted_by_a_description_2_plus():
    """The exact production bug: 'Digital Marketing Manager (Exp 12+ yrs)' was shown as 'exp: 2+ yrs' and queued for verification."""
    r = ev("Digital Marketing Manager (Exp 12+ yrs)", "We want 2+ years of experience in SEO and analytics.")
    assert r.status == EXC and r.display == "12+ yrs" and not r.conflict


def test_title_over_limit_and_description_within_limit_is_a_preserved_contradiction():
    r = ev("Marketing Manager (Exp 12+ yrs)", "Experience required: 0-2 years")
    assert r.status == VER and r.conflict
    assert "12+ yrs (title)" in r.display and "0-2 yrs (description)" in r.display


def test_title_within_limit_description_over_limit_is_a_contradiction():
    r = ev("Marketing Executive (0-2 yrs)", "5+ years of experience in sales")
    assert r.status == VER and r.conflict and "0-2 yrs (title)" in r.display and "5+ yrs (description)" in r.display


def test_structured_field_outranks_description_noise():
    r = xf.evaluate_experience("Analyst", "2+ years Excel", hint_text="5-8 Yrs", limit=3.0)
    assert r.status == EXC


@pytest.mark.parametrize("title", ["Associate Director / Director – Marketing", "Head of Communications", "Vice President - Sales",
                                   "Marketing Head", "Business Analyst-VP", "General Manager - Operations"])
def test_senior_titles_without_a_stated_requirement_are_rejected_not_queued(title):
    r = ev(title, "Lead the function.")
    assert r.status == EXC and r.source == "title-seniority"


@pytest.mark.parametrize("title", ["Management Trainee", "GM Trainee", "Marketing Manager", "Head Office Accountant", "Sales Executive",
                                   "Sr. Project Associate – Health & EVP Programs", "Associate - Marketing"])
def test_titles_that_are_not_clearly_senior_are_not_rejected_on_title_alone(title):
    assert ev(title, "").status == VER


def test_senior_title_with_an_explicit_early_career_statement_is_a_contradiction():
    r = ev("Director - Marketing", "0-2 years of experience")
    assert r.status == VER and r.conflict


def test_month_durations_in_titles_are_not_experience():
    assert ev("Marketing Intern (3 months)", "").status == VER      # duration is not a requirement: still 'missing'


def test_end_to_end_senior_title_is_excluded_and_conflict_label_is_stable():
    assert category_of("Lead brand strategy.", title="Associate Director / Director – Marketing") == "Excluded"
    assert category_of("2+ years of SEO. CTC 10 LPA.", title="Digital Marketing Manager (Exp 12+ yrs)") == "Excluded"


def test_conflict_label_survives_a_round_trip_through_the_sheet():
    from tests.helpers import run
    out, store = run([__import__("tests.helpers", fromlist=["mk"]).mk("c1", title="Marketing Manager (Exp 12+ yrs)", desc="Experience required: 0-2 years. CTC 10 LPA.")])
    rec = next(iter(store.master.values()))
    assert rec["Category"] == "Experience Verification Required" and rec["Experience Text"].startswith("Conflict:")
    j = Job.from_record(rec)
    assert j.exp_display == "Conflict: 12+ yrs (title) vs 0-2 yrs (description)"                  # never collapses to one number
    assert "Experience" in j.verify_tags


def test_reason_for_open_ended_is_not_reported_as_missing():
    from tests.helpers import run, mk
    out, _ = run([mk("o1", title="Sales Executive", desc="2+ years of experience. CTC 10 LPA.")])
    j = out.jobs[0]
    assert "no explicit or consistent experience requirement found" not in j.verification_flags
    assert "open-ended minimum" in j.verification_flags
