import { protectedRoute, json } from "@/lib/api";
import { githubConfig } from "@/lib/env";
import { listRuns, readGate } from "@/lib/github";
import { nextScheduledRun, SCHEDULE } from "@/lib/query";

export const dynamic = "force-dynamic";
export const GET = protectedRoute(async () => {
  const cfg = githubConfig();
  let runs: Awaited<ReturnType<typeof listRuns>> = [];
  let runsError: string | null = null;
  if (cfg) {
    try { runs = await listRuns(fetch, 5); } catch (e) { runsError = e instanceof Error ? e.message : "GitHub could not be read."; }
  }
  const gate = cfg ? await readGate() : "unknown";
  return json({
    dispatchConfigured: cfg !== null, repo: cfg ? `${cfg.owner}/${cfg.repo}` : null, workflow: cfg?.workflow ?? "daily_jobs.yml",
    workflowUrl: cfg ? `https://github.com/${cfg.owner}/${cfg.repo}/actions/workflows/${cfg.workflow}` : null,
    schedule: SCHEDULE, nextRun: nextScheduledRun(), productionGate: gate,
    gateNote: gate === "closed" ? "Scheduled production is OFF (ENABLE_SCHEDULED_PRODUCTION is not 'true'): the 9 AM run executes as a safe dry run / is skipped." : gate === "open" ? "Scheduled production is ON." : "Gate status unavailable (the token needs Variables: Read, or GitHub is not configured).",
    recentRuns: runs, runsError,
  });
});
