"""AI-first structured job parsing (v2.2.0).

Every fetched job is read by an AI model BEFORE it is classified. The model's answer is never trusted blindly:

* every extracted field must carry ``confidence``, a VERBATIM ``evidence`` quote and a ``status``;
* the quote is checked against the job text (title, company, location, description, source metadata). A value whose
  evidence is not found in the text is marked ``unsupported`` and ignored (that is how hallucinations are caught);
* decisions are then taken by the existing deterministic rule code *applied to the verified quote* - the model never
  supplies the numbers that decide eligibility (so "₹40,000 per month" is never silently turned into an annual CTC);
* when the extraction is uncertain or two statements conflict, a second, different free model is asked
  (cross-model verification); if the two disagree the field becomes ``conflicting`` and the job goes to verification;
* results are cached by a hash of the normalised job text (a changed description is a cache miss);
* if no free capacity is left the job stays ``AI Processing Pending`` and is retried on the next run.

Nothing here can weaken an eligibility rule: a parsed value can only fill what the rules could not read, add a conflict,
or add a rejection that has verified evidence.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from core.models import MAX_DESC_CHARS, Job
from core.textutil import short_hash
from integrations.ai_providers import AIError
from integrations.ai_router import AIRouter
from processing import experience_filter as xf
from processing import salary_filter as sf
from processing.ai_cache import AICache, cache_key

log = logging.getLogger("ai")

PARSE_VERSION = "p1"
EXTRACTED, NOT_STATED, CONFLICTING, UNSUPPORTED, LOW_CONFIDENCE = (
    "extracted", "not_stated", "conflicting", "unsupported", "low_confidence")
PARSED, PENDING = "parsed", "pending"

# name -> (kind, description given to the model)
FIELD_SPEC: dict[str, tuple[str, str]] = {
    "title": ("str", "job title as written"),
    "company": ("str", "hiring company"),
    "experience_min": ("num", "minimum years of work experience the CANDIDATE needs (number). Never infer it from the job title"),
    "experience_max": ("num", "maximum years of experience, if a range or cap is stated (number)"),
    "experience_text": ("str", "the experience requirement as stated, e.g. '2-4 years'"),
    "salary_min": ("num", "minimum pay amount exactly as stated (number, in the stated unit)"),
    "salary_max": ("num", "maximum pay amount exactly as stated (number, in the stated unit)"),
    "salary_currency": ("str", "currency code such as INR, USD"),
    "salary_period": ("str", "one of: year, month, week, day, hour, unspecified - exactly as the text states it"),
    "ctc": ("str", "total CTC statement, only if the text states a CTC"),
    "fixed_pay": ("str", "fixed / base salary statement"),
    "variable_pay": ("str", "variable pay / incentive statement"),
    "bonus": ("str", "bonus statement"),
    "stipend": ("str", "internship stipend statement"),
    "employment_type": ("str", "one of: full-time, internship, part-time, contract, freelance, unspecified"),
    "location": ("str", "job location(s)"),
    "work_mode": ("str", "one of: remote, hybrid, on-site, unspecified"),
    "india_remote_eligible": ("str", "for remote/hybrid roles: yes / no / unclear - can candidates located in India apply?"),
    "qualifications": ("list", "required qualifications / education"),
    "required_skills": ("list", "required skills"),
    "preferred_skills": ("list", "preferred / nice-to-have skills"),
    "responsibilities": ("list", "key responsibilities"),
    "company_type": ("str", "startup / MNC / large company / agency etc., only if the text says so"),
    "company_founded_year": ("num", "year the company was founded, only if stated"),
    "company_age_years": ("num", "company age in years, only if stated"),
    "employee_count": ("num", "number of employees, only if stated"),
}
NUMERIC = {k for k, (t, _) in FIELD_SPEC.items() if t == "num"}
LISTS = {k for k, (t, _) in FIELD_SPEC.items() if t == "list"}
# fields whose uncertainty justifies a second opinion
CRITICAL = ("experience_min", "experience_max", "experience_text", "salary_min", "salary_max", "ctc", "stipend",
            "employment_type", "location", "india_remote_eligible", "company_founded_year", "employee_count", "company_type", "company_age_years")
HIGH_CONFIDENCE = 0.75


@dataclass
class FieldResult:
    value: Any = None
    confidence: float = 0.0
    evidence: str = ""
    status: str = NOT_STATED
    alt: Any = None                      # the other model's value when two models disagree
    models: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = {"v": self.value, "c": round(self.confidence, 2), "e": self.evidence[:400], "s": self.status}
        if self.alt is not None:
            d["alt"] = self.alt
        if self.models:
            d["m"] = self.models
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "FieldResult":
        return cls(d.get("v"), float(d.get("c") or 0), str(d.get("e") or ""), str(d.get("s") or NOT_STATED), d.get("alt"),
                   list(d.get("m") or []))


@dataclass
class ParsedJob:
    fields: dict[str, FieldResult] = field(default_factory=dict)
    models: list[str] = field(default_factory=list)          # "provider/model" that contributed
    parsed_at: str = ""
    verified_by_second_model: bool = False
    notes: list[str] = field(default_factory=list)

    def get(self, name: str, min_conf: float = 0.0) -> FieldResult | None:
        """A field that may be USED: extracted, evidence verified, confidence high enough."""
        f = self.fields.get(name)
        return f if f and f.status == EXTRACTED and f.confidence >= min_conf and f.value not in (None, "", []) else None

    def status_of(self, name: str) -> str:
        f = self.fields.get(name)
        return f.status if f else NOT_STATED

    def conflicts(self) -> list[str]:
        return [n for n, f in self.fields.items() if f.status == CONFLICTING]

    def to_dict(self) -> dict:
        return {"f": {n: f.to_dict() for n, f in self.fields.items() if f.status != NOT_STATED or f.value not in (None, "", [])},
                "m": self.models, "t": self.parsed_at, "v2": self.verified_by_second_model, "n": self.notes[:6]}

    @classmethod
    def from_dict(cls, d: dict) -> "ParsedJob":
        return cls({n: FieldResult.from_dict(x) for n, x in (d.get("f") or {}).items()}, list(d.get("m") or []),
                   str(d.get("t") or ""), bool(d.get("v2")), list(d.get("n") or []))


@dataclass
class ParseOutcome:
    state: str                                  # parsed | pending
    parsed: ParsedJob | None = None
    key: str = ""
    error: str = ""                             # why it is pending (never contains a key)
    attempts: list[dict] = field(default_factory=list)      # [{provider, model, at, ok, error}]
    from_cache: bool = False


@dataclass
class ParseStats:
    jobs: int = 0
    parsed_now: int = 0
    jobs_attempted: int = 0
    cache_hits: int = 0
    pending: int = 0
    pending_by_reason: dict[str, int] = field(default_factory=dict)
    second_opinions: int = 0
    second_opinion_agreed: int = 0
    conflicts: int = 0
    unsupported_fields: int = 0
    low_confidence_fields: int = 0
    malformed: int = 0
    deferred_not_stored: int = 0               # pending AND already rejected by the rules: not stored, retried next run
    backfilled: int = 0
    by_model: dict[str, int] = field(default_factory=dict)
    errors: dict[str, int] = field(default_factory=dict)

    def line(self) -> str:
        models = ", ".join(f"{m}={n}" for m, n in sorted(self.by_model.items())) or "none"
        errs = ", ".join(f"{k}={v}" for k, v in sorted(self.errors.items())) or "none"
        reasons = ", ".join(f"{k}={v}" for k, v in sorted(self.pending_by_reason.items())) or "none"
        return (f"ai_parse_jobs={self.jobs}; job_cap_units_used={self.jobs_attempted}; parsed_now={self.parsed_now}; parse_cache_hits={self.cache_hits}; "
                f"pending={self.pending} ({reasons}); deferred_not_stored={self.deferred_not_stored}; backfilled={self.backfilled}; "
                f"second_opinions={self.second_opinions}; second_opinion_agreed={self.second_opinion_agreed}; "
                f"conflicting_fields={self.conflicts}; unsupported_fields={self.unsupported_fields}; "
                f"low_confidence_fields={self.low_confidence_fields}; malformed_replies={self.malformed}; "
                f"parsed_by_model[{models}]; errors[{errs}]")


# ----------------------------------------------------------------------------------------------- text helpers
_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
_QUOTES = {ord(c): "'" for c in "‘’‚′`´"} | {ord(c): '"' for c in "“”„″"}


def norm(s: Any) -> str:
    t = str(s if s is not None else "").translate(_DASHES).translate(_QUOTES).replace(" ", " ")
    t = t.replace("Rs.", "rs").replace("Rs ", "rs ")
    return re.sub(r"\s+", " ", t).strip().lower()


def hint_text(j: Job) -> str:
    """Source metadata the model may quote from (structured salary / experience / company hints)."""
    parts: list[str] = []
    if j.hint_salary:
        parts.append("Source salary field: " + json.dumps({k: v for k, v in j.hint_salary.items() if v not in (None, "")}, default=str))
    if j.hint_exp_text or j.hint_exp_min is not None or j.hint_exp_max is not None:
        parts.append(f"Source experience field: {j.hint_exp_text} {j.hint_exp_min if j.hint_exp_min is not None else ''} "
                     f"{j.hint_exp_max if j.hint_exp_max is not None else ''}".strip())
    if j.hint_company:
        parts.append("Source company field: " + json.dumps({k: v for k, v in j.hint_company.items() if v not in (None, "")}, default=str))
    if j.hint_country:
        parts.append(f"Source search scope country: {j.hint_country}")
    if j.hint_remote is not None:
        parts.append(f"Source remote flag: {j.hint_remote}")
    if j.source:
        parts.append(f"Source: {j.source}")
    return "\n".join(parts)


def source_text(j: Job, max_chars: int = 7000) -> str:
    desc = (j.full_description or j.description or "")[:max_chars]
    return "\n".join(x for x in (f"Job title: {j.title}", f"Company: {j.company}", f"Location: {j.location}",
                                 f"Employment type (source): {j.job_kind or j.employment_type}", hint_text(j),
                                 "Job description:\n" + desc) if x)


def parse_key(j: Job) -> str:
    """Cache key: normalised title, company, location and the first MAX_DESC_CHARS of the description - exactly what is
    still available after a round trip through the sheet. A changed description = a different key = re-parse."""
    desc = norm((j.full_description or j.description or "")[:MAX_DESC_CHARS])
    return cache_key("jobparse-" + PARSE_VERSION, norm(j.title), norm(j.company), norm(j.location), desc)


def build_prompt(j: Job, max_chars: int = 7000) -> str:
    spec = "\n".join(f'  "{k}": {t} - {d}' for k, (t, d) in FIELD_SPEC.items())
    return (
        "You are a careful data extractor. Read ONE job posting and extract the fields below.\n"
        "RULES:\n"
        "1. Use ONLY the posting text below. Never guess. If a fact is not stated, use status \"not_stated\" and value null.\n"
        "2. Never infer experience from the job title (Junior/Senior/Associate/Executive say nothing about years).\n"
        "3. Do not convert monthly pay to annual (or the reverse) and do not invent a CTC; report the amount and period exactly as written.\n"
        "4. If the posting contradicts itself, set status \"conflicting\" and put BOTH quotes in evidence separated by ' || '.\n"
        "5. Every field you fill needs \"evidence\": a quote copied EXACTLY, character for character, from the posting.\n"
        "6. \"confidence\" is a number from 0 to 1 for how sure you are.\n"
        "Reply with ONE JSON object only: {\"fields\": {\"<field>\": {\"value\": ..., \"confidence\": 0.0, \"evidence\": \"...\", "
        "\"status\": \"found|not_stated|conflicting\"}, ...}} for these fields (value type - meaning):\n" + spec +
        "\n\nPOSTING:\n" + source_text(j, max_chars))


# ----------------------------------------------------------------------------------------------- validation
def _to_num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        m = re.search(r"-?\d+(?:[.,]\d+)*", v.replace(",", ""))
        if m:
            try:
                return float(m.group(0))
            except ValueError:
                return None
    return None


def _verified_evidence(evidence: Any, haystack: str) -> list[str]:
    """The parts of ``evidence`` (split on ' || ' or newlines) that really occur in the posting."""
    if isinstance(evidence, list):
        evidence = " || ".join(str(x) for x in evidence)
    out = []
    for part in re.split(r"\s*\|\|\s*|\n+", str(evidence or "")):
        p = part.strip().strip("\"' ")
        if len(p) >= 2 and norm(p) in haystack:
            out.append(p)
    return out


def _number_supported(name: str, value: float, evidence: str) -> bool:
    """For numbers that decide eligibility: the number itself must appear in the quote (no invented figures)."""
    nums = {float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", evidence)}
    return any(abs(n - value) < 1e-9 for n in nums)


def validate_fields(data: dict, source: str, min_conf: float, stats: ParseStats | None = None) -> dict[str, FieldResult]:
    """Turn a raw model answer into checked FieldResults. Unknown fields are ignored; nothing here raises."""
    raw = data.get("fields") if isinstance(data.get("fields"), dict) else data
    hay = norm(source)
    out: dict[str, FieldResult] = {}
    for name, (kind, _) in FIELD_SPEC.items():
        r = raw.get(name) if isinstance(raw, dict) else None
        if not isinstance(r, dict):
            out[name] = FieldResult()
            continue
        status = str(r.get("status") or "").lower().strip()
        value = r.get("value")
        try:
            conf = max(0.0, min(1.0, float(r.get("confidence"))))
        except (TypeError, ValueError):
            conf = 0.0
        if status not in ("found", "conflicting") or value in (None, "", [], {}):
            if status == "conflicting" and r.get("evidence"):
                pass
            else:
                out[name] = FieldResult(status=NOT_STATED)
                continue
        ev = _verified_evidence(r.get("evidence"), hay)
        if not ev:
            out[name] = FieldResult(value=value, confidence=conf, status=UNSUPPORTED)
            if stats:
                stats.unsupported_fields += 1
            continue
        if kind == "num":
            num = _to_num(value)
            if num is None and status != "conflicting":
                out[name] = FieldResult(status=NOT_STATED)
                continue
            value = num
            if name in ("experience_min", "experience_max", "salary_min", "salary_max", "company_founded_year", "company_age_years",
                        "employee_count") and num is not None and not _number_supported(name, num, " ".join(ev)):
                # the figure is not in the quote - allowed only for scaled amounts such as "12 LPA" -> 1200000 (checked later by the rule parsers)
                if name not in ("salary_min", "salary_max"):
                    out[name] = FieldResult(value=value, confidence=conf, status=UNSUPPORTED)
                    if stats:
                        stats.unsupported_fields += 1
                    continue
        elif kind == "list":
            value = [str(x).strip() for x in value] if isinstance(value, list) else [str(value).strip()]
            value = [x for x in value if x][:15]
        else:
            value = str(value).strip()[:300]
        st = CONFLICTING if status == "conflicting" else EXTRACTED
        if st == EXTRACTED and conf < min_conf:
            st = LOW_CONFIDENCE
            if stats:
                stats.low_confidence_fields += 1
        out[name] = FieldResult(value, conf, " || ".join(ev)[:400], st)
        if st == CONFLICTING and stats:
            stats.conflicts += 1
    return out


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, list) or isinstance(b, list):
        sa, sb = {norm(x) for x in (a or [])}, {norm(x) for x in (b or [])}
        return bool(sa & sb) or not (sa or sb)
    na, nb = _to_num(a), _to_num(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and na is not None and nb is not None:
        return abs(na - nb) <= 0.01 * max(1.0, abs(na))
    x, y = norm(a), norm(b)
    return x == y or (len(x) > 3 and len(y) > 3 and (x in y or y in x))


def reconcile(a: ParsedJob, b: ParsedJob) -> ParsedJob:
    """Merge two models' answers. Agreement raises confidence; a real disagreement becomes ``conflicting`` (both kept)."""
    out = ParsedJob(models=[*a.models, *[m for m in b.models if m not in a.models]], parsed_at=a.parsed_at,
                    verified_by_second_model=True, notes=list(a.notes))
    for name in FIELD_SPEC:
        fa, fb = a.fields.get(name, FieldResult()), b.fields.get(name, FieldResult())
        ua = fa.status in (EXTRACTED, LOW_CONFIDENCE, CONFLICTING)
        ub = fb.status in (EXTRACTED, LOW_CONFIDENCE, CONFLICTING)
        if ua and ub:
            if CONFLICTING in (fa.status, fb.status) or not _same(fa.value, fb.value):
                if name in LISTS:                        # skills / responsibilities: differing wording is not a conflict
                    out.fields[name] = fa
                    continue
                out.fields[name] = FieldResult(fa.value, min(fa.confidence, fb.confidence), fa.evidence, CONFLICTING, fb.value,
                                               [*a.models, *b.models])
                out.notes.append(f"models disagree on {name}")
            else:
                best = fa if fa.confidence >= fb.confidence else fb
                st = EXTRACTED if max(fa.confidence, fb.confidence) >= HIGH_CONFIDENCE or best.status == EXTRACTED else best.status
                out.fields[name] = FieldResult(best.value, max(fa.confidence, fb.confidence), best.evidence, st, None, [*a.models, *b.models])
        elif ua or ub:
            only = fa if ua else fb
            out.fields[name] = FieldResult(only.value, only.confidence, only.evidence, only.status, only.alt, list(only.models))
        else:
            out.fields[name] = fa if fa.status != NOT_STATED else fb
    return out


