"""Tab names, headers and the rules that decide which jobs appear in each generated view tab."""
from __future__ import annotations

from typing import Callable

from core.models import MASTER_COLUMNS, V21_COLUMNS, Job
from processing.ai_cache import CACHE_HEADERS

TAB_ALL = "All Jobs"
TAB_NEW = "New Today"
TAB_STRONG = "Strong Matches"
TAB_POSSIBLE = "Possible Matches"
TAB_INTERN = "Paid Internships"
TAB_SAL_UNDISC = "Salary Undisclosed"
TAB_SAL_VERIFY = "Salary Verification Required"
TAB_COMPANY_VERIFY = "Company Verification Required"
TAB_EXP_VERIFY = "Experience Verification Required"
TAB_LOC_VERIFY = "Location Verification Required"   # extra tab (not in the original 13)
TAB_APPLIED = "Applied"
TAB_REJECTED = "Rejected and Closed"
TAB_STATS = "Source Statistics"
TAB_LOGS = "System Logs"
TAB_AI_CACHE = "AI Cache"           # extra tab: remembered AI answers (see processing/ai_cache.py)
TAB_REGISTRY = "Company Registry"      # extra tab (not in the original 13): where you record company facts

# ======================================================================================================================
# THE FOUR-TAB WORKBOOK (current design).  Visible: Dashboard, Jobs, Company Registry, Run History.  Hidden: AI Cache.
# The TAB_* names above this block (All Jobs, New Today, ...) are the LEGACY 16-tab layout: they are still used to READ an
# old workbook during migration and by the offline demo, but the live store never creates or writes them any more.
# ======================================================================================================================
TAB_DASHBOARD = "Dashboard"
TAB_JOBS = "Jobs"
TAB_RUNS = "Run History"
TAB_DM = "Decision Makers"            # v2.1.0: every discovered hiring contact (visible)
TAB_CONTACT_STATE = "Contact Research"  # v2.1.0: per-company research queue / status (hidden technical tab)
VISIBLE_TABS = [TAB_DASHBOARD, TAB_JOBS, TAB_REGISTRY, TAB_RUNS]
LIVE_TABS = [*VISIBLE_TABS, TAB_AI_CACHE]
ALL_VISIBLE_TABS = [*VISIBLE_TABS, TAB_DM]      # the four-tab layout + Decision Makers (v2.1.0)
V21_TABS = [TAB_DM, TAB_CONTACT_STATE]
LEGACY_TABS = [TAB_ALL, "New Today", "Strong Matches", "Possible Matches", "Paid Internships", "Salary Undisclosed",
               "Salary Verification Required", "Company Verification Required", "Experience Verification Required",
               "Location Verification Required", "Applied", "Rejected and Closed", "Source Statistics", "System Logs"]

# canonical (internal) column name -> header shown in the Jobs tab. Anything not listed keeps its internal name.
JOBS_DISPLAY = {
    "Internal Job ID": "Job ID", "Category": "Eligibility Category", "Full-time/Internship": "Employment Type",
    "Employment Type": "Source Employment Type", "Experience Text": "Experience Requirement", "CTC LPA": "CTC (LPA)",
    "Monthly Stipend INR": "Monthly Stipend", "First Seen Date": "First Seen", "Last Seen Date": "Last Seen",
    "Direct Apply URL": "Direct Application URL", "Notes": "Personal Notes",
}
_JOBS_REVERSE = {v: k for k, v in JOBS_DISPLAY.items()}

# the columns you work with, in reading order (canonical names). The remaining master columns follow, hidden.
JOBS_PRIMARY = ["Internal Job ID", "Job Title", "Company", "Function", "Location", "Full-time/Internship", "Experience Text",
                "CTC LPA", "Monthly Stipend INR", "Category", "Match Score", "Verification Flags", "Company Classification",
                "Source", "Posted Date", "First Seen Date", "Last Seen Date", "Direct Apply URL", "Application Status",
                "Applied Date", "Follow-up Date", "Notes"]
