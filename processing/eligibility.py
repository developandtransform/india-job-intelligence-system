"""The decision engine: applies every hard rule, then scores, then assigns exactly one category.

Order of precedence for the category
------------------------------------
1. Any definite failure                    -> ``Excluded`` (with a reason; the job row is kept for audit)
2. Experience unknown/ambiguous            -> ``Experience Verification Required``
3. Company unknown / startup unproven      -> ``Company Verification Required``
4. Salary range crosses the threshold      -> ``Salary Verification Required``
5. Salary / stipend not disclosed          -> ``Salary Undisclosed``
6. Everything confirmed                    -> ``Paid Internships`` (internships) or ``Strong``/``Possible Matches``

All outstanding issues are listed in ``Verification Flags`` even though only one category is assigned.
A high match score can never override a failed rule.
"""
from __future__ import annotations

import re

import logging

from dataclasses import dataclass
from datetime import date

from config.settings import Settings
from core.models import Job
from core.textutil import fmt_num, parse_num, short_hash
from processing import ai_parse as AP
from processing import categories as C
from processing import company_verification as CV
from processing import experience_filter as xf
from processing import salary_filter as sf
from config.profile import FUNCTIONS
from processing.ai_assist import AIAssistant, AIUsage
from processing.company_verification import CompanyRegistry, evaluate_company
from processing.scoring import FunctionMatch, detect_function, function_evidence, score_job

OUT_OF_SCOPE_REASONS = ("Location restriction", "Irrelevant position", "Other")


@dataclass
class EvalContext:
    settings: Settings
    registry: CompanyRegistry
    today: date
    ai: AIAssistant | None = None
    parser: AP.AIParser | None = None     # v2.2.0: AI-first structured parsing (None = rules-only run)
    usage: AIUsage | None = None          # set in __post_init__: shared with the assistant so counts agree

    def __post_init__(self) -> None:
        if self.usage is None:
            self.usage = self.ai.usage if self.ai is not None else AIUsage()


def _exp_display(j: Job) -> str:
    """What the sheet / e-mail shows. A stored label wins for conflicts and senior titles so that a contradictory pair
    (12+ in the title, 2+ in the text) can never collapse into one misleading number."""
    if j.exp_source.endswith("conflict") or j.exp_source == "title-seniority":
        return j.exp_display
    if j.exp_min == "" and j.exp_max == "":
        return j.exp_display if j.exp_source else ""
    return xf.fmt_requirement(parse_num(j.exp_min), parse_num(j.exp_max), j.exp_max == "")


log = logging.getLogger("eligibility")
AI_FUNCTION_MIN_EVIDENCE = 2      # distinct supporting keywords needed before an AI-suggested function is believed


def _job_key(j: Job) -> str:
    return j.internal_id or f"{j.title}|{j.company}"


def _ruled_out_without_ai(j: Job, ctx: EvalContext, check_experience: bool = True) -> bool:
    """True when the deterministic rules already exclude the job, so an AI answer could not change the outcome."""
    s = ctx.settings
    if j.job_kind == "Other" or j.india_remote == "No":
        return True
    if check_experience:
        res = xf.evaluate_experience(j.title, j.full_description, j.hint_exp_text, j.hint_exp_min, j.hint_exp_max,
                                     s.maximum_experience_years, j.job_kind, getattr(s, "reject_senior_titles", True))
        if res.status == xf.EXCLUDED:
            return True
    comp = sf.resolve_compensation(j.hint_salary, f"{j.title}\n{j.full_description}", j.job_kind == "Internship")
    if j.job_kind == "Internship":
        return sf.evaluate_internship(comp, s.minimum_internship_stipend_inr_monthly,
                                      sf.internship_duration_months(j.full_description)).status == sf.EXCLUDED
    if j.job_kind == "Full-time":
        return sf.evaluate_fulltime(comp, s.minimum_ctc_lpa, s.monthly_ctc_reject_margin).status == sf.EXCLUDED
    return False


