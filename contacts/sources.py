"""Polite fetching of public company pages and (optional) Google Programmable Search - both free. Nothing else is contacted."""
from __future__ import annotations

import ipaddress
import logging
import re
import socket
import time
from urllib import robotparser
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from core.http import HttpClient

log = logging.getLogger("contacts")
CANDIDATE_PATHS = ["/careers", "/contact", "/contact-us", "/about", "/about-us", "/team", "/leadership", "/our-team", "/people",
                   "/management", "/company/team", "/company/about", "/jobs"]
LINK_WORDS = re.compile(r"(career|contact|team|leadership|about|people|management|hr|recruit|talent|join)", re.I)


class QuotaExhausted(RuntimeError):
    """A free search quota is used up. The run pauses research that needs it; it is resumed on a later run. Never switches to a paid service."""


class UnsafeURL(ValueError):
    """The URL (or a redirect target) points somewhere a public-website crawler must never go."""


class BlockedDomain(UnsafeURL):
    """A destination that is never fetched whatever its address (LinkedIn and its short-link domain)."""


class RobotsDisallowed(Exception):
    """robots.txt (or the policy for it) does not allow this URL; nothing was requested."""


MAX_REDIRECTS = 3
BLOCKED_DOMAINS = ("linkedin.com", "lnkd.in")        # the domain and every subdomain (www., in., uk., ...); never fetched directly
ALLOWED_PORTS = (None, 80, 443)
BLOCKED_NAMES = ("localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback", "metadata.google.internal")
BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".localdomain", ".lan", ".intranet", ".corp", ".home", ".home.arpa")
REDIRECT_CODES = (301, 302, 303, 307, 308)


def ip_is_public(addr: str) -> bool:
    """True only for a globally routable unicast address. Loopback, private (RFC 1918 / ULA), link-local (incl. 169.254.169.254 cloud
    metadata), CGNAT, reserved, multicast, unspecified and documentation ranges are refused. IPv4-mapped / 6to4 / Teredo IPv6 forms are
    judged by the IPv4 address they carry."""
    try:
        ip = ipaddress.ip_address(addr.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return ip_is_public(str(ip.ipv4_mapped))
        if ip.sixtofour is not None and not ip_is_public(str(ip.sixtofour)):
            return False
        if ip.teredo is not None and not all(ip_is_public(str(x)) for x in ip.teredo):
            return False
        if ip in ipaddress.ip_network("64:ff9b::/96"):            # NAT64 well-known prefix: judged by the embedded IPv4
            return ip_is_public(str(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)))
    if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified
            or getattr(ip, "is_site_local", False)):
        return False
    return bool(ip.is_global)


_SECRET_QS = re.compile(r"(?i)\b(key|api_?key|token|access_token|auth|authorization|password|secret)=[^&\s'\"]+")


def scrub(text: object, secrets: tuple[str, ...] = ()) -> str:
    """Remove credentials from an error message before it is logged or written to the Sheet (HTTP libraries put the full URL, query
    string included, into exception text: the search API key travels in the query string)."""
    out = _SECRET_QS.sub(lambda m: m.group(1) + "=[hidden]", str(text))
    for sec in secrets:
        if sec and len(sec) >= 6:
            out = out.replace(sec, "[hidden]")
    return out


def is_blocked_domain(host: str) -> bool:
    h = (host or "").strip().strip("[]").rstrip(".").lower()
    return any(h == d or h.endswith("." + d) for d in BLOCKED_DOMAINS)


def default_resolver(host: str, port: int) -> list[str]:
    return sorted({ai[4][0] for ai in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)})