# v2.1.0 columns the user works with: visible, directly to the right of the original 22 (so the original column order is untouched)
JOBS_V21_VISIBLE = ["Run Date", "Primary Decision Maker", "Decision Maker Designation", "Decision Maker Email", "Decision Maker Phone",
                    "Decision Maker LinkedIn", "Contact Verification", "Additional Contacts", "Decision Maker Record ID"]
JOBS_SECONDARY = ["Verification Tags", "Job Status", "Match Explanation", "Exclusion Reason", "Job URL"]   # visible, to the right
JOBS_COLUMNS = [*JOBS_PRIMARY, *JOBS_V21_VISIBLE, *JOBS_SECONDARY,
                *[c for c in MASTER_COLUMNS if c not in JOBS_PRIMARY + JOBS_V21_VISIBLE + JOBS_SECONDARY]]
JOBS_HIDDEN = [c for c in JOBS_COLUMNS if c not in JOBS_PRIMARY + JOBS_V21_VISIBLE + JOBS_SECONDARY]
assert set(JOBS_COLUMNS) == set(MASTER_COLUMNS) and len(JOBS_COLUMNS) == len(MASTER_COLUMNS)


def display(canonical: str) -> str:
    """Header text for a master column in the Jobs tab."""
    return JOBS_DISPLAY.get(canonical, canonical)


def canonical(header: str) -> str:
    """Master column behind a Jobs-tab header (accepts a display name or an internal name)."""
    h = str(header).strip()
    return _JOBS_REVERSE.get(h, h)


JOBS_HEADERS = [display(c) for c in JOBS_COLUMNS]
JOBS_HEADERS_V20 = [display(c) for c in JOBS_COLUMNS if c not in V21_COLUMNS]     # what a v2.0.x workbook must have (dry-run validation)

RUN_HEADERS = ["Run #", "Record Type", "Run ID", "Run Date", "Start Time (UTC)", "Completion Time (UTC)", "Run Status", "Source",
               "Jobs Fetched", "Unique Jobs", "New Jobs", "Updated Jobs", "Rejected Jobs", "Strong Matches", "Possible Matches",
               "Verification Queue", "Email Count", "Email Status", "Apify Spend (USD)", "Requests", "Errors", "Duration (s)",
               "Error Summary", "Key"]
# v2.1.0 Run History columns, appended AFTER "Key" so an existing sheet only needs new columns on the right.
RUN_HEADERS_V20 = list(RUN_HEADERS)
RUN_HEADERS_V21_EXTRA = ["Eligible Jobs Added", "Duplicates Removed", "Needs Verification", "Rejection Reasons", "Companies Researched",
                         "Contacts Discovered", "Emails Verified", "Phones Verified", "Research Status", "Run Mode", "Started At (IST)"]
RUN_HEADERS = RUN_HEADERS + RUN_HEADERS_V21_EXTRA
RUN_RECORD_TYPES = ("Run", "Connector", "Source", "Alert")      # run summary | one connector | one sub-source of a connector | an e-mailed alert

DM_HEADERS = ["Contact Record ID", "Company Name", "Company ID", "Associated Job IDs", "Person Name", "Designation", "Department",
              "Professional Email", "Business Phone", "LinkedIn URL", "Email Source", "Phone Source", "LinkedIn Source",
              "Email Verification", "Phone Verification", "Confidence", "Last Researched", "Company Website", "Contact Type"]
CONTACT_STATE_HEADERS = ["Company ID", "Company Name", "Website", "Status", "Eligible Jobs", "Contacts Found", "Attempts", "Last Researched",
                         "Next Refresh Due", "Last Attempt", "Pages Checked", "Searches Used", "Last Error", "Notes"]
NEW_REGISTRY_HEADERS = ["Company Name", "Normalised Company Name", "Classification", "Founding Year", "Employee Count", "Evidence URL",
                        "Verification Status", "Verified By", "Last Updated", "Notes", "Suggested Classification"]
REGISTRY_STATUS_CHOICES = ["Verified", "Unverified", "Needs review"]
JOB_STATUS_CHOICES = ["Active", "Possibly Closed", "Closed"]