def ai_allowed(j: Job, ctx: EvalContext, check_experience: bool = True) -> bool:
    """Gate in front of every AI question: AI only for jobs the rules could not settle, with enough text, and never
    for jobs the rules already exclude. Counts every decision so the statistics are measured, not guessed."""
    u = ctx.usage
    if ctx.ai is None:
        return False
    if _ruled_out_without_ai(j, ctx, check_experience):
        u.ineligible.add(_job_key(j))
        return False
    if len(j.title) + len(j.full_description) < ctx.settings.ai_min_description_chars:
        u.thin_text.add(_job_key(j))
        return False
    u.needed.add(_job_key(j))
    return True


def _extract_experience(j: Job, ctx: EvalContext, parsed: AP.ParsedJob | None = None) -> None:
    limit = ctx.settings.maximum_experience_years
    res = xf.evaluate_experience(j.title, j.full_description, j.hint_exp_text, j.hint_exp_min, j.hint_exp_max, limit, j.job_kind,
                                 getattr(ctx.settings, "reject_senior_titles", True))
    if parsed is not None:
        # AI-first: the model's VERIFIED quote is read by the same deterministic parser (titles are never used for it).
        ev = AP.experience_evidence(parsed)
        ai_res = xf.evaluate_experience("", ev, limit=limit, kind=j.job_kind) if ev else None
        models_disagree = any(parsed.status_of(n) == AP.CONFLICTING for n in ("experience_min", "experience_max", "experience_text"))
        if ai_res is not None and ai_res.status != xf.VERIFY:
            if res.status == xf.VERIFY and not res.source:
                res = ai_res
                res.source = "ai (evidence verified)"
            elif res.status != xf.VERIFY and res.status != ai_res.status:
                res.conflict = True
                res.status = xf.VERIFY
                res.display = f"Conflict: rules read '{res.display or res.text}', AI quote reads '{ai_res.display or ai_res.text}'"[:120]
        if models_disagree and not res.conflict:
            res.conflict, res.status = True, xf.VERIFY
            res.display = "Conflict: the AI models read different experience requirements"
    elif ctx.parser is None and res.status == xf.VERIFY and not res.source and ctx.ai and ai_allowed(j, ctx, check_experience=False):
        quote = ctx.ai.find_experience_quote(j.title, j.full_description, _job_key(j))
        if quote:
            ai_res = xf.evaluate_experience("", quote, limit=limit, kind=j.job_kind)
            if ai_res.status != xf.VERIFY:
                ai_res.source = "gemini (quote verified)"
                res = ai_res
    j.exp_min, j.exp_max = res.min_str, res.max_str
    j.exp_source = res.source + ("-conflict" if res.conflict else "")
    j.exp_display = (res.display or res.text or "")[:120]


def _rederive_experience(j: Job, limit: float) -> tuple[str, str]:
    if not j.exp_source:
        return xf.VERIFY, "no explicit experience requirement found"
    if j.exp_source.endswith("conflict"):
        return xf.VERIFY, "contradictory experience statements (" + (j.exp_display or "see description") + ")"
    if j.exp_source == "title-seniority":
        return xf.EXCLUDED, j.exp_display + ": no experience requirement stated"
    lo, hi = parse_num(j.exp_min), parse_num(j.exp_max)
    return xf.classify_bounds(lo, hi, hi is None, limit)


AI_CONFLICT_BASIS = "AI conflict"


def _extract_comp(j: Job, parsed: AP.ParsedJob | None = None) -> None:
    is_intern = j.job_kind == "Internship"
    text = f"{j.title}\n{j.full_description}"
    comp = sf.resolve_compensation(j.hint_salary, text, is_intern)
    conflict = False
    if parsed is not None:
        sev = AP.salary_evidence(parsed)
        if sev:
            ai_c = sf.resolve_compensation(None, sev, is_intern)
            if comp.disclosure in (sf.NOT_DISCLOSED, sf.UNCLEAR) and not comp.has_amount and ai_c.disclosure in (sf.DISCLOSED, sf.UNPAID):
                comp = ai_c                                   # the rules saw nothing, the AI's verified quote has the pay
            elif comp.disclosure == sf.DISCLOSED and ai_c.disclosure == sf.DISCLOSED and comp.has_amount and ai_c.has_amount \
                    and not (AP._same(comp.min, ai_c.min) and AP._same(comp.max, ai_c.max)):
                conflict = True                                # both read pay, they differ: keep both statements, verify
        if any(parsed.status_of(n) == AP.CONFLICTING for n in ("salary_min", "salary_max", "ctc", "stipend")):
            conflict = True
    j.sal_min = fmt_num(comp.min)
    j.sal_max = fmt_num(comp.max)
    j.sal_currency, j.sal_period, j.sal_basis = comp.currency, comp.period, comp.basis
    j.sal_disclosure = comp.disclosure
    if conflict:
        j.sal_basis = AI_CONFLICT_BASIS


