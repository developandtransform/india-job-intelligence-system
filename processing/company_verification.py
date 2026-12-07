"""Company classification and the startup eligibility rule.

Rule (project brief)
--------------------
* A **startup** is eligible only if it is >= STARTUP_MIN_AGE_YEARS (5) years old **and** has >= STARTUP_MIN_EMPLOYEES (90)
  employees. Age is computed from today's date on every run.
* **Every other kind of company** (MNC, large Indian company, bank, consulting firm, SME, ...) has *no* age or
  employee restriction.
* Unknown age/headcount, or an unclear classification -> ``Verification Required``. Nothing is guessed.

Evidence sources (best first): the ``Company Registry`` tab of the Google Sheet (you edit it) > the bundled seed
registry > structured company data returned by a source (founded year / employee count). A company name that merely
*looks* like a bank or consultancy is shown as a hint but never unlocks eligibility on its own.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

from config.profile import STARTUP_LANGUAGE
from core.textutil import company_keys, fmt_num, norm_company

log = logging.getLogger("company")

ELIGIBLE = "Eligible"
EXCLUDED = "Excluded"
VERIFY = "Verification Required"

CLASSIFICATIONS = ["Startup", "MNC", "Large Indian company", "Mid-sized company", "Established company", "SME",
                   "Bank/Financial institution", "Consulting firm", "Other"]
NON_STARTUP = {c for c in CLASSIFICATIONS if c != "Startup"}

SEED_PATH = Path(__file__).resolve().parent.parent / "config" / "company_seed.yaml"

_NAME_HINTS = [
    ("Bank/Financial institution", re.compile(r"\b(bank|insurance|assurance|mutual fund|asset management|securities|housing finance)\b", re.I)),
    ("Consulting firm", re.compile(r"\b(consulting|consultancy|advisors|advisory)\b", re.I)),
]


# Explicit wording that names an ESTABLISHED (non-startup) class. Used for a source's company-type label and for the AI-read
# company type (v2.2.1). Deliberately short: banks/consultancies by name or vague words ("leading", "growing") never match.
_LABELS = [
    ("MNC", re.compile(r"(?<!non[- ])\bmnc\b|multi-?national", re.I)),
    ("Large Indian company", re.compile(r"large indian (?:company|conglomerate|enterprise|group|corporate)|indian conglomerate", re.I)),
    ("Established company", re.compile(r"(?:well[- ])?established (?:company|organi[sz]ation|firm|enterprise|corporate)|fortune\s*(?:global\s*)?\d{2,4}\b|"
                                      r"publicly (?:listed|traded)|listed (?:company|on (?:nse|bse|nasdaq|nyse))", re.I)),
]


def label_to_classification(text: str) -> str:
    """'multinational' -> 'MNC' ... or '' when the text does not explicitly name an established-company class."""
    for cls, rx in _LABELS:
        if rx.search(text or ""):
            return cls
    return ""


def stated_age(hints: dict) -> tuple[float, float, str] | None:
    """An EXPLICIT company age ("12 years old", "over 10 years") as (lowest, highest, text). It never becomes a founding year.
    "over N" gives a lower bound only; a plain "N years" is read with +-1 year of slack, so nothing is rounded in the company's favour."""
    try:
        n = float(hints.get("age_years"))
    except (TypeError, ValueError):
        return None
    if not 0 < n <= 300:
        return None
    if hints.get("age_lower_only"):
        return n, 999.0, f"{fmt_num(n)}+ (stated)"
    return max(0.0, n - 1.0), n + 1.0, f"~{fmt_num(n)} (stated)"


@dataclass
class CompanyRecord:
    name: str
    classification: str = ""
    founded: str = ""          # "2014" or "2014-06" or "2014-06-12"
    employees: str = ""        # "250", "51-200", "1001-5000", "10000+"
    evidence: str = ""
    verified_by: str = ""      # Seed | User | Source
    verification_status: str = "Unverified"   # Verified (evidence URL + date recorded) | Unverified | User-provided (no evidence)
    evidence_url: str = ""
    verified_date: str = ""
    suggested: str = ""        # a classification that was SUGGESTED (bundled seed) but never confirmed - does not decide eligibility


@dataclass
class CompanyResult:
    status: str = VERIFY
    classification: str = ""
    startup_status: str = ""
    evidence: str = ""
    founded: str = ""
    age_text: str = ""
    employees_text: str = ""
    reason: str = ""
    unverified: bool = False      # classification relies on data with no recorded evidence
    unknown: bool = False         # the company is not (usefully) in the registry: the caller may queue it for verification
    suggestion: str = ""          # unconfirmed classification worth showing next to the registry row