TAB_ORDER = [TAB_ALL, TAB_NEW, TAB_STRONG, TAB_POSSIBLE, TAB_INTERN, TAB_SAL_UNDISC, TAB_SAL_VERIFY,
             TAB_COMPANY_VERIFY, TAB_EXP_VERIFY, TAB_LOC_VERIFY, TAB_APPLIED, TAB_REJECTED, TAB_STATS, TAB_LOGS, TAB_REGISTRY, TAB_AI_CACHE]

VIEW_COLUMNS = ["Application Status", "Job Title", "Company", "Category", "Match Score", "Location", "CTC LPA",
                "Monthly Stipend INR", "Experience Text", "Full-time/Internship", "Posted Date", "Direct Apply URL",
                "Match Explanation", "Verification Flags", "Exclusion Reason", "Company Classification",
                "Startup Verification Status", "Source", "First Seen Date", "Job Status", "Internal Job ID"]

STATS_HEADERS = ["Run Date", "Run Time (UTC)", "Connector", "Source", "Status", "Jobs Fetched", "New Jobs",
                 "Out-of-scope Dropped", "Pre-filtered (non-India)", "Requests", "Cost USD", "Seconds", "Errors", "Notes"]
LOG_HEADERS = ["Timestamp (UTC)", "Level", "Component", "Message"]
REGISTRY_HEADERS = ["Company", "Classification", "Founded Year", "Employee Count", "Evidence / Source URL",
                    "Verified By", "Notes", "Last Updated", "Verification Status"]

CLASSIFICATION_CHOICES = ["Startup", "MNC", "Large Indian company", "Mid-sized company", "Established company", "SME",
                          "Bank/Financial institution", "Consulting firm", "Other"]
APPLICATION_STATUS_CHOICES = ["New", "Saved", "Applied", "Interview", "Rejected", "Offer", "Closed"]

MAX_VIEW_ROWS = 2000
_OPEN_STATUSES_EXCLUDED = {"Rejected", "Closed"}


def _active(j: Job) -> bool:
    return j.job_status == "Active" and j.application_status not in _OPEN_STATUSES_EXCLUDED


VIEW_RULES: dict[str, Callable[[Job, str], bool]] = {
    TAB_NEW: lambda j, today: j.first_seen == today and j.category != "Excluded",
    TAB_STRONG: lambda j, t: j.category == "Strong Matches" and _active(j),
    TAB_POSSIBLE: lambda j, t: j.category == "Possible Matches" and _active(j),
    TAB_INTERN: lambda j, t: j.category == "Paid Internships" and _active(j),
    TAB_SAL_UNDISC: lambda j, t: j.category == "Salary Undisclosed" and _active(j),
    TAB_SAL_VERIFY: lambda j, t: j.category == "Salary Verification Required" and _active(j),
    TAB_COMPANY_VERIFY: lambda j, t: j.category == "Company Verification Required" and _active(j),
    TAB_EXP_VERIFY: lambda j, t: j.category == "Experience Verification Required" and _active(j),
    TAB_LOC_VERIFY: lambda j, t: j.category == "Location Verification Required" and _active(j),
    TAB_APPLIED: lambda j, t: j.application_status in ("Applied", "Interview", "Offer"),
    TAB_REJECTED: lambda j, t: j.category == "Excluded" or j.job_status == "Closed" or j.application_status in _OPEN_STATUSES_EXCLUDED,
}


def build_views(jobs: list[Job], today: str) -> dict[str, list[list[str]]]:
    """Return {tab: [header_row, *rows]} for every generated view."""
    out: dict[str, list[list[str]]] = {}
    for tab, rule in VIEW_RULES.items():
        sel = [j for j in jobs if rule(j, today)]
        sel.sort(key=lambda j: (-j.match_score, j.first_seen or ""), reverse=False)
        rows = []
        for j in sel[:MAX_VIEW_ROWS]:
            rec = j.to_record()
            rows.append([rec[c] for c in VIEW_COLUMNS])
        out[tab] = [VIEW_COLUMNS, *rows]
    return out


assert set(VIEW_COLUMNS) <= set(MASTER_COLUMNS)
