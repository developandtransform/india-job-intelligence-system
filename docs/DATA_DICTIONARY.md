# Data dictionary

## Tabs
Four visible tabs and one hidden one:
`Dashboard` (live formulas) - `Jobs` (the single master database) - `Company Registry` (you edit it) - `Run History` (append-only) - `AI Cache` (hidden, written by the program, safe to ignore).

There are no generated category tabs. Use the **filter views** of the Jobs tab (Data > Filter views): New Today, Strong Matches, Possible Matches, Paid Internships, Needs Verification, Saved, Applied, Interviews, Offers, Rejected, Closed.

## `Jobs` columns
The sheet shows display names (left) for these internal columns (right): Job ID = Internal Job ID; Eligibility Category = Category; Employment Type = Full-time/Internship; Source Employment Type = the raw Employment Type; Experience Requirement = Experience Text; CTC (LPA) = CTC LPA; Monthly Stipend = Monthly Stipend INR; First Seen / Last Seen = First/Last Seen Date; Direct Application URL = Direct Apply URL; Personal Notes = Notes. Visible, in order: Job ID, Job Title, Company, Function, Location, Employment Type, Experience Requirement, CTC (LPA), Monthly Stipend, Eligibility Category, Match Score, Verification Flags, Company Classification, Source, Posted Date, First Seen, Last Seen, Direct Application URL, **Application Status, Applied Date, Follow-up Date, Personal Notes (yours)**, then Verification Tags, Job Status, Match Explanation, Exclusion Reason, Job URL. Every other column is technical and **hidden** (not deleted). New columns: *Applied Date*, *Follow-up Date*, *Verification Tags* (which facts still need checking: Experience | Salary | Company | Location).

The older table below lists the internal columns (the numbering is the legacy order; the live order is the one above).

| # | Column | Meaning |
|---|---|---|
| 1 | Application Status | YOU: New/Saved/Applied/Interview/Rejected/Offer/Closed (dropdown) |
| 2 | Notes | YOU: free text |
| 3 | Job Title | Cleaned title |
| 4 | Company | Employer name |
| 5 | Category | Result of the rules (see FILTERING_LOGIC.md) |
| 6 | Match Score | 0-100 ranking score; never overrides a rule |
| 7 | Location | As published |
| 8 | CTC LPA | Annual CTC in lakhs, only when a real figure was found |
| 9 | Monthly Stipend INR | Internships only |
| 10 | Experience Text | Normalised experience requirement |
| 11 | Full-time/Internship | Full-time, Internship or Other |
| 12 | Posted Date | ISO date if published |
| 13 | Direct Apply URL | Employer/apply link if known |
| 14 | Job URL | Listing link |
| 15 | Match Explanation | Why it scored as it did |
| 16 | Exclusion Reason | Why Excluded |
| 17 | Verification Flags | What needs checking by hand |
| 18 | Job Status | Active / Possibly Closed / Closed |
| 19 | Source | Source(s); first is the primary |
| 20 | All Source URLs | Every link where the job was seen |
| 21 | Function | Detected job function |
| 22 | Company Classification | Startup / MNC / Large Indian company / ... (from registry or source data) |
| 23 | Startup Verification Status | Startup - meets/fails criteria, Not a startup, Verification Required |
| 24 | Company Evidence | Where the classification came from |
| 25 | Company Website | If provided |
| 26 | Company Founding Year | If known |
| 27 | Company Age | Computed from today's date |
| 28 | Employee Count | If known |
| 29 | Country | Parsed |
| 30 | City | Parsed |
| 31 | State | Parsed |
| 32 | Work Arrangement | On-site / Hybrid / Remote |
| 33 | India Remote Eligibility | Yes / No / Unclear |
| 34 | Experience Minimum | Extracted years |
| 35 | Experience Maximum | Extracted years (blank = open-ended) |
| 36 | Experience Verification Status | Eligible / Excluded / Verification Required |
| 37 | Experience Source | structured, text pattern, or gemini (quote verified) |
| 38 | Employment Type | Raw type from source |
| 39 | Salary Minimum | As published |
| 40 | Salary Maximum | As published |
| 41 | Salary Currency | As published |
| 42 | Salary Period | year / month / ... |
| 43 | Salary Basis | CTC / Fixed-Base / Variable / OTE / Unspecified (never mixed up) |
| 44 | Salary Disclosure Status | Disclosed / Not disclosed / Unpaid |
| 45 | Salary Verification Status | Full-time pay verdict |
| 46 | Stipend Verification Status | Internship pay verdict |
| 47 | CTC LPA Min *(hidden)* | Numeric, for re-evaluation (hidden) |
| 48 | CTC LPA Max *(hidden)* | Numeric (hidden) |
| 49 | Stipend INR Min *(hidden)* | Numeric (hidden) |
| 50 | Stipend INR Max *(hidden)* | Numeric (hidden) |
| 51 | Application Deadline | If published |
| 52 | Date Discovered | First run that saw it |
| 53 | First Seen Date |  |
| 54 | Last Seen Date | Last run that saw it |
| 55 | Last Updated Date | Last material change |
| 56 | Responsibilities | Extracted section |
| 57 | Required Skills | Extracted section |
| 58 | Preferred Skills | Extracted section |
| 59 | Job Description | Truncated to 3,000 characters |
| 60 | Internal Job ID | Stable hash id - do not edit |
| 61 | Original Job ID | Source's id |
| 62 | Duplicate Group ID *(hidden)* | Group of merged duplicates (hidden) |
| 63 | Source Keys *(hidden)* | source:id pairs (hidden) |
| 64 | Source Scopes *(hidden)* | Boards that listed it (hidden, drives closure) |
| 65 | Repost Count | Times the same posting reappeared after closing |
| 66 | Missed Runs *(hidden)* | Consecutive complete fetches without it (hidden) |
| 67 | Content Hash *(hidden)* | Fingerprint of material fields (hidden) |
| 68 | Last Reported Hash *(hidden)* | What the last e-mail contained (hidden) |
| 69 | Last Reported Date *(hidden)* | (hidden) |
| 70 | Raw Data *(hidden)* | Small JSON of source extras (hidden) |

