"""Pure extraction of hiring contacts from public pages (no network). Everything returned carries the page it came from.

Honesty rules enforced here:
* an e-mail address is only ever one that is WRITTEN on a page (mailto: link or visible text) - addresses are never guessed;
* a phone number is only ever one that is WRITTEN on a page (tel: link or text next to a phone label);
* "Verified" means "published by the company itself on its own domain next to this person / HR role" - it is NOT a deliverability check.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from contacts.models import (HIGH, HR_WORDS, LOW, MEDIUM, NOT_FOUND, ROLE_MAILBOX, UNVERIFIED, VERIFIED, DESIGNATION_RANKS, Contact,
                             department_of, designation_rank)

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,24}")
PHONE_RE = re.compile(r"(?<![\w/])(\+?\d{1,3}[\s\-.]?)?(\(?0?\d{2,5}\)?[\s\-.]?)?\d{3,5}[\s\-.]?\d{3,5}(?![\w/])")
PHONE_LABEL = re.compile(r"(phone|tel|telephone|call|mobile|contact|board line|landline|\bph\b|\bt:|\bm:)", re.I)
BAD_EMAIL_DOMAINS = {"example.com", "domain.com", "email.com", "sentry.io", "wixpress.com", "yourdomain.com", "company.com"}
BAD_EMAIL_PREFIX = re.compile(r"^(no-?reply|donotreply|do-not-reply|mailer-daemon|abuse|postmaster|webmaster|privacy|legal|billing|support|sales|info)@", re.I)
ROLE_PREFIX = re.compile(r"^(hr|careers?|jobs?|recruit(ment|ing)?|talent|hiring|people|campus|apply|resumes?|cv|human\.?resources?)([._\-]?[a-z]*)?@", re.I)
FREE_MAIL = {"gmail.com", "yahoo.com", "yahoo.in", "outlook.com", "hotmail.com", "rediffmail.com", "live.com", "icloud.com", "proton.me", "protonmail.com"}
NAME_RE = re.compile(r"^(?:(?:Mr|Ms|Mrs|Dr|Prof|Shri|Smt)\.?\s+)?[A-Z][a-zA-Z'’\-\.]{1,24}(?:\s+[A-Z][a-zA-Z'’\-\.]{0,24}){1,3}$")
NOT_NAMES = re.compile(r"\b(team|human|resources|talent|acquisition|manager|head|director|recruit\w*|hr|careers?|jobs?|contact|about|us|our|the|and|of|private|limited|ltd|pvt|india|company|officer|chief|senior|lead|business|partner|group|services|solutions|technologies|read|more|view|profile|linkedin|email|phone|apply|now)\b", re.I)
CAPTCHA = re.compile(r"(captcha|are you a robot|verify you are human|access denied|unusual traffic|cf-chl|challenge-platform|just a moment\.\.\.)", re.I)
DESIG_HINT = re.compile("|".join(rx.pattern for _, _, rx in DESIGNATION_RANKS), re.I)


@dataclass
class Found:
    """What one page yielded."""
    url: str
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    people: list[Contact] = field(default_factory=list)
    linkedin_company: str = ""
    blocked: bool = False


def site_domain(url: str) -> str:
    host = (urlparse(url if "//" in url else "//" + url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def on_domain(url: str, domain: str) -> bool:
    h = site_domain(url)
    return bool(domain) and (h == domain or h.endswith("." + domain))


def clean_email(e: str) -> str:
    return e.strip().strip(".,;:<>()[]\"'").lower()


def valid_email(e: str) -> bool:
    e = clean_email(e)
    if not EMAIL_RE.fullmatch(e) or BAD_EMAIL_PREFIX.match(e):
        return False
    dom = e.rsplit("@", 1)[1]
    return dom not in BAD_EMAIL_DOMAINS and not re.search(r"\.(png|jpe?g|gif|svg|webp|css|js)$", dom)


def extract_emails(text: str, html: str = "") -> list[str]:
    found: list[str] = []
    if html:
        for m in re.finditer(r"mailto:([^\"'?>\s]+)", html, re.I):
            found.append(clean_email(m.group(1)))
    found += [clean_email(m.group(0)) for m in EMAIL_RE.finditer(text)]
    # de-obfuscated "name [at] company [dot] com" is deliberately NOT decoded: it is usually a deliberate hiding of the address
    return [e for e in dict.fromkeys(found) if valid_email(e)]


def norm_phone(raw: str) -> str:
    """Digits-only validation. Returns '' unless it looks like a real telephone number (not a date, year range, PIN or id)."""
    s = re.sub(r"[^\d+]", "", raw or "")
    digits = s.lstrip("+")
    if s.startswith("+91") or (digits.startswith("91") and len(digits) == 12):
        national = digits[2:] if digits.startswith("91") else digits
        if len(national) == 10:
            return "+91 " + national[:5] + " " + national[5:]
        return ""
    if s.startswith("+"):
        return ("+" + digits) if 8 <= len(digits) <= 15 else ""
    if len(digits) == 10 and digits[0] in "6789":
        return "+91 " + digits[:5] + " " + digits[5:]
    if digits.startswith("0") and 10 <= len(digits) <= 12:          # Indian STD landline written 011-xxxx xxxx / 020 xxxx xxxx
        return digits[:1] + digits[1:].strip()
    return ""


def extract_phones(text: str, html: str = "") -> list[str]:
    out: list[str] = []
    if html:
        for m in re.finditer(r"tel:([+\d\-\s().%20]{6,25})", html, re.I):
            p = norm_phone(m.group(1).replace("%20", " "))
            if p:
                out.append(p)
    for m in PHONE_RE.finditer(text):
        start = max(0, m.start() - 40)
        if not PHONE_LABEL.search(text[start:m.start()]) and not m.group(0).strip().startswith("+"):
            continue                                       # a bare digit run without a phone label is not accepted
        p = norm_phone(m.group(0))
        if p:
            out.append(p)
    return list(dict.fromkeys(out))


def looks_like_name(s: str) -> bool:
    s = " ".join(s.split())
    return bool(NAME_RE.match(s)) and not NOT_NAMES.search(s) and 3 <= len(s) <= 60


def _split_name_title(text: str) -> tuple[str, str]:
    """'Priya Sharma, Head of Talent Acquisition' / 'Priya Sharma - HR Manager' / two lines. Returns ('','') when it does not fit."""
    parts = [p.strip() for p in re.split(r"\s*(?:,|–|—|\||\s-\s|\n|•|:)\s*", text) if p.strip()]
    for i, p in enumerate(parts[:-1]):
        if looks_like_name(p) and DESIG_HINT.search(parts[i + 1]) and len(parts[i + 1]) < 90:
            return p, parts[i + 1]
    for i, p in enumerate(parts[1:], 1):                    # 'Head of Talent Acquisition: Priya Sharma'
        if looks_like_name(p) and DESIG_HINT.search(parts[i - 1]) and len(parts[i - 1]) < 90:
            return p, parts[i - 1]
    return "", ""


def _jsonld_people(soup: BeautifulSoup, url: str, company: str) -> list[Contact]:
    out: list[Contact] = []
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except (ValueError, TypeError):
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            d = stack.pop()
            if isinstance(d, list):
                stack += d
                continue
            if not isinstance(d, dict):
                continue
            for v in d.values():
                if isinstance(v, (dict, list)):
                    stack.append(v)
            t = d.get("@type")
            if (t == "Person" or (isinstance(t, list) and "Person" in t)) and looks_like_name(str(d.get("name", ""))):
                title = str(d.get("jobTitle", ""))
                if title and DESIG_HINT.search(title):
                    c = Contact(company_name=company, person_name=" ".join(str(d["name"]).split()), designation=title[:100],
                                department=department_of(title))
                    em = clean_email(str(d.get("email", "")).replace("mailto:", ""))
                    if valid_email(em):
                        c.email, c.email_source = em, url
                    ph = norm_phone(str(d.get("telephone", "")))
                    if ph:
                        c.phone, c.phone_source = ph, url
                    for s in ([d["sameAs"]] if isinstance(d.get("sameAs"), str) else d.get("sameAs", []) or []):
                        if "linkedin.com/in/" in str(s):
                            c.linkedin, c.linkedin_source = str(s).split("?")[0], url
                    out.append(c)
    return out


def parse_page(url: str, html: str, company: str, domain: str) -> Found:
    f = Found(url=url)
    if not html or CAPTCHA.search(html[:6000]) and len(html) < 20000:
        f.blocked = bool(html)
        return f
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "noscript"]):
        if t.get("type") != "application/ld+json":
            t.decompose()
    text = soup.get_text("\n", strip=True)
    f.emails, f.phones = extract_emails(text, html), extract_phones(text, html)
    official = on_domain(url, domain)
    people = _jsonld_people(BeautifulSoup(html, "html.parser"), url, company)
    seen = {p.person_name.lower() for p in people}
    # "cards": small elements that contain a person name next to an HR / recruiting / leadership title
    for el in soup.find_all(["li", "div", "p", "tr", "article", "section", "td", "h2", "h3", "h4", "span"]):
        t = el.get_text("\n", strip=True)
        if not (8 < len(t) < 320) or not DESIG_HINT.search(t):
            continue
        if len(el.find_all(["li", "div", "tr"])) > 6:
            continue
        name, title = _split_name_title(t)
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        c = Contact(company_name=company, person_name=name, designation=title[:100], department=department_of(title))
        block_emails, block_phones = extract_emails(t, str(el)), extract_phones(t, str(el))
        if block_emails:
            c.email, c.email_source = block_emails[0], url
        if block_phones:
            c.phone, c.phone_source = block_phones[0], url
        for a in el.find_all("a", href=True):
            if "linkedin.com/in/" in a["href"]:
                c.linkedin, c.linkedin_source = a["href"].split("?")[0], url
                break
        people.append(c)
    for c in people:
        grade(c, official, url)
    f.people = people
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        if "linkedin.com/company/" in a["href"] and not f.linkedin_company:
            f.linkedin_company = a["href"].split("?")[0]
    return f


def grade(c: Contact, official: bool, url: str) -> None:
    """Verification + confidence of a contact found on ``url``. Published by the company on its own domain => Verified."""
    if c.email:
        c.email_verification = VERIFIED if official and c.email_source == url else UNVERIFIED
    if c.phone:
        c.phone_verification = VERIFIED if official and c.phone_source == url else UNVERIFIED
    designation_ok = designation_rank(c.designation) <= 8
    if official and designation_ok:
        c.confidence = HIGH
    elif designation_ok:
        c.confidence = MEDIUM
    else:
        c.confidence = LOW


def role_mailboxes(f: Found, company: str, domain: str, today: str) -> list[Contact]:
    """Generic HR / careers mailboxes that the company itself publishes (e.g. careers@acme.com). Never constructed, only read."""
    out = []
    for e in f.emails:
        dom = e.rsplit("@", 1)[1]
        if ROLE_PREFIX.match(e) and (dom == domain or dom.endswith("." + domain)) and on_domain(f.url, domain):
            c = Contact(company_name=company, person_name="HR / Careers desk", designation=ROLE_MAILBOX, department="Human Resources",
                        email=e, email_source=f.url, email_verification=VERIFIED, confidence=MEDIUM, contact_type=ROLE_MAILBOX,
                        last_researched=today)
            labelled = [p for p in f.phones]
            if labelled and len(labelled) == 1:
                c.phone, c.phone_source, c.phone_verification = labelled[0], f.url, UNVERIFIED     # a lone number on the page is not proven to be HR's
            out.append(c)
    return out


def parse_search_result(title: str, snippet: str, link: str, company: str) -> Contact | None:
    """A Google-indexed LinkedIn profile title such as 'Priya Sharma - Head of Talent Acquisition - Acme | LinkedIn'.
    Only the public search snippet is read; LinkedIn itself is never fetched. The company must appear in the title or snippet."""
    if not re.search(r"linkedin\.com/in/", link or "", re.I):
        return None
    t = re.sub(r"\s*\|\s*LinkedIn.*$", "", title or "", flags=re.I)
    parts = [p.strip() for p in re.split(r"\s+[-–—]\s+", t) if p.strip()]
    if len(parts) < 2 or not looks_like_name(parts[0]):
        return None
    from core.textutil import company_keys
    ckeys = set(company_keys(company))
    hay = " ".join(parts[1:]) + " " + (snippet or "")
    from core.textutil import norm_company
    if not any(k and k in norm_company(hay) for k in ckeys) and company.lower().split()[0] not in hay.lower():
        return None
    desig = next((p for p in parts[1:] if DESIG_HINT.search(p)), "")
    if not desig:
        return None
    return Contact(company_name=company, person_name=parts[0], designation=desig[:100], department=department_of(desig),
                   linkedin=link.split("?")[0], linkedin_source=link.split("?")[0], confidence=MEDIUM)
