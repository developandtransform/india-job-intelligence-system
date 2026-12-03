"""Experience extraction and the universal maximum-experience rule.

The rule (project brief): **no job may require more than MAXIMUM_EXPERIENCE_YEARS (default 3)**, for every
company type, internships included.

* ``min``/``max`` are years. ``max=None`` means *open ended* ("3+ years").
* A range is eligible only when its **upper** bound is ≤ the limit ("0-3" ok, "2-4" excluded, "0-5" excluded).
* Open-ended requirements: "N+" with N greater than the limit is excluded ("4+", "12+"); N at or below the limit
  ("2+", "3+", "minimum 3 years") needs verification because the real upper bound is unknown.
* Evidence is ranked: the source's structured field and the TITLE outrank the description. A title/structured statement
  that is over the limit is not "diluted" by a weaker description phrase ("12+ yrs" in the title and "2+ years of SEO" in
  the text is a 12+ role). Only a genuinely contradictory pair (over-limit vs. within-limit) goes to verification, and
  BOTH statements are preserved in the display text.
* A clearly senior title (Director, VP, Head of ...) with no explicit experience statement is excluded as over-limit
  (source "title-seniority"); with an explicit within-limit statement it is a contradiction -> verification.
* A plain "3 years" (no plus / minimum / range) is treated as exactly 3 and is eligible.
* Nothing found, or contradictory statements -> ``Verification Required``. Job titles such as Junior / Associate /
  Executive never make a job eligible on their own.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from core.textutil import fmt_num

ELIGIBLE = "Eligible"
EXCLUDED = "Excluded"
VERIFY = "Verification Required"

_DASH = r"(?:-|–|—|to|and)"
_NUM = r"(\d{1,2}(?:\.\d)?)"
_YR = r"(?:years?|yrs?\.?|yr\.?|y\b)"
_MON = r"(?:months?|mos?\.?)"

RANGE_RE = re.compile(rf"{_NUM}\s*\+?\s*({_YR}|{_MON})?\s*{_DASH}\s*{_NUM}\s*\+?\s*({_YR}|{_MON})", re.I)
PLUS_RE = re.compile(rf"{_NUM}\s*\+\s*({_YR}|{_MON})", re.I)
MINIMUM_RE = re.compile(rf"(?:minimum|min\.?|at least|atleast|over|more than|greater than|above)\s*(?:of\s*)?{_NUM}\s*({_YR}|{_MON})", re.I)
UPTO_RE = re.compile(rf"(?:up to|upto|maximum|max\.?|not more than|less than|under|within|below)\s*(?:of\s*)?{_NUM}\s*({_YR}|{_MON})", re.I)
SINGLE_RE = re.compile(rf"(?<![\d.\-–+])\b{_NUM}\s*({_YR}|{_MON})\b", re.I)

EXP_CONTEXT_RE = re.compile(r"\b(experience|exp\b|exp\.|experienced|work experience|relevant experience|hands[- ]on|"
                            r"in a similar role|post[- ]qualification|proven track record)", re.I)
DURATION_BEFORE_RE = re.compile(r"(internship|duration|period|tenure|contract|probation|notice|training|programme|program)\W{0,8}(?:of\W{0,3})?$", re.I)
DURATION_AFTER_RE = re.compile(r"\W{0,3}(?:internship|intern\b|contract|duration|training|programme|probation|notice)", re.I)
# a number of years that is *about the company or something else*, not the candidate
NEGATIVE_CONTEXT_RE = re.compile(
    r"\b(we have|we've|we are|our |the company|company has|team has|founded|established|since|legacy|heritage|"
    r"over the (past|last)|in (the|last|past) \d+|for (the )?(past|last)|warranty|guarantee|age of|aged|"
    r"years? old|years? of (age|history|excellence|legacy|operations|presence)|contract(s)? of|bond of|"
    r"service agreement|notice period|probation|tenure|loan|policy|lock[- ]in|trusted by|serving)\b", re.I)

FRESHER_RE = re.compile(
    r"\b(freshers?|fresh graduates?|fresh grads?|recent graduates?|no (prior |previous |relevant |work )?experience"
    r"(?: is)?(?: required| needed| necessary)?|experience (is )?not (required|mandatory|necessary)|"
    r"zero experience)\b", re.I)
# NOTE: titles (Trainee, Junior, Associate, Executive, Intern ...) are never used to infer eligibility.


@dataclass
class ExperienceResult:
    status: str = VERIFY
    min: float | None = None
    max: float | None = None          # None = open ended / unknown
    open_ended: bool = False
    text: str = ""
    source: str = ""                  # structured | description | title | title-seniority | gemini
    reason: str = ""
    conflict: bool = False            # contradictory statements were found (all of them are kept in ``display``)
    display: str = ""                 # human label for the sheet / e-mail: "0-1 yrs", "2+ yrs", "Conflict: 12+ yrs (title) vs ..."

    @property
    def min_str(self) -> str:
        return fmt_num(self.min)

    @property
    def max_str(self) -> str:
        return "" if self.max is None else fmt_num(self.max)


def _unit_is_month(unit: str) -> bool:
    return unit.lower().startswith("mo")


def classify_bounds(lo: float | None, hi: float | None, open_ended: bool, limit: float) -> tuple[str, str]:
    """Apply the limit to a (min, max) pair."""
    if lo is None and hi is None:
        return VERIFY, "no experience requirement found"
    if open_ended:
        if (lo or 0) > limit:
            return EXCLUDED, f"requires {fmt_num(lo)}+ years (limit {fmt_num(limit)})"
        # "2+", "3+": a minimum only - the real requirement may be far higher, so it is never auto-accepted
        return VERIFY, f"open-ended minimum of {fmt_num(lo)}+ years: the upper bound is unknown, check the employer page"
    top = hi if hi is not None else lo
    if top is not None and top > limit:
        return EXCLUDED, f"requires up to {fmt_num(top)} years (limit {fmt_num(limit)})"
    return ELIGIBLE, f"requires {fmt_num(lo)}-{fmt_num(top)} years" if lo != top else f"requires {fmt_num(top)} years"


def fmt_requirement(lo: float | None, hi: float | None, open_ended: bool) -> str:
    """'0-1 yrs', '2+ yrs', '3 yrs', 'Fresher' - one canonical label for a requirement."""
    if lo is None and hi is None:
        return ""
    if open_ended or hi is None:
        return f"{fmt_num(lo)}+ yrs"
    if lo == hi:
        return "Fresher" if hi == 0 else f"{fmt_num(hi)} yrs"
    return f"{fmt_num(lo)}-{fmt_num(hi)} yrs"


# Titles that on their own show a role far above an early-career level. Deliberately narrow: plain "Manager", "Lead",
# "Associate" or "Senior Executive" are NOT here because they do not prove the experience level.
SENIOR_TITLE_RE = re.compile(
    r"\b(director|vice[- ]president|vp|avp|head of\b|(?:marketing|sales|finance|hr|operations|brand|category|product|strategy|credit|business|vertical|regional|zonal|national|country|group)\s+head|chief|c[- ]?suite|cxo|ceo|cfo|coo|cmo|cto|"
    r"president|general manager|senior general manager|principal|partner|managing (director|partner)|"
    r"senior manager|sr\.? manager|associate vice|national (sales )?head|zonal head|regional head|"
    r"vertical head|business head|country (head|manager)|group (head|manager))\b", re.I)


def senior_title(title: str) -> str:
    """The matched senior marker, '' when the title does not clearly show a senior role ('GM Trainee' is not senior)."""
    t = title or ""
    if re.search(r"\b(trainee|intern|internship|fresher)\b", t, re.I):
        return ""
    m = SENIOR_TITLE_RE.search(t)
    return m.group(0) if m else ""


def _candidate_statements(text: str, need_context: bool, allow_months: bool = True) -> list[tuple[float, float | None, bool, str]]:
    """Return (min, max, open_ended, snippet) for every experience statement in ``text``."""
    out: list[tuple[float, float | None, bool, str]] = []
    taken: list[tuple[int, int]] = []

    def overlaps(a: int, b: int) -> bool:
        return any(a < y and x < b for x, y in taken)

    def context_ok(start: int, end: int) -> bool:
        # a duration of an internship / contract / probation / notice period is not an experience requirement
        if DURATION_BEFORE_RE.search(text[max(0, start - 25): start]) or DURATION_AFTER_RE.match(text[end: end + 25]):
            return False
        window = text[max(0, start - 70): end + 70]
        if NEGATIVE_CONTEXT_RE.search(text[max(0, start - 45): start + 5]):
            return False
        return (not need_context) or bool(EXP_CONTEXT_RE.search(window))

    for regex, kind in ((RANGE_RE, "range"), (PLUS_RE, "plus"), (MINIMUM_RE, "min"), (UPTO_RE, "upto"), (SINGLE_RE, "single")):
        for m in regex.finditer(text):
            a, b = m.span()
            if overlaps(a, b) or not context_ok(a, b):
                continue
            if not allow_months and re.search(r"mo", m.group(0), re.I) and re.search(_MON, m.group(0), re.I):
                continue          # a title such as "Intern (3 months)" states a duration, not an experience requirement
            snippet = text[max(0, a - 15): b + 25].replace("\n", " ").strip()
            if kind == "range":
                lo, hi = float(m.group(1)), float(m.group(3))
                unit_lo, unit_hi = m.group(2) or m.group(4), m.group(4)
                lo = round(lo / 12, 2) if _unit_is_month(unit_lo) else lo
                hi = round(hi / 12, 2) if _unit_is_month(unit_hi) else hi
                if lo > hi:
                    continue
                out.append((lo, hi, False, snippet))
            elif kind == "plus":
                v, unit = float(m.group(1)), m.group(2)
                v = round(v / 12, 2) if _unit_is_month(unit) else v
                out.append((v, None, True, snippet))
            elif kind == "min":
                v, unit = float(m.group(1)), m.group(2)
                v = round(v / 12, 2) if _unit_is_month(unit) else v
                out.append((v, None, True, snippet))
            elif kind == "upto":
                v, unit = float(m.group(1)), m.group(2)
                v = round(v / 12, 2) if _unit_is_month(unit) else v
                out.append((0.0, v, False, snippet))
            else:
                v, unit = float(m.group(1)), m.group(2)
                v = round(v / 12, 2) if _unit_is_month(unit) else v
                out.append((v, v, False, snippet))
            taken.append((a, b))
    return out


def parse_structured(text: str | None, lo: float | None, hi: float | None) -> tuple[float | None, float | None, bool, str] | None:
    """Parse a source-provided experience field (e.g. Naukri '0-2 Yrs', IIMJobs min/max numbers)."""
    if lo is not None or hi is not None:
        label = text or f"{fmt_num(lo)}-{fmt_num(hi)} years"
        return (lo if lo is not None else 0.0), hi, hi is None, label
    if not text:
        return None
    stm = _candidate_statements(text, need_context=False)
    if stm:
        l, h, o, snip = stm[0]
        return l, h, o, text.strip()
    if FRESHER_RE.search(text):
        return 0.0, 0.0, False, text.strip()
    return None


def _tier_verdict(statements: list[tuple[float, float | None, bool, str]], limit: float):
    """Combine the statements of ONE evidence tier. Returns (status, lo, hi, open_ended, snippet, reason, label) or None."""
    if not statements:
        return None
    verdicts = [(classify_bounds(lo, hi, oe, limit), (lo, hi, oe, snip)) for lo, hi, oe, snip in statements]
    statuses = {v[0][0] for v in verdicts}
    labels = [fmt_requirement(v[1][0], v[1][1], v[1][2]) for v in verdicts]
    if statuses == {EXCLUDED}:
        (st_, reason), (lo, hi, oe, snip) = max(verdicts, key=lambda v: (v[1][0], v[1][1] or 99))
        return (EXCLUDED, lo, hi, oe, snip, reason, fmt_requirement(lo, hi, oe))
    if statuses == {ELIGIBLE}:
        (st_, reason), (lo, hi, oe, snip) = max(verdicts, key=lambda v: (v[1][1] if v[1][1] is not None else v[1][0]))
        return (ELIGIBLE, lo, hi, oe, snip, reason, fmt_requirement(lo, hi, oe))
    if statuses == {VERIFY}:                       # only open-ended minimums: they stack, the highest minimum is the requirement
        (st_, reason), (lo, hi, oe, snip) = max(verdicts, key=lambda v: v[1][0])
        return (VERIFY, lo, hi, oe, snip, reason, fmt_requirement(lo, hi, oe))
    lo = max(v[1][0] for v in verdicts)             # a mix inside one tier: contradictory
    return (VERIFY, lo, None, False, " | ".join(v[1][3] for v in verdicts[:3])[:200],
            "conflicting experience statements in the same text", " / ".join(dict.fromkeys(labels)))


def evaluate_experience(title: str, description: str, hint_text: str = "", hint_min: float | None = None,
                        hint_max: float | None = None, limit: float = 3.0, kind: str = "",
                        reject_senior_titles: bool = True) -> ExperienceResult:
    """Extract the experience requirement and apply the universal limit.

    Evidence tiers, strongest first: the source's structured field, the job title, the description. See the module
    docstring for how they are combined."""
    tiers: list[tuple[str, tuple]] = []
    st = parse_structured(hint_text, hint_min, hint_max)
    if st:
        lo, hi, open_ended, label = st
        s_, reason = classify_bounds(lo, hi, open_ended, limit)
        tiers.append(("structured", (s_, lo, hi, open_ended, label, reason, fmt_requirement(lo, hi, open_ended))))
    title_stm = _candidate_statements(title or "", need_context=False, allow_months=False)
    tv = _tier_verdict(title_stm, limit)
    if tv is None and FRESHER_RE.search(title or ""):
        tv = (ELIGIBLE, 0.0, 0.0, False, FRESHER_RE.search(title).group(0), "title says fresher", "Fresher")
    if tv:
        tiers.append(("title", tv))
    dv = _tier_verdict(_candidate_statements(description or "", need_context=True), limit)
    if dv is None and FRESHER_RE.search(description or ""):
        m = FRESHER_RE.search(description)
        dv = (ELIGIBLE, 0.0, 0.0, False, m.group(0), "description explicitly welcomes freshers / no experience", "Fresher")
    if dv:
        tiers.append(("description", dv))

    senior = senior_title(title) if reject_senior_titles else ""

    if not tiers:
        if senior:
            return ExperienceResult(EXCLUDED, None, None, False, senior, "title-seniority",
                                    f"title '{senior}' indicates a senior role and no experience requirement is stated",
                                    display=f"Senior title ({senior})")
        return ExperienceResult(VERIFY, None, None, False, "", "", "no explicit experience requirement found", display="Not stated")

    def result_from(name, v, **kw) -> ExperienceResult:
        status, lo, hi, oe, snip, reason, label = v
        return ExperienceResult(status, lo, hi, oe, snip, name, reason, display=label, **kw)

    strong = [(n, v) for n, v in tiers if n in ("structured", "title")]
    over = [(n, v) for n, v in strong if v[0] == EXCLUDED]
    within = [(n, v) for n, v in tiers if v[0] == ELIGIBLE]
    if senior and within:                      # "Director" with "0-2 years": contradictory
        n, v = within[0]
        lab = f"Conflict: {v[6]} ({n}) vs senior title ({senior})"
        return ExperienceResult(VERIFY, v[1], None, False, f"{v[4]} | {senior}"[:200], n, "senior title contradicts the stated experience",
                                conflict=True, display=lab)
    if over:
        if within:                             # over-limit title/structured vs within-limit elsewhere: contradictory
            a, b = over[0], within[0]
            lab = f"Conflict: {a[1][6]} ({a[0]}) vs {b[1][6]} ({b[0]})"
            return ExperienceResult(VERIFY, max(a[1][1] or 0, b[1][1] or 0), None, False, f"{a[1][4]} | {b[1][4]}"[:200], a[0],
                                    "contradictory experience statements (one over the limit, one within it)", conflict=True, display=lab)
        n, v = over[0]
        return result_from(n, v)               # the over-limit title/structured statement stands; weaker open-ended text cannot dilute it
    # nothing over the limit in the strong tiers
    if len(tiers) == 1:
        n, v = tiers[0]
        return result_from(n, v, conflict=v[0] == VERIFY and "conflicting" in v[5])
    statuses = {v[0] for _, v in tiers}
    if statuses == {ELIGIBLE}:
        n, v = max(tiers, key=lambda t: (t[1][2] if t[1][2] is not None else t[1][1]))
        return result_from(n, v)
    if statuses == {EXCLUDED}:                 # only the description is over the limit and nothing else disagrees
        n, v = tiers[0]
        return result_from(n, v)
    # mixed statuses with no over-limit title/structured evidence: do not guess, keep everything
    parts = [f"{v[6]} ({n})" for n, v in tiers if v[6]]
    lab = "Conflict: " + " vs ".join(dict.fromkeys(parts))
    lo = max((v[1] or 0) for _, v in tiers)
    return ExperienceResult(VERIFY, lo, None, False, " | ".join(v[4] for _, v in tiers)[:200], tiers[0][0],
                            "conflicting or partly open-ended experience statements", conflict=True, display=lab)