## Other tabs
- **Run History** (columns: Run #, Record Type, Run ID, Run Date, Start/Completion Time (UTC), Run Status, Source, Jobs Fetched, Unique Jobs, New Jobs, Updated Jobs, Rejected Jobs, Strong Matches, Possible Matches, Verification Queue, Email Count, Email Status, Apify Spend (USD), Requests, Errors, Duration (s), Error Summary, Key[hidden]). Record types: **Run** = one summary per run (written first); **Connector** = jobspy / ats / career_pages / apify / ai; **Source** = a sub-source (`jobspy:linkedin`, `ats:workday`, `apify:naukri`, `ai:groq`); **Alert** = an alert e-mail already sent (so the same issue is not mailed daily). Definitions: *Jobs Fetched* = raw postings returned; *Unique Jobs* = after cross-source de-duplication; *New Jobs* = stored for the first time; *Updated Jobs* = already stored, seen again with changes; *Rejected Jobs* = today's new jobs rejected by the rules + jobs dropped as out of scope; *Strong/Possible Matches* = first seen in this run; *Verification Queue* = ACTIVE jobs in any verification category at the end of the run (the whole backlog); *Email Count* = jobs listed in that e-mail. Debug logs are not stored; they stay in the GitHub Actions log.
- **Dashboard**: formulas only (see README section 11).
- **AI Cache**: `Key` (hash of the text sent), `Kind`, `Result (JSON)`, `Last Used`, `Hits`. No API keys or personal data; entries expire after 45 days.
- **Company Registry**: Company Name, Normalised Company Name (the matching key), Classification, Founding Year, Employee Count, Evidence URL, Verification Status, Verified By, Last Updated, Notes, Suggested Classification (an UNCONFIRMED suggestion from the bundled seed; it counts only after you set Verification Status = Verified). Your rows always win over the seed; AI output never overwrites a row. Old header names (Company, Founded Year, Evidence / Source URL) are still understood.

## v2.1.0 additions
**Jobs - new columns (appended; the original columns are unchanged):**
| Column | Meaning |
|---|---|
| Run Date | Asia/Kolkata date the system first discovered the job (`yyyy-mm-dd`, a real date). Written once, never overwritten. Back-filled for old rows only from real First Seen evidence, else blank. |
| Primary Decision Maker / Decision Maker Designation | Best-ranked contact for the job's company (Head of TA, Head of HR, TA Manager, HR Manager, Recruitment Manager, Hiring Manager, Recruitment Lead, Founder/Director; founders rank higher for small companies). Blank for a generic role mailbox. |
| Decision Maker Email / Phone / LinkedIn | Only values found on a page or search snippet; never guessed. Blank when not found. |
| Contact Verification | *Email Verified*, *Phone Verified*, *Email & Phone Verified*, *Unverified* (found but not published by the company on its own domain) or *Not Found* (researched, nothing). Blank = not researched yet. "Verified" is **not** an SMTP check. |
| Additional Contacts | Number of other contacts for the same company (see Decision Makers tab). |
| Decision Maker Record ID / Company ID | Stable ids linking Jobs and Decision Makers (Company ID is hidden). |

**Decision Makers tab** (one row per person or role mailbox per company): Contact Record ID, Company Name, Company ID, Associated Job IDs, Person Name, Designation, Department, Professional Email, Business Phone, LinkedIn URL, Email/Phone/LinkedIn Source (the page the value came from), Email/Phone Verification, Confidence, Last Researched, Company Website, Contact Type. Your own extra columns are preserved; rows are never deleted by the program.
**Contact Research tab (hidden):** per-company state (Status, Attempts, Last Attempt, Next Refresh Due, Pages/Searches used, Last Error) that makes research cached and resumable.
**Run History - new columns:** Eligible Jobs Added, Duplicates Removed, Needs Verification, Rejection Reasons, Companies Researched, Contacts Discovered, Emails Verified, Phones Verified, Research Status, Run Mode, Started At (IST). *Rejected Jobs* now counts jobs that failed the gate (never stored).
