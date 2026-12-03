export const ELIGIBLE_CATEGORIES = ["Strong Matches", "Possible Matches", "Paid Internships"] as const;
export const VERIFICATION_CATEGORIES = [
  "Salary Undisclosed", "Salary Verification Required", "Company Verification Required",
  "Experience Verification Required", "Location Verification Required",
] as const;

export type MatchType = "Strong" | "Possible" | "Paid Internship" | "Needs Verification" | "Rejected";

export type ContactSummary = {
  name: string; designation: string; email: string; phone: string; linkedin: string;
  verification: string; additional: number; recordId: string;
};

export type Job = {
  id: string; title: string; company: string; companyId: string; function: string; location: string; city: string;
  employmentType: string; experience: string; expMin: number | null; expMax: number | null;
  ctc: string; ctcMin: number | null; ctcMax: number | null; stipend: string; stipendMin: number | null;
  category: string; matchType: MatchType; eligible: boolean; matchScore: number;
  flags: string; verificationTags: string; exclusionReason: string; explanation: string;
  classification: string; companyWebsite: string; employeeCount: string; companyFounded: string; companyEvidence: string;
  source: string; postedDate: string; firstSeen: string; runDate: string; lastSeen: string;
  applyUrl: string; jobUrl: string; applicationStatus: string; jobStatus: string; description: string;
  dm: ContactSummary;
};

export type Contact = {
  id: string; companyName: string; companyId: string; jobIds: string[]; name: string; designation: string; department: string;
  email: string; phone: string; linkedin: string; emailSource: string; phoneSource: string; linkedinSource: string;
  emailVerification: string; phoneVerification: string; confidence: string; lastResearched: string; website: string; type: string;
};

export type RunStatus = "success" | "partial" | "failed" | "skipped" | "incomplete";
export type Run = {
  runNo: string; runId: string; date: string; startTime: string; completion: string; status: RunStatus; rawStatus: string;
  fetched: number | null; unique: number | null; newJobs: number | null; updated: number | null; rejected: number | null;
  strong: number | null; possible: number | null; verificationQueue: number | null; emailStatus: string; errors: number | null;
  durationSeconds: number | null; errorSummary: string;
  eligibleAdded: number | null; duplicatesRemoved: number | null; needsVerification: number | null; rejectionReasons: string;
  companiesResearched: number | null; contactsDiscovered: number | null; emailsVerified: number | null; phonesVerified: number | null;
  researchStatus: string; startedAtIst: string;
};
export type RunLog = { runNo: string; type: string; source: string; status: string; message: string };

export type Warning = { code: string; message: string };
export type Dataset = {
  jobs: Job[]; contacts: Contact[]; runs: Run[]; runLogs: RunLog[]; warnings: Warning[];
  dmAvailable: boolean; runsAvailable: boolean; fetchedAt: number;
};

export type Company = {
  id: string; name: string; website: string; type: string; industry: string; eligibleJobs: number; contacts: number;
  verifiedEmails: number; verifiedPhones: number; lastResearched: string;
};

export type Page<T> = { items: T[]; total: number; page: number; pageSize: number; pages: number };
