"""Salary / stipend interpretation through the real pipeline."""
import pytest

from tests.helpers import category_of

EXP = "Experience: 1-2 years. "


@pytest.mark.parametrize("pay,expected", [
    ("CTC 5 LPA", "Excluded"), ("CTC 7.9 LPA", "Excluded"), ("CTC 8 LPA", "Strong Matches"), ("CTC 12 LPA", "Strong Matches"),
    ("CTC 8-12 LPA", "Strong Matches"), ("CTC 3-8 LPA", "Salary Verification Required"),
    ("", "Salary Undisclosed"),
])
def test_fulltime_annual_ctc(pay, expected):
    assert category_of(EXP + pay) == expected


def test_monthly_figure_is_never_treated_as_annual_ctc():
    # Rs 60,000 per month is 7.2 LPA annualised: not confirmed CTC, not clearly below either -> verify
    assert category_of(EXP + "Salary: Rs 60,000 per month") == "Salary Verification Required"


def test_monthly_figure_far_below_the_threshold_is_rejected():
    assert category_of(EXP + "Salary: Rs 20,000 per month") == "Excluded"


def test_foreign_currency_is_not_converted():
    assert category_of(EXP + "Salary: USD 90,000 per year") in ("Salary Verification Required", "Salary Undisclosed")


@pytest.mark.parametrize("stipend,expected", [("Stipend: Rs 8,000 per month", "Excluded"), ("Stipend: Rs 10,000 per month", "Paid Internships"),
                                              ("Stipend: Rs 25,000 per month", "Paid Internships"), ("This is an unpaid internship.", "Excluded")])
def test_internship_stipend_boundaries(stipend, expected):
    assert category_of(f"Experience: 0 years. {stipend}", title="Marketing Intern") == expected


def test_internship_with_unknown_stipend_needs_verification():
    assert category_of("Experience: 0 years. Great learning opportunity.", title="Marketing Intern") in (
        "Salary Undisclosed", "Salary Verification Required")