# ----------------------------------------------------------------------------------------------- evidence -> rules
def experience_evidence(p: ParsedJob) -> str:
    for n in ("experience_text", "experience_min", "experience_max"):
        f = p.get(n, 0.0)
        if f and f.evidence:
            return f.evidence
    return ""


def salary_evidence(p: ParsedJob) -> str:
    seen: list[str] = []
    for n in ("ctc", "salary_min", "salary_max", "stipend", "fixed_pay"):
        f = p.get(n, 0.0)
        if f and f.evidence and f.evidence not in seen:
            seen.append(f.evidence)
    return " ; ".join(seen)


def rule_disagreement(j: Job, p: ParsedJob, limit: float) -> list[str]:
    """Where the deterministic rules and the AI's verified quote clearly disagree (both sides definite)."""
    out: list[str] = []
    ev = experience_evidence(p)
    if ev:
        ai = xf.evaluate_experience("", ev, limit=limit, kind=j.job_kind)
        rule = xf.evaluate_experience("", j.full_description or j.description, j.hint_exp_text, j.hint_exp_min, j.hint_exp_max, limit, j.job_kind)
        if ai.status != xf.VERIFY and rule.status != xf.VERIFY and ai.status != rule.status:
            out.append("experience")
    sev = salary_evidence(p)
    if sev:
        intern = j.job_kind == "Internship"
        ai_c = sf.resolve_compensation(None, sev, intern)
        r_c = sf.resolve_compensation(j.hint_salary, f"{j.title}\n{j.full_description or j.description}", intern)
        if ai_c.disclosure == sf.DISCLOSED and r_c.disclosure == sf.DISCLOSED and ai_c.has_amount and r_c.has_amount:
            if not (_same(ai_c.min, r_c.min) and _same(ai_c.max, r_c.max)):
                out.append("salary")
    return out


