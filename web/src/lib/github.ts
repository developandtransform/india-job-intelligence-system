import { githubConfig } from "./env";
import { ApiError } from "./api";

const API = "https://api.github.com";
const headers = (token: string) => ({
  Accept: "application/vnd.github+json", Authorization: `Bearer ${token}`, "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "india-job-intelligence-web",
});

export type Mode = "dry-run" | "production";
export const PRODUCTION_PHRASE = "RUN PRODUCTION";

export type WorkflowRun = { id: number; url: string; status: string; conclusion: string | null; event: string; createdAt: string; branch: string };

export function describeGithubFailure(status: number): string {
  if (status === 401) return "GitHub rejected the token (401). Create a new fine-grained token and update GITHUB_DISPATCH_TOKEN in Vercel.";
  if (status === 403) return "The GitHub token may not dispatch workflows (403). It needs Actions: Read and write on this repository.";
  if (status === 404) return "Workflow or repository not found (404). Check GITHUB_OWNER, GITHUB_REPO and that .github/workflows/daily_jobs.yml exists on the main branch; the token must be granted access to the repository.";
  if (status === 422) return "GitHub refused the dispatch (422). The workflow must exist on the ref and accept the 'mode' input.";
  return `GitHub returned HTTP ${status}. Try again shortly.`;
}

export async function dispatchWorkflow(mode: Mode, f: typeof fetch = fetch, sleepMs = 2500) {
  const cfg = githubConfig();
  if (!cfg) throw new ApiError(503, "dispatch_not_configured", "Manual runs are not configured. Set GITHUB_OWNER, GITHUB_REPO and GITHUB_DISPATCH_TOKEN in Vercel.");
  const startedAt = Date.now();
  const res = await f(`${API}/repos/${cfg.owner}/${cfg.repo}/actions/workflows/${cfg.workflow}/dispatches`, {
    method: "POST", headers: { ...headers(cfg.token), "Content-Type": "application/json" },
    body: JSON.stringify({ ref: cfg.ref, inputs: { mode } }),
  });
  if (res.status !== 204) throw new ApiError(502, "github_error", describeGithubFailure(res.status), { githubStatus: res.status });
  const workflowUrl = `https://github.com/${cfg.owner}/${cfg.repo}/actions/workflows/${cfg.workflow}`;
  let runUrl: string | null = null;
  try {
    if (sleepMs) await new Promise((r) => setTimeout(r, sleepMs));
    const runs = await listRuns(f, 5);
    const mine = runs.find((r) => r.event === "workflow_dispatch" && Date.parse(r.createdAt) >= startedAt - 15_000);
    runUrl = mine?.url ?? null;
  } catch {
    runUrl = null; // best effort only
  }
  return { mode, ref: cfg.ref, workflow: cfg.workflow, runUrl, workflowUrl, message: "Dispatch accepted by GitHub. The run has been requested; it has NOT necessarily started or finished. Follow its progress on GitHub." };
}

export async function listRuns(f: typeof fetch = fetch, perPage = 5): Promise<WorkflowRun[]> {
  const cfg = githubConfig();
  if (!cfg) return [];
  const res = await f(`${API}/repos/${cfg.owner}/${cfg.repo}/actions/workflows/${cfg.workflow}/runs?per_page=${perPage}&branch=${encodeURIComponent(cfg.ref)}`, { headers: headers(cfg.token), cache: "no-store" });
  if (!res.ok) throw new ApiError(502, "github_error", describeGithubFailure(res.status), { githubStatus: res.status });
  const body = (await res.json()) as { workflow_runs?: { id: number; html_url: string; status: string; conclusion: string | null; event: string; created_at: string; head_branch: string }[] };
  return (body.workflow_runs ?? []).map((r) => ({ id: r.id, url: r.html_url, status: r.status, conclusion: r.conclusion, event: r.event, createdAt: r.created_at, branch: r.head_branch }));
}

/** ENABLE_SCHEDULED_PRODUCTION repository variable: "true" only when exactly lowercase true (same rule as the workflow gate). */
export async function readGate(f: typeof fetch = fetch): Promise<"open" | "closed" | "unknown"> {
  const cfg = githubConfig();
  if (!cfg) return "unknown";
  try {
    const res = await f(`${API}/repos/${cfg.owner}/${cfg.repo}/actions/variables/ENABLE_SCHEDULED_PRODUCTION`, { headers: headers(cfg.token), cache: "no-store" });
    if (res.status === 404) return "closed";
    if (!res.ok) return "unknown";
    const body = (await res.json()) as { value?: string };
    return body.value === "true" ? "open" : "closed";
  } catch {
    return "unknown";
  }
}
