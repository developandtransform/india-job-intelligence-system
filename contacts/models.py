"""Contact record, stable ids and the designation ranking used to pick a job's primary contact."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from core.textutil import company_keys, norm_text, short_hash
from integrations import sheet_schema as S

VERIFIED, UNVERIFIED, NOT_FOUND = "Verified", "Unverified", "Not Found"
HIGH, MEDIUM, LOW = "High", "Medium", "Low"

# (rank, label, regex) - lower rank = more relevant. Order is the user's priority list.
DESIGNATION_RANKS: list[tuple[int, str, re.Pattern]] = [
    (1, "Head of Talent Acquisition", re.compile(r"\b(head|vp|vice president|director|chief)\b.{0,25}\b(talent|recruit|hiring|people acquisition)", re.I)),
    (2, "Head of Human Resources", re.compile(r"\b(head|vp|vice president|director|chief|chro)\b.{0,25}\b(hr|human resources?|people|human capital)\b|\bchro\b|\bchief people officer\b", re.I)),
    (3, "Talent Acquisition Manager", re.compile(r"\b(talent acquisition|talent)\b.{0,15}\b(manager|partner|specialist|lead)\b", re.I)),
    (4, "HR Manager", re.compile(r"\b(hr|human resources?|people)\b.{0,20}\b(manager|business partner|hrbp|generalist|executive)\b|\bhrbp\b", re.I)),
    (5, "Recruitment Manager", re.compile(r"\brecruit(ment|ing|er)\b.{0,15}\b(manager|head)\b|\b(manager|head)\b.{0,15}\brecruit", re.I)),
    (6, "Hiring Manager", re.compile(r"\bhiring manager\b|\bcampus (hiring|recruit)", re.I)),
    (7, "Recruitment Lead", re.compile(r"\brecruit(ment|ing|er)\b|\btalent acquisition\b|\bsourcing\b", re.I)),
    (8, "Founder or Director", re.compile(r"\b(co-?founder|founder|ceo|managing director|director|owner|proprietor|partner)\b", re.I)),
]
ROLE_MAILBOX = "Role mailbox"
HR_WORDS = re.compile(r"\b(hr|human resources?|recruit\w*|talent|people|hiring|careers?|campus)\b", re.I)


def company_id(name: str) -> str:
    keys = company_keys(name)
    return "CO-" + short_hash(keys[0] if keys else norm_text(name), length=10)


def person_key(company: str, name: str, linkedin: str = "", email: str = "") -> str:
    """Identity of a person inside one company: LinkedIn slug, else e-mail, else normalised name."""
    m = re.search(r"linkedin\.com/in/([^/?#]+)", linkedin or "", re.I)
    if m:
        return "li:" + m.group(1).lower().rstrip("/")
    if email:
        return "em:" + email.strip().lower()
    return "nm:" + norm_text(name)


def contact_id(company: str, name: str, linkedin: str = "", email: str = "") -> str:
    return "DM-" + short_hash(company_id(company), person_key(company, name, linkedin, email), length=12)


def designation_rank(designation: str) -> int:
    for rank, _, rx in DESIGNATION_RANKS:
        if rx.search(designation or ""):
            return rank
    return 9 if designation else 10


def department_of(designation: str) -> str:
    d = (designation or "").lower()
    if re.search(r"talent acq|talent|sourcing", d):
        return "Talent Acquisition"
    if re.search(r"recruit|campus|hiring", d):
        return "Recruitment"
    if re.search(r"\bhr\b|human|people", d):
        return "Human Resources"
    if re.search(r"founder|ceo|director|owner|partner|managing", d):
        return "Leadership"
    return ""


@dataclass
class Contact:
    company_name: str
    person_name: str = ""
    designation: str = ""
    department: str = ""
    email: str = ""
    phone: str = ""
    linkedin: str = ""
    email_source: str = ""
    phone_source: str = ""
    linkedin_source: str = ""
    email_verification: str = NOT_FOUND
    phone_verification: str = NOT_FOUND
    confidence: str = LOW
    last_researched: str = ""
    website: str = ""
    contact_type: str = "Person"          # Person | Role mailbox
    job_ids: list[str] = field(default_factory=list)
    extra: dict[str, str] = field(default_factory=dict)   # custom columns of an existing sheet row (preserved)
    stored_id: str = ""                                  # the id already written in the sheet wins (a row you edited keeps its id)

    @property
    def company_id(self) -> str:
        return company_id(self.company_name)

    @property
    def record_id(self) -> str:
        return self.stored_id or contact_id(self.company_name, self.person_name or self.email, self.linkedin, self.email if self.contact_type != "Person" else "")

    def to_row(self) -> dict[str, str]:
        return {"Contact Record ID": self.record_id, "Company Name": self.company_name, "Company ID": self.company_id,
                "Associated Job IDs": "\n".join(dict.fromkeys(self.job_ids)), "Person Name": self.person_name, "Designation": self.designation,
                "Department": self.department, "Professional Email": self.email, "Business Phone": self.phone, "LinkedIn URL": self.linkedin,
                "Email Source": self.email_source, "Phone Source": self.phone_source, "LinkedIn Source": self.linkedin_source,
                "Email Verification": self.email_verification, "Phone Verification": self.phone_verification, "Confidence": self.confidence,
                "Last Researched": self.last_researched, "Company Website": self.website, "Contact Type": self.contact_type}

    @classmethod
    def from_row(cls, r: dict[str, str]) -> "Contact":
        g = lambda k: (r.get(k) or "").strip()  # noqa: E731
        c = cls(company_name=g("Company Name"), person_name=g("Person Name"), designation=g("Designation"), department=g("Department"),
                email=g("Professional Email"), phone=g("Business Phone"), linkedin=g("LinkedIn URL"), email_source=g("Email Source"),
                phone_source=g("Phone Source"), linkedin_source=g("LinkedIn Source"),
                email_verification=g("Email Verification") or NOT_FOUND, phone_verification=g("Phone Verification") or NOT_FOUND,
                confidence=g("Confidence") or LOW, last_researched=g("Last Researched"), website=g("Company Website"),
                contact_type=g("Contact Type") or "Person", job_ids=[x.strip() for x in g("Associated Job IDs").split("\n") if x.strip()])
        c.extra = {k: v for k, v in r.items() if k not in S.DM_HEADERS}
        c.stored_id = g("Contact Record ID")
        return c


def verification_summary(c: Contact) -> str:
    ev, pv = c.email_verification == VERIFIED, c.phone_verification == VERIFIED
    if ev and pv:
        return "Email & Phone Verified"
    if ev:
        return "Email Verified"
    if pv:
        return "Phone Verified"
    if c.email or c.phone or c.linkedin:
        return "Unverified"
    return "Not Found"


def select_primary(contacts: list[Contact], job=None, small_company: bool = False) -> Contact | None:
    """Most relevant contact for ONE job. Ranking: the user's designation order (founders move up for small companies),
    internships prefer campus/early-talent people, a department/function match breaks ties, then verified details, then confidence."""
    if not contacts:
        return None
    func = norm_text(getattr(job, "function", "") or "")
    intern = getattr(job, "job_kind", "") == "Internship"

    def score(c: Contact) -> tuple:
        rank = float(designation_rank(c.designation))
        if c.contact_type == ROLE_MAILBOX:
            rank = 9.5
        if rank == 8 and small_company:
            rank = 3.5
        if intern and re.search(r"campus|intern|early talent|graduate", c.designation, re.I):
            rank -= 2
        if func and func.split()[0] in norm_text(c.designation + " " + c.department):
            rank -= 0.5
        conf = {HIGH: 0, MEDIUM: 1, LOW: 2}.get(c.confidence, 2)
        ver = 0 if (c.email_verification == VERIFIED or c.phone_verification == VERIFIED) else 1
        has = 0 if (c.email or c.phone) else 1
        return (rank, ver, has, conf, c.person_name.lower())
    return sorted(contacts, key=score)[0]