def uncertain_reasons(j: Job, p: ParsedJob, limit: float) -> list[str]:
    why: list[str] = []
    for n in CRITICAL:
        f = p.fields.get(n)
        if f is None:
            continue
        if f.status in (CONFLICTING, UNSUPPORTED):
            why.append(f"{n}:{f.status}")
        elif f.status == LOW_CONFIDENCE or (f.status == EXTRACTED and f.confidence < HIGH_CONFIDENCE):
            why.append(f"{n}:low_confidence")
    why += [f"{x}:rule_disagreement" for x in rule_disagreement(j, p, limit)]
    return why


# ----------------------------------------------------------------------------------------------- the parser
class AIParser:
    """Managed queue: cache -> (capacity check) -> one free model chosen to spread load -> validation -> optional second model."""

    def __init__(self, router: AIRouter, cache: AICache, settings: Any, clock: Callable[[], float] = time.monotonic,
                 now: Callable[[], str] | None = None) -> None:
        self.router, self.cache, self.s = router, cache, settings
        self.stats = ParseStats()
        self.outcomes: dict[str, ParseOutcome] = {}          # by job id (this run)
        self._clock = clock
        self._now = now or (lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
        self._deadline = float("inf")
        self.calls = 0                  # successful model replies (informational; includes second opinions)
        self.jobs_attempted = 0         # v2.2.1: job-cap units used - ONE per job sent to the models, whatever happens next
        self.verify_calls = 0

    @property
    def min_conf(self) -> float:
        return float(self.s.ai_parse_min_confidence)

    def outcome(self, j: Job) -> ParseOutcome | None:
        return self.outcomes.get(j.internal_id or f"{j.title}|{j.company}")

    # ---- one provider call with attempt tracking
    def _call(self, j: Job, exclude: tuple[str, ...], attempts: list[dict]) -> tuple[ParsedJob, str]:
        prompt = build_prompt(j, self.s.ai_parse_max_chars)
        src = source_text(j, self.s.ai_parse_max_chars)

        def ok(d: dict) -> bool:
            if not isinstance(d, dict):
                return False
            return isinstance(d.get("fields"), dict) or any(k in FIELD_SPEC for k in d)
        try:
            data, prov = self.router.complete_json(prompt, ok, spread=True, exclude=exclude)
        except AIError as err:
            attempts.append({"provider": err.provider, "at": self._now(), "ok": False, "error": f"{err.kind}"})
            self.stats.errors[err.kind] = self.stats.errors.get(err.kind, 0) + 1
            if err.kind == "malformed":
                self.stats.malformed += 1
            raise
        model = next((s.provider.model for s in self.router.states if s.provider.name == prov), "")
        label = f"{prov}/{model}"
        attempts.append({"provider": prov, "model": model, "at": self._now(), "ok": True})
        self.calls += 1
        fields = validate_fields(data, src, self.min_conf, self.stats)
        for f in fields.values():
            f.models = [label] if f.status != NOT_STATED else []
        self.stats.by_model[label] = self.stats.by_model.get(label, 0) + 1
        return ParsedJob(fields, [label], self._now()), prov

    def _pending(self, j: Job, key: str, reason: str, attempts: list[dict], error: str = "") -> ParseOutcome:
        self.stats.pending += 1
        self.stats.pending_by_reason[reason] = self.stats.pending_by_reason.get(reason, 0) + 1
        out = ParseOutcome(PENDING, None, key, error or reason, attempts)
        self.outcomes[j.internal_id or f"{j.title}|{j.company}"] = out
        return out

    def parse_one(self, j: Job, limit: float, allow_second: bool = True) -> ParseOutcome:
        key = parse_key(j)
        jid = j.internal_id or f"{j.title}|{j.company}"
        self.stats.jobs += 1
        hit, val = self.cache.get(key)
        if hit and isinstance(val, dict):
            try:
                out = ParseOutcome(PARSED, ParsedJob.from_dict(val), key, "", [], True)
                self.stats.cache_hits += 1
                self.outcomes[jid] = out
                return out
            except Exception:  # noqa: BLE001 - a damaged cache row is just a miss
                pass
        attempts: list[dict] = []
        if self._clock() >= self._deadline:
            return self._pending(j, key, "time budget used up", attempts)
        if self.s.ai_parse_max_jobs_per_run and self.jobs_attempted >= self.s.ai_parse_max_jobs_per_run:
            return self._pending(j, key, "per-run job cap reached", attempts)
        if not self.router.can_serve():
            return self._pending(j, key, "no free capacity (quota/rate limit/provider down)", attempts)
        self.jobs_attempted += 1                    # one unit per job: a failed first attempt or a second opinion costs no further unit
        self.stats.jobs_attempted += 1
        try:
            parsed, first = self._call(j, (), attempts)
        except AIError as err:
            return self._pending(j, key, "all providers failed", attempts, f"{err.kind}")
        why = uncertain_reasons(j, parsed, limit)
        if why and allow_second and self.s.ai_parse_verify_max_per_run and self.verify_calls < self.s.ai_parse_verify_max_per_run \
                and self.router.can_serve((first,)):
            self.verify_calls += 1
            self.stats.second_opinions += 1
            try:
                second, _ = self._call(j, (first,), attempts)
                before = len(parsed.conflicts())
                parsed = reconcile(parsed, second)
                if len(parsed.conflicts()) == before and not [w for w in uncertain_reasons(j, parsed, limit) if "conflict" in w]:
                    self.stats.second_opinion_agreed += 1
                self.stats.conflicts += max(0, len(parsed.conflicts()) - before)
            except AIError:
                parsed.notes.append("second model unavailable: " + ", ".join(why[:3]))
        parsed.notes = [*parsed.notes, *[f"uncertain: {w}" for w in why[:4]]][:6]
        self.cache.put(key, "jobparse", parsed.to_dict())
        self.stats.parsed_now += 1
        out = ParseOutcome(PARSED, parsed, key, "", attempts)
        self.outcomes[jid] = out
        return out

    def begin(self) -> None:
        """Start the run's time budget (shared by every queue handed to ``process``)."""
        budget = float(self.s.ai_parse_time_budget_seconds)
        self._deadline = self._clock() + budget if budget else float("inf")

    def process(self, jobs: list[Job], limit: float) -> None:
        """Parse a queue in the given order (callers put the most valuable jobs first)."""
        for j in jobs:
            self.parse_one(j, limit)


def provenance(o: ParseOutcome | None) -> dict:
    """Compact record kept in the job's Raw Data column (first key, so size limits never cut it)."""
    if o is None:
        return {}
    last = o.attempts[-1] if o.attempts else {}
    return {"s": o.state, "m": "+".join(o.parsed.models) if o.parsed else (last.get("provider", "")), "t": (o.parsed.parsed_at if o.parsed else last.get("at", "")),
            "h": o.key, "n": len(o.attempts), "e": (o.error or "")[:60], "v2": bool(o.parsed and o.parsed.verified_by_second_model)}