class PageFetcher:
    """Fetches public company pages. SSRF-safe: every URL (the page, its robots.txt and every redirect hop) is validated BEFORE a
    request is made - http/https only, ports 80/443 only, no credentials, no localhost/internal names, and every address the host
    resolves to (IPv4 and IPv6) must be a public one. Redirects are never followed automatically: each ``Location`` is validated, then
    followed, at most ``MAX_REDIRECTS`` times.

    Residual risk (documented): the HTTP library resolves the name again when it connects, so a hostile DNS server that answers
    differently the second time (DNS rebinding) is not excluded by validation alone. Mitigations: pages are small, text-only, never
    executed, results are only parsed for contacts, and the job runs in a throw-away GitHub runner with no internal network."""

    def __init__(self, http: HttpClient, user_agent: str, timeout: float, max_pages: int, clock=time.monotonic, resolver=None) -> None:
        self.http, self.ua, self.timeout, self.max_pages = http, user_agent, timeout, max_pages
        self.resolver = resolver or default_resolver
        self._robots: dict[str, robotparser.RobotFileParser | None] = {}
        self._dns: dict[str, bool] = {}
        self.pages_fetched = 0
        self.skipped: list[str] = []
        self.blocked: list[str] = []

    # ------------------------------------------------------------------ SSRF guard
    def check_url(self, url: str) -> None:
        """Raise UnsafeURL unless ``url`` is a plain public http(s) URL. Performs (and caches per host) the DNS validation."""
        p = urlparse(url)
        if p.scheme not in ("http", "https"):
            raise UnsafeURL("unsupported scheme")
        host = (p.hostname or "").strip().rstrip(".").lower()
        if not host:
            raise UnsafeURL("no host")
        if p.username or p.password or "@" in (p.netloc or ""):
            raise UnsafeURL("credentials in URL")
        try:
            port = p.port
        except ValueError as exc:
            raise UnsafeURL("bad port") from exc
        if port not in ALLOWED_PORTS:
            raise UnsafeURL(f"port {port} not allowed")
        if is_blocked_domain(host):
            raise BlockedDomain("LinkedIn is never fetched directly")     # before DNS and before ANY request, on every hop
        if host in BLOCKED_NAMES or host.endswith(BLOCKED_SUFFIXES):
            raise UnsafeURL("internal host name")
        key = f"{host}:{port or (443 if p.scheme == 'https' else 80)}"
        ok = self._dns.get(key)
        if ok is None:
            try:
                literal = ipaddress.ip_address(host.strip("[]"))
                addrs = [str(literal)]
            except ValueError:
                try:
                    addrs = list(self.resolver(host, port or (443 if p.scheme == "https" else 80)))
                except Exception as exc:  # noqa: BLE001
                    raise UnsafeURL(f"DNS lookup failed ({type(exc).__name__})") from exc
            ok = bool(addrs) and all(ip_is_public(a) for a in addrs)       # ONE private answer among many rejects the host
            self._dns[key] = ok
        if not ok:
            raise UnsafeURL("host resolves to a non-public address")

    def _request(self, url: str, accept: str, page: bool = True):
        """GET with manual redirects. -> (response, url_of_that_response).

        Every hop, in this order and BEFORE its request: (1) scheme / port / credentials / internal names, (2) LinkedIn and other blocked
        domains, (3) DNS addresses (all must be public), (4) for PAGE requests: that host's robots.txt must allow the path. Only then is
        the hop requested. Raises UnsafeURL / BlockedDomain / RobotsDisallowed.

        robots.txt requests (``page=False``) never recurse into another robots lookup and may only be redirected within the SAME host
        (e.g. http -> https); a cross-host robots.txt redirect is refused (the caller then treats the site as off-limits)."""
        origin_host = (urlparse(url).hostname or "").lower().rstrip(".")
        for _hop in range(MAX_REDIRECTS + 1):
            self.check_url(url)
            if page:
                if not self.allowed(url):
                    raise RobotsDisallowed(url)
            elif (urlparse(url).hostname or "").lower().rstrip(".") != origin_host:
                raise UnsafeURL("cross-host robots.txt redirect refused")
            r = self.http.get(url, headers={"User-Agent": self.ua, "Accept": accept}, timeout=self.timeout, cooldown=True, allow_redirects=False)
            if r.status_code in REDIRECT_CODES and r.headers.get("Location"):
                url = urljoin(url, r.headers["Location"].strip())
                continue
            return r, url
        raise UnsafeURL(f"more than {MAX_REDIRECTS} redirects")

    # ------------------------------------------------------------------ robots + pages
    def allowed(self, url: str) -> bool:
        """robots.txt verdict for ``url`` (fetched once per scheme+host per run, with the same SSRF/LinkedIn guard, never recursively).

        RFC 9309 section 2.3.1: 2xx -> parse and enforce. "Unavailable" (4xx such as 404/410) -> no restrictions, EXCEPT 401/403 (kept
        conservative: complete disallow) and 429 (rate limited: complete disallow). "Unreachable" (5xx, timeouts, connection / DNS / TLS
        failures, any unexpected status or error) -> COMPLETE DISALLOW for that host for the rest of the run, so a failed robots.txt can
        never lead to a company page being fetched. Unsafe / blocked-domain / cross-host / looping robots redirects also disallow."""
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self._robots:
            rp = robotparser.RobotFileParser()
            verdict = "disallow"
            try:
                r, _ = self._request(base + "/robots.txt", "text/plain,*/*", page=False)
                code = r.status_code
                if 200 <= code < 300:
                    rp.parse(r.text.splitlines())
                    verdict = "rules"
                elif code in (401, 403, 429):
                    verdict = "disallow"
                elif 400 <= code < 500:
                    verdict = "allow"                    # unavailable: the site publishes no crawling rules
                else:
                    verdict = "disallow"                 # 5xx, or a status we do not understand: unreachable -> fail closed
            except Exception as exc:  # noqa: BLE001     # UnsafeURL, timeouts, connection/DNS/TLS errors, anything else: fail closed
                log.info("robots.txt for %s unavailable (%s): crawling disallowed for this run", base, type(exc).__name__)
            if verdict == "rules":
                self._robots[base] = rp
            elif verdict == "allow":
                self._robots[base] = None
            else:
                rp.disallow_all = True
                self._robots[base] = rp
        rp = self._robots[base]
        return True if rp is None else rp.can_fetch(self.ua, url)

    def get(self, url: str) -> tuple[str, str]:
        """(html, reason). reason is '' on success; otherwise why nothing was read (unsafe address, LinkedIn, robots, login/captcha wall,
        HTTP status, error). Logins and CAPTCHAs are never bypassed."""
        try:
            r, final = self._request(url, "text/html,application/xhtml+xml", page=True)
        except BlockedDomain as exc:
            self.blocked.append(url)
            return "", str(exc)
        except RobotsDisallowed as exc:
            self.skipped.append(str(exc) or url)
            return "", "disallowed by robots.txt"
        except UnsafeURL as exc:
            self.blocked.append(url)
            return "", f"blocked: {exc}"
        except Exception as exc:  # noqa: BLE001
            return "", f"{type(exc).__name__}"
        self.pages_fetched += 1
        if r.status_code in REDIRECT_CODES:
            return "", f"HTTP {r.status_code} (redirect without a usable Location)"
        if r.status_code in (401, 403, 429):
            return "", f"HTTP {r.status_code} (access restricted; not bypassed)"
        if r.status_code >= 400:
            return "", f"HTTP {r.status_code}"
        if "html" not in r.headers.get("Content-Type", "html").lower():
            return "", "not HTML"
        return r.text[:600_000], ""

    def candidate_urls(self, website: str, home_html: str) -> list[str]:
        base = website if website.startswith("http") else "https://" + website
        origin = f"{urlparse(base).scheme}://{urlparse(base).netloc}"
        urls: list[str] = []
        if home_html:
            for a in BeautifulSoup(home_html, "html.parser").find_all("a", href=True):
                u = urljoin(origin + "/", a["href"]).split("#")[0]
                pu = urlparse(u)
                if pu.netloc == urlparse(origin).netloc and LINK_WORDS.search(pu.path) and u not in urls and len(pu.path) < 60:
                    urls.append(u)
        for p in CANDIDATE_PATHS:
            u = origin + p
            if u not in urls:
                urls.append(u)
        return urls[: self.max_pages]