def _comp_from_row(j: Job) -> sf.Compensation:
    return sf.Compensation(parse_num(j.sal_min), parse_num(j.sal_max), j.sal_currency, j.sal_period,
                           j.sal_basis or "Unspecified", j.sal_disclosure or sf.NOT_DISCLOSED)


def _ai_state(j: Job) -> dict:
    a = j.raw.get("ai") if isinstance(j.raw, dict) else None
    return a if isinstance(a, dict) else {}


def _apply_ai_facts(j: Job, parsed: AP.ParsedJob, ctx: EvalContext, flags: list[str]) -> None:
    """Facts other than experience/pay (those are handled in their own extractors). Everything written here is persisted
    in an ordinary column or in Raw Data, so a later run that does not re-ask the model reaches the same classification."""
    mc = ctx.settings.ai_parse_min_confidence
    # ---- location / India eligibility (evidence must be verified; a disagreement is verification, never a silent override)
    f = parsed.get("india_remote_eligible", mc)
    if parsed.status_of("india_remote_eligible") == AP.CONFLICTING:
        if j.india_remote != "No":
            j.india_remote = "Unclear"
    elif f:
        v = str(f.value).lower().strip()
        if v == "yes" and "india" in AP.norm(f.evidence):
            j.india_remote = "Yes" if j.india_remote in ("Unclear", "", "Yes") else "Unclear"      # rules said 'outside India': verify
        elif v == "no":
            j.india_remote = "No" if j.india_remote in ("Unclear", "") else "Unclear"              # rules said OK: contradictory -> verify
    # ---- employment type: a verified, confident statement that the role is not full-time/internship is a rejection reason
    et = parsed.get("employment_type", AP.HIGH_CONFIDENCE)
    if et and str(et.value).lower() in ("part-time", "contract", "freelance") and j.job_kind == "Full-time":
        j.job_kind = "Other"
        j.employment_type = str(et.value)
    elif et and str(et.value).lower() == "internship" and j.job_kind == "Full-time":
        flags.append(f"Employment type: the AI quote reads internship ({et.evidence[:80]}) but the source says full-time - verify")
    elif et and not j.employment_type:
        j.employment_type = str(et.value)
    # ---- company facts used by the (unchanged) startup rule; kept in Raw Data so they persist
    comp: dict = {}                                   # rebuilt from THIS parse: a changed posting must not keep stale company facts
    for src, key, lo, hi in (("company_founded_year", "founded_year", 1800, 2100), ("employee_count", "employees", 1, 5_000_000)):
        cf = parsed.get(src, mc)
        if cf and isinstance(cf.value, (int, float)) and lo <= cf.value <= hi:
            comp[key] = int(cf.value)
    ct = parsed.get("company_type", mc)               # explicit MNC / established wording, quote must name the class itself
    if ct:
        cls = CV.label_to_classification(str(ct.value))
        if cls and CV.label_to_classification(ct.evidence) == cls:
            comp["type"], comp["type_evidence"] = cls, ct.evidence[:200]
    ca = parsed.get("company_age_years", mc)          # explicit age only ("12 years old"); never turned into a founding year
    if ca and isinstance(ca.value, (int, float)) and 0 < ca.value <= 300:
        ev = ca.evidence
        if re.search(r"\b(years?|yrs?)\b", ev, re.I) and not re.search(r"experience|\bexp\b", ev, re.I):
            comp["age_years"] = float(ca.value)
            comp["age_lower_only"] = bool(re.search(r"\b(over|more than|at least|above|exceeding|plus)\b|\d\s*\+", ev, re.I))
            comp["age_evidence"] = ev[:200]
    if comp:
        j.raw["ai_company"] = comp
    else:
        j.raw.pop("ai_company", None)
    # ---- descriptive fields: only fill what is empty (never overwrite)
    for attr, name in (("required_skills", "required_skills"), ("preferred_skills", "preferred_skills"),
                       ("responsibilities", "responsibilities")):
        fr = parsed.get(name, mc)
        if fr and not getattr(j, attr):
            setattr(j, attr, "; ".join(fr.value)[:1500])
    for n in parsed.conflicts():
        if n in AP.CRITICAL and n not in ("experience_min", "experience_max", "experience_text", "salary_min", "salary_max", "ctc",
                                           "stipend", "india_remote_eligible", "company_founded_year", "employee_count"):
            flags.append(f"AI: the models read different values for {n.replace('_', ' ')} - verify")


