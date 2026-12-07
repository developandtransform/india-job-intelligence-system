"""The ONE definition of the eligibility categories.

Everything that names a category - the eligibility engine, the Jobs sheet, its filter views, the Dashboard formulas and the
e-mail digest - imports it from here, so a label can never drift between the sheet and the e-mail.

Groups
------
qualifying    meets every hard rule (Strong / Possible matches, Paid internships)
verification  nothing is disproved but a critical fact is missing or ambiguous (each one has its own category)
rejected      a hard rule is clearly failed
"""
from __future__ import annotations

STRONG = "Strong Matches"
POSSIBLE = "Possible Matches"
INTERNSHIP = "Paid Internships"
SALARY_UNDISCLOSED = "Salary Undisclosed"
SALARY_VERIFY = "Salary Verification Required"
COMPANY_VERIFY = "Company Verification Required"
EXPERIENCE_VERIFY = "Experience Verification Required"
LOCATION_VERIFY = "Location Verification Required"
AI_PENDING = "AI Processing Pending"
EXCLUDED = "Excluded"

QUALIFYING = (STRONG, POSSIBLE, INTERNSHIP)
VERIFICATION = (EXPERIENCE_VERIFY, COMPANY_VERIFY, SALARY_VERIFY, SALARY_UNDISCLOSED, LOCATION_VERIFY, AI_PENDING)
ALL_CATEGORIES = [*QUALIFYING, SALARY_UNDISCLOSED, SALARY_VERIFY, COMPANY_VERIFY, EXPERIENCE_VERIFY, LOCATION_VERIFY, AI_PENDING, EXCLUDED]

SHORT_LABEL = {STRONG: "Strong", POSSIBLE: "Possible", INTERNSHIP: "Internship", SALARY_UNDISCLOSED: "Salary undisclosed",
               SALARY_VERIFY: "Salary to verify", COMPANY_VERIFY: "Company to verify", EXPERIENCE_VERIFY: "Experience to verify",
               LOCATION_VERIFY: "Location to verify", AI_PENDING: "AI pending", EXCLUDED: "Rejected"}

BLURB = {
    STRONG: "Meets every hard rule and is a strong fit for your target functions.",
    POSSIBLE: "Meets every hard rule; weaker functional fit.",
    INTERNSHIP: "Paid internship with a stipend at or above your minimum.",
    SALARY_UNDISCLOSED: "Everything else fits, but pay is not stated - check before applying.",
    SALARY_VERIFY: "The pay range crosses your threshold or is unclear.",
    COMPANY_VERIFY: "Startup age/size (or the company type) could not be verified - fill the Company Registry.",
    EXPERIENCE_VERIFY: "Experience requirement missing, open-ended or contradictory.",
    LOCATION_VERIFY: "Remote or vague location with no stated eligibility for candidates in India.",
    AI_PENDING: "AI has not read this job yet (free quota used up or providers down); it is retried on the next run.",
    EXCLUDED: "A hard rule is clearly failed.",
}


def group(category: str) -> str:
    if category in QUALIFYING:
        return "qualifying"
    if category in VERIFICATION:
        return "verification"
    return "rejected"


def is_qualifying(category: str) -> bool:
    return category in QUALIFYING


def needs_verification(category: str) -> bool:
    return category in VERIFICATION