# ---------------------------------------------------------------- parsing
def parse_employees(text: str | int | float | None) -> tuple[int | None, int | None]:
    """'250' -> (250,250); '51-200' -> (51,200); '10,000+' -> (10000,None); unknown -> (None,None)."""
    if text is None or str(text).strip() == "":
        return None, None
    t = str(text).lower().replace(",", "").replace("employees", "").strip()
    m = re.match(r"(\d+)\s*(?:-|–|to)\s*(\d+)", t)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.match(r"(\d+)\s*\+", t)
    if m:
        return int(m.group(1)), None
    m = re.match(r"(\d+(?:\.\d+)?)\s*(k)?$", t)
    if m:
        n = int(float(m.group(1)) * (1000 if m.group(2) else 1))
        return n, n
    return None, None


def age_bounds(founded: str | int | None, today: date) -> tuple[float, float] | None:
    """(lowest possible age, highest possible age) in years given a year / year-month / full date."""
    if founded is None or str(founded).strip() == "":
        return None
    s = str(founded).strip()
    m = re.match(r"^(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?", s)
    if not m:
        m2 = re.match(r"^(\d{1,2})/(\d{4})$", s)
        if not m2:
            return None
        y, mo, d = int(m2.group(2)), int(m2.group(1)), None
    else:
        y = int(m.group(1))
        mo = int(m.group(2)) if m.group(2) else None
        d = int(m.group(3)) if m.group(3) else None
    if not (1800 <= y <= today.year):
        return None
    try:
        if mo and d:
            exact = (today - date(y, mo, d)).days / 365.25
            return exact, exact
        if mo:
            start = date(y, mo, 1)
            end = date(y + (mo == 12), (mo % 12) + 1, 1)
            return (today - end).days / 365.25, (today - start).days / 365.25
    except ValueError:
        return None
    return (today - date(y, 12, 31)).days / 365.25, (today - date(y, 1, 1)).days / 365.25


# --------------------------------------------------------------- registry
# Registry sheet headers. The NEW names are canonical; the older ones are still accepted when reading.
REGISTRY_ALIASES = {"Company": "Company Name", "Founded Year": "Founding Year", "Evidence / Source URL": "Evidence URL"}


def canonical_registry_row(row: dict[str, str]) -> dict[str, str]:
    """A registry row with the canonical header names (old names are translated, nothing is dropped)."""
    out = dict(row)
    for old, new in REGISTRY_ALIASES.items():
        if old in out and not out.get(new):
            out[new] = out[old]
    return out