class GoogleSearch:
    """Google Programmable Search JSON API - free tier (100 queries/day). Optional: inactive without GOOGLE_CSE_API_KEY + GOOGLE_CSE_ID."""
    ENDPOINT = "https://www.googleapis.com/customsearch/v1"

    def __init__(self, http: HttpClient, api_key: str, cx: str, max_queries: int) -> None:
        self.http, self.key, self.cx, self.max_queries = http, api_key, cx, max_queries
        self.used = 0
        self.exhausted = False

    @property
    def available(self) -> bool:
        return bool(self.key and self.cx) and not self.exhausted and self.used < self.max_queries

    def search(self, query: str, num: int = 8) -> list[dict]:
        if self.exhausted:
            raise QuotaExhausted("search quota exhausted earlier in this run")
        if self.used >= self.max_queries:
            raise QuotaExhausted(f"per-run search limit ({self.max_queries}) reached")
        self.used += 1
        r = self.http.get(self.ENDPOINT, params={"key": self.key, "cx": self.cx, "q": query, "num": min(num, 10)})
        if r.status_code == 429 or (r.status_code == 403 and "quota" in r.text.lower()) or (r.status_code == 403 and "rateLimit" in r.text):
            self.exhausted = True
            raise QuotaExhausted("Google Programmable Search free quota exhausted")
        if r.status_code >= 400:
            raise RuntimeError(f"search HTTP {r.status_code}")
        return [{"title": i.get("title", ""), "snippet": i.get("snippet", ""), "link": i.get("link", "")} for i in r.json().get("items", [])]