def evaluate_job(j: Job, ctx: EvalContext) -> None:
    """Fill every derived column of ``j`` and set ``j.category``."""
    s = ctx.settings
    exclusions: list[str] = []
    flags: list[str] = []

    # ---------------- AI-first parse (v2.2.0): read BEFORE any classification
    po = ctx.parser.outcome(j) if ctx.parser is not None else None
    parsed = po.parsed if po is not None and po.state == AP.PARSED else None
    ai_flags: list[str] = []
    if parsed is not None:
        old = _ai_state(j)
        if j.is_new_sighting or old.get("h") != po.key or old.get("s") != "parsed":
            j.dirty = True                                   # a fresh parse is applied exactly once; later runs reuse the stored columns
            _apply_ai_facts(j, parsed, ctx, ai_flags)
            j.raw["ai_flags"] = ai_flags[:3]
    flags.extend(j.raw.get("ai_flags") or [])

    # ---------------- employment type / location / function
    fm: FunctionMatch = detect_function(j.title, j.full_description)
    ctx.usage.seen.add(_job_key(j))
    if fm.strength == "none" and not fm.irrelevant and ctx.ai and ai_allowed(j, ctx):
        label = ctx.ai.suggest_function(j.title, j.full_description, _job_key(j))
        if label:
            # The AI only SUGGESTS. Python checks the posting for that function's own keywords before believing it.
            ev = function_evidence(label, j.title, j.full_description)
            if len(ev) >= AI_FUNCTION_MIN_EVIDENCE:                       # supported: scored exactly like a rule-based description match
                fm = FunctionMatch(label, "description", FUNCTIONS[label][0], False)
                ctx.usage.fn_accepted.add(_job_key(j))
            elif ev:                                                       # one hint only: keep, but lowest score and visibly unverified
                fm = FunctionMatch(f"{label} (unverified)", "generic", False, False)
                flags.append(f"Function unverified: AI suggested {label} but the posting has only one supporting term ({ev[0]}) - check the role")
                ctx.usage.fn_uncertain.add(_job_key(j))
            else:                                                          # nothing in the text supports it: rejected, rules decide
                ctx.usage.fn_rejected.add(_job_key(j))
                log.info("AI function suggestion rejected (no supporting evidence in the posting)")
    j.function = fm.name
    if j.job_kind == "Other":
        exclusions.append("Other: employment type not supported (part-time/contract/freelance)")
    location_unclear = j.india_remote == "Unclear"
    if j.india_remote == "No":
        exclusions.append("Location restriction (outside India)")
    elif location_unclear:
        flags.append("Location: remote role / location with no stated eligibility for candidates in India - verify before applying")
    if fm.strength == "none":
        exclusions.append("Irrelevant position")

    # ---------------- experience
    if j.dirty or j.is_new_sighting and not j.exp_source:
        _extract_experience(j, ctx, parsed)
    exp_status, exp_reason = _rederive_experience(j, s.maximum_experience_years)
    j.exp_status = exp_status
    j.exp_display = _exp_display(j) or j.exp_display
    if exp_status == xf.EXCLUDED:
        exclusions.append(f"Experience above {fmt_num(s.maximum_experience_years)} years ({exp_reason})")
    elif exp_status == xf.VERIFY:
        flags.append("Experience: " + exp_reason)

    # ---------------- compensation
    if j.dirty or (j.is_new_sighting and not j.sal_disclosure):
        _extract_comp(j, parsed)
    comp = _comp_from_row(j)
    comp_status = sf.UNDISCLOSED
    if j.job_kind == "Internship":
        dur = sf.internship_duration_months(j.full_description)
        res = sf.evaluate_internship(comp, s.minimum_internship_stipend_inr_monthly, dur)
        j.stipend_status = res.status
        j.sal_status = ""
        j.stipend_min, j.stipend_max = fmt_num(res.stipend_min and round(res.stipend_min)), fmt_num(res.stipend_max and round(res.stipend_max))
        j.stipend_display = sf.display_range(*(round(x) if x is not None else None for x in (res.stipend_min, res.stipend_max)))
        j.ctc_min_lpa = j.ctc_max_lpa = j.ctc_display = ""
        comp_status, comp_reason = res.status, res.reason
        if res.status == sf.EXCLUDED:
            exclusions.append("Unpaid internship" if res.disclosure == sf.UNPAID else
                              f"Internship stipend below ₹{s.minimum_internship_stipend_inr_monthly:,.0f}/month")
    elif j.job_kind == "Full-time":
        res = sf.evaluate_fulltime(comp, s.minimum_ctc_lpa, s.monthly_ctc_reject_margin)
        j.sal_status = res.status
        j.stipend_status = ""
        j.ctc_min_lpa, j.ctc_max_lpa = fmt_num(res.ctc_min_lpa and round(res.ctc_min_lpa, 2)), fmt_num(res.ctc_max_lpa and round(res.ctc_max_lpa, 2))
        j.ctc_display = sf.display_range(*(round(x, 2) if x is not None else None for x in (res.ctc_min_lpa, res.ctc_max_lpa)))
        j.stipend_min = j.stipend_max = j.stipend_display = ""
        comp_status, comp_reason = res.status, res.reason
        if res.status == sf.EXCLUDED:
            exclusions.append(f"Full-time salary below ₹{fmt_num(s.minimum_ctc_lpa)} LPA" if comp.disclosure != sf.UNPAID else "Unpaid role")
    else:
        comp_reason = ""
    if j.sal_basis == AI_CONFLICT_BASIS and j.job_kind in ("Internship", "Full-time") and comp_status in (sf.ELIGIBLE, sf.EXCLUDED):
        comp_status, comp_reason = sf.VERIFY, "the rules and the AI's quoted text give different pay figures - check the posting"
        if j.job_kind == "Internship":
            j.stipend_status = sf.VERIFY
            exclusions[:] = [x for x in exclusions if not x.startswith(("Internship stipend", "Unpaid internship"))]
        else:
            j.sal_status = sf.VERIFY
            exclusions[:] = [x for x in exclusions if not x.startswith(("Full-time salary", "Unpaid role"))]
    if comp_status in (sf.VERIFY, sf.UNDISCLOSED):
        flags.append(("Stipend: " if j.job_kind == "Internship" else "Salary: ") + comp_reason)

    # ---------------- company
    hint_company = dict(j.hint_company or {})
    ac = j.raw.get("ai_company") or {}                           # AI-read company facts (quote verified); a source's own value wins
    for k in ("founded_year", "employees"):
        if ac.get(k) and not hint_company.get(k):
            hint_company[k] = ac[k]
    if ac.get("type") and not hint_company.get("company_type"):
        hint_company.update(company_type=ac["type"], company_type_source="ai", company_type_evidence=ac.get("type_evidence", ""))
    if ac.get("age_years") and not hint_company.get("age_years"):
        hint_company.update(age_years=ac["age_years"], age_lower_only=ac.get("age_lower_only", False))
    cres = evaluate_company(j.company, j.full_description, hint_company, ctx.registry,
                            s.startup_min_age_years, s.startup_min_employees, ctx.today, s.company_seed_mode)
    j.company_classification = cres.classification
    j.startup_status = cres.startup_status
    j.company_evidence = cres.evidence
    j.company_founded = cres.founded or j.company_founded
    j.company_age = cres.age_text
    j.employee_count = cres.employees_text or j.employee_count
    if cres.status == "Excluded":
        exclusions.append("Ineligible startup (" + cres.reason + ")")
    elif cres.status == "Verification Required":
        flags.append("Company: " + cres.reason)
    if cres.unverified and cres.status == "Eligible":
        flags.append("Company: classification comes from the UNVERIFIED bundled seed - confirm it in the Company Registry tab")

    # ---------------- score (always computed, only ranks)
    sc = score_job(j, fm, ctx.today)
    j.match_score = sc.score
    j.match_explanation = sc.explanation

    # ---------------- category
    if cres.unknown and not exclusions:
        # only companies behind a job that survives every other hard rule are worth a manual look: this keeps the
        # Company Registry limited to employers you could actually apply to (not every rejected posting's employer)
        ctx.registry.note_unknown(j.company, cres.suggestion, str(j.hint_company.get("employees") or "") if j.hint_company else "",
                                  str(j.hint_company.get("founded_year") or "") if j.hint_company else "")
    j.exclusion_reason = "; ".join(exclusions)
    j.verification_flags = "; ".join(flags)
    j.verify_tags = verification_tags(flags)
    if exclusions:
        j.category = C.EXCLUDED
    elif exp_status == xf.VERIFY:
        j.category = C.EXPERIENCE_VERIFY
    elif location_unclear:
        j.category = C.LOCATION_VERIFY
    elif cres.status == "Verification Required":
        j.category = C.COMPANY_VERIFY
    elif comp_status == sf.VERIFY:
        j.category = C.SALARY_VERIFY
    elif comp_status == sf.UNDISCLOSED:
        j.category = C.SALARY_UNDISCLOSED
    elif j.job_kind == "Internship":
        j.category = C.INTERNSHIP
    elif sc.score >= s.strong_match_min_score:
        j.category = C.STRONG
    elif sc.score >= s.possible_match_min_score:
        j.category = C.POSSIBLE
    else:
        j.category = C.EXCLUDED
        j.exclusion_reason = f"Irrelevant position (match score {sc.score} below {s.possible_match_min_score})"
    # ---------------- AI Processing Pending (v2.2.0): never classify a job the AI has not read
    if ctx.parser is not None:
        prior_state = _ai_state(j).get("s")
        if po is not None and po.state == AP.PENDING and (j.is_new_sighting or prior_state == "pending"):
            if exclusions:
                j.ai_deferred = True                         # rules already reject it and AI had no capacity: not stored, retried next run
            else:
                j.category = C.AI_PENDING
                j.exclusion_reason = ""
                j.verification_flags = "; ".join([*flags, "AI: not read by AI yet (" + po.error + "); it will be retried on the next run"])
                j.verify_tags = "AI Processing Pending"
        if po is not None:
            j.raw = {"ai": AP.provenance(po), **{k: v for k, v in j.raw.items() if k != "ai"}}
    j.content_hash = material_hash(j)
    j.dirty = False


def verification_tags(flags: list[str]) -> str:
    """'Experience | Salary | Company': every kind of fact still unverified, so a second problem is never hidden behind the
    one that decided the category."""
    tags: list[str] = []
    for f in flags:
        head = f.split(":", 1)[0].strip()
        tag = "Salary" if head in ("Salary", "Stipend") else ("Function" if head.startswith("Function") else head)
        if tag and tag not in tags:
            tags.append(tag)
    return " | ".join(tags)


def material_hash(j: Job) -> str:
    """Hash of the fields whose change justifies re-sending a job in the email."""
    return short_hash(j.title, j.company, j.category, j.ctc_display, j.stipend_display, j.exp_display,
                      j.apply_url, j.location, j.job_status)


def is_out_of_scope(j: Job) -> bool:
    """True when the job is outside India / not our functions / unsupported type (counted, not stored)."""
    return j.category == C.EXCLUDED and any(r in j.exclusion_reason for r in
                                            ("Location restriction", "Irrelevant position", "Other: employment"))