class CompanyRegistry:
    """Lookup of known companies. Sheet rows (user) override the bundled seed. Names are matched on every key from
    ``company_keys`` so spelling/spacing/legal-suffix variants of one employer resolve to one record."""

    def __init__(self) -> None:
        self._by_key: dict[str, CompanyRecord] = {}
        self.pending: dict[str, str] = {}   # normalised key -> display name (companies to add to the sheet)
        self.pending_info: dict[str, dict[str, str]] = {}   # normalised key -> {"suggested": ..., "employees": ..., "founded": ...}

    def add(self, rec: CompanyRecord, aliases: list[str] | None = None, override: bool = True) -> None:
        for n in [rec.name, *(aliases or [])]:
            for key in company_keys(n):
                if key and (override or key not in self._by_key):
                    self._by_key[key] = rec

    def load_seed(self, path: Path = SEED_PATH) -> int:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as exc:
            log.warning("Could not read company seed registry: %s", exc)
            return 0
        n = 0
        for item in data.get("companies", []):
            url, vdate = str(item.get("evidence_url", "") or ""), str(item.get("verified_date", "") or "")
            rec = CompanyRecord(item["name"], item.get("classification", ""), str(item.get("founded", "") or ""),
                                str(item.get("employees", "") or ""),
                                url or "UNVERIFIED bundled seed - general knowledge, no evidence recorded", "Seed",
                                "Verified" if (url and vdate) else "Unverified", url, vdate)
            self.add(rec, item.get("aliases") or [], override=False)
            n += 1
        return n

    def load_sheet_rows(self, rows: list[dict[str, str]]) -> int:
        n = 0
        for raw in rows:
            r = canonical_registry_row(raw)
            name = (r.get("Company Name") or "").strip()
            if not name:
                continue
            cls = (r.get("Classification") or "").strip()
            status = (r.get("Verification Status") or "").strip()
            suggested = (r.get("Suggested Classification") or "").strip()
            by = (r.get("Verified By") or "").strip()
            if not cls and suggested and status.lower() == "verified" and suggested in CLASSIFICATIONS:
                cls, by = suggested, by or "User (confirmed suggestion)"     # you confirmed it: from now on it counts
            url = (r.get("Evidence URL") or "").strip()
            note = "Company Registry tab (entered by you, no evidence URL)"
            rec = CompanyRecord(name, cls, str(r.get("Founding Year") or "").strip(), str(r.get("Employee Count") or "").strip(),
                                url or note, "User", "Verified" if url else "User-provided (no evidence)", url,
                                (r.get("Last Updated") or "").strip(), suggested)
            if by:
                rec.verified_by = by if by.lower() != "user" else "User"
            if cls or rec.founded or rec.employees:
                self.add(rec, override=True)
                n += 1
            else:
                for key in company_keys(name):          # known to the sheet already, still pending
                    self._by_key.setdefault(key, rec)
        return n

    def lookup(self, name: str) -> CompanyRecord | None:
        for key in company_keys(name):
            rec = self._by_key.get(key)
            if rec is not None:
                return rec
        return None

    def note_unknown(self, name: str, suggestion: str = "", employees: str = "", founded: str = "") -> None:
        """Queue a company for the registry sheet. A name the SHEET already lists is never queued twice; a name known only
        from the unverified seed is queued (with the seed's classification as a suggestion) so that you can confirm it once."""
        keys = company_keys(name)
        if not keys:
            return
        rec = self._by_key.get(keys[0]) or (self._by_key.get(keys[1]) if len(keys) > 1 else None)
        if rec is not None and rec.verified_by != "Seed":
            return
        key = keys[0]
        self.pending.setdefault(key, name.strip())
        info = self.pending_info.setdefault(key, {})
        for k, v in (("suggested", suggestion), ("employees", employees), ("founded", founded)):
            if v and not info.get(k):
                info[k] = v


def name_hint(name: str) -> str:
    for cls, rx in _NAME_HINTS:
        if rx.search(name or ""):
            return cls
    return ""


def startup_language(text: str) -> bool:
    head = (text or "")[:3500]
    return any(re.search(p, head, re.I) for p in STARTUP_LANGUAGE)


# --------------------------------------------------------------- decision
def _startup_test(founded: str, employees: str, min_age: float, min_emp: int, today: date,
                  stated: tuple[float, float, str] | None = None) -> tuple[str, str, str, str]:
    """Return (status, startup_status, age_text, reason) for a company known/assumed to be a startup.
    ``stated`` (an explicit age with no founding year) is used ONLY when no founding year is known; thresholds are unchanged."""
    bounds = age_bounds(founded, today)
    from_stated = bounds is None and stated is not None
    if from_stated:
        bounds = (stated[0], stated[1])
    lo_e, hi_e = parse_employees(employees)
    age_text = "" if not bounds else (stated[2] if from_stated else fmt_num(round(bounds[0], 1)) if abs(bounds[0] - bounds[1]) < 0.05
                                       else f"{fmt_num(round(bounds[0], 1))}-{fmt_num(round(bounds[1], 1))}")
    age_ok = None if bounds is None else (True if bounds[0] >= min_age else (False if bounds[1] < min_age else None))
    emp_ok = None if lo_e is None else (True if lo_e >= min_emp else (False if (hi_e is not None and hi_e < min_emp) else None))
    if age_ok is False or emp_ok is False:
        why = []
        if age_ok is False:
            why.append(f"younger than {fmt_num(min_age)} years (age ~{age_text})")
        if emp_ok is False:
            why.append(f"fewer than {min_emp} employees ({employees})")
        return EXCLUDED, "Startup - fails criteria", age_text, "; ".join(why)
    if age_ok and emp_ok:
        return ELIGIBLE, "Startup - meets criteria", age_text, f"age ~{age_text} years and {employees} employees"
    missing = []
    if age_ok is None:
        missing.append("founding year/month" if bounds is None else f"exact founding date (age ~{age_text} straddles {fmt_num(min_age)})")
    if emp_ok is None:
        missing.append("employee count" if lo_e is None else f"employee count ({employees} straddles {min_emp})")
    return VERIFY, "Startup - verification required", age_text, "need " + " and ".join(missing)


def evaluate_company(name: str, description: str, hints: dict, registry: CompanyRegistry,
                     min_age: float, min_emp: int, today: date, seed_mode: str = "flag") -> CompanyResult:
    """Decide whether a company passes the company rule. ``hints`` is the connector-provided company data."""
    hints = hints or {}
    rec = registry.lookup(name)
    founded = str(hints.get("founded_year") or "")
    employees = str(hints.get("employees") or "")
    guess = name_hint(name)
    stated = stated_age(hints)

    # 1) registry (sheet > seed) is authoritative for classification
    if rec and rec.classification:
        f = rec.founded or founded
        e = rec.employees or employees
        unverified_seed = rec.verified_by == "Seed" and rec.verification_status != "Verified"
        if unverified_seed and seed_mode == "strict":
            return CompanyResult(VERIFY, rec.classification + " (unverified seed)", "Verification required",
                                 "Unverified bundled seed (COMPANY_SEED_MODE=strict)", f, "", e,
                                 "classification exists only in the unverified bundled seed - confirm it in the Company Registry tab "
                                 "(set Verification Status = Verified next to the suggested classification)",
                                 unknown=True, suggestion=rec.classification)
        if rec.classification in NON_STARTUP:
            return CompanyResult(ELIGIBLE, rec.classification, "Not a startup (unverified)" if unverified_seed else "Not a startup",
                                 rec.evidence or rec.verified_by, f, "", e,
                                 f"classified as {rec.classification}; startup limits do not apply", unverified=unverified_seed)
        status, ss, age_text, reason = _startup_test(f, e, min_age, min_emp, today, None if f else stated)
        return CompanyResult(status, "Startup", ss, rec.evidence or rec.verified_by, f, age_text, e, reason)

    # 2a) the source labels the company type explicitly (e.g. IIMJobs "companyType")
    ctype = str(hints.get("company_type") or "").lower()
    cls = label_to_classification(ctype)
    from_ai = hints.get("company_type_source") == "ai"
    if cls and from_ai and startup_language(description):
        cls = ""                                   # the posting calls itself a startup while the AI read "MNC/established": conflict -> verify
    if cls:
        if from_ai:
            return CompanyResult(ELIGIBLE, cls, "Not a startup", "AI-read company type (quote verified): " + str(hints.get("company_type_evidence") or ctype)[:200],
                                 "", "", "", f"the posting states it is a {cls}; startup limits do not apply")
        return CompanyResult(ELIGIBLE, cls, "Not a startup", "Source label: company type " + ctype, "", "", "",
                             f"source labels it {'an MNC' if cls == 'MNC' else 'a ' + cls}; startup limits do not apply")
    # 2) the source itself supplied founded year and/or headcount (or the posting states the company's age)
    if founded and stated and age_bounds(founded, today) is not None:
        b = age_bounds(founded, today)
        if b[1] < stated[0] or b[0] > stated[1]:
            return CompanyResult(VERIFY, guess + " (guess)" if guess else "", "Verification required", "Founding year and stated age disagree",
                                 founded, "", employees, f"founding year {founded} and the stated age {stated[2]} do not match - verify", unknown=True)
    if founded or employees or stated:
        status, ss, age_text, reason = _startup_test(founded, employees, min_age, min_emp, today, stated)
        if status == ELIGIBLE:
            return CompanyResult(ELIGIBLE, "Unclassified (meets startup thresholds)", "Meets startup thresholds regardless of category",
                                 "Source-provided company data" + (" + AI-read stated age (quote verified)" if stated and not founded else ""),
                                 founded, age_text, employees, reason)
        if status == EXCLUDED and startup_language(description):
            return CompanyResult(EXCLUDED, "Startup (self-described)", ss, "Source-provided data + startup wording in description",
                                 founded, age_text, employees, reason)
        return CompanyResult(VERIFY, guess + " (guess)" if guess else "", "Verification required",
                             "Source-provided company data (incomplete)", founded, age_text, employees,
                             "fails/does not prove startup thresholds and startup status is unclear: " + reason, unknown=True)

    # 3) nothing known
    cls = "Startup (self-described)" if startup_language(description) else (guess + " (guess)" if guess else "")
    return CompanyResult(VERIFY, cls, "Verification required", "No evidence", "", "", "",
                         "company classification, age and headcount unknown - add it to the Company Registry tab", unknown=True)
