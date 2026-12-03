"use client";
import { useState } from "react";
import { ExternalLink, FlaskConical, Play, ShieldAlert } from "lucide-react";
import { apiFetch, ApiFail, useApi, useSession, useToast } from "@/lib/client";
import { istDateTime } from "@/lib/format";
import { Badge, Button, Card, CardHeader, Field, inputCls, Modal, Notice, Skeleton } from "@/components/ui";

type Status = {
  dispatchConfigured: boolean; repo: string | null; workflowUrl: string | null; schedule: { cron: string; label: string }; nextRun: string;
  productionGate: "open" | "closed" | "unknown"; gateNote: string; recentRuns: { id: number; url: string; status: string; conclusion: string | null; event: string; createdAt: string }[]; runsError: string | null;
};
type Dispatched = { mode: string; runUrl: string | null; workflowUrl: string; message: string };

export function AutomationPanel() {
  const session = useSession();
  const toast = useToast();
  const { data, loading, error, reload } = useApi<Status>("/api/automation/status");
  const [confirm, setConfirm] = useState(false);
  const [phrase, setPhrase] = useState("");
  const [busy, setBusy] = useState<"dry-run" | "production" | null>(null);
  const [last, setLast] = useState<Dispatched | null>(null);
  const configured = data?.dispatchConfigured ?? session?.dispatchConfigured ?? false;

  async function dispatch(mode: "dry-run" | "production") {
    setBusy(mode);
    try {
      const r = await apiFetch<Dispatched>("/api/automation/dispatch", { method: "POST", body: mode === "production" ? { mode, confirm: true, confirmText: phrase } : { mode } });
      setLast(r); setConfirm(false); setPhrase("");
      toast({ kind: "ok", text: `${mode === "dry-run" ? "Dry run" : "Production run"} requested. It has not necessarily started yet.`, href: r.runUrl ?? r.workflowUrl });
      reload();
    } catch (e) { toast({ kind: "error", text: e instanceof ApiFail ? e.message : "Dispatch failed." }); } finally { setBusy(null); }
  }

  return (
    <Card>
      <CardHeader title="Automation" hint="The pipeline runs on GitHub Actions; this site only requests runs." />
      <div className="space-y-4 p-5">
        {loading && !data ? <Skeleton className="h-24" /> : error ? <p className="text-xs text-bad">{error.message}</p> : data && (
          <dl className="grid grid-cols-2 gap-3 text-xs">
            <div><dt className="text-muted">Schedule</dt><dd className="mt-0.5 font-medium">{data.schedule.label}</dd></div>
            <div><dt className="text-muted">Next scheduled run</dt><dd className="mt-0.5 font-medium">{istDateTime(data.nextRun)}</dd></div>
            <div><dt className="text-muted">Production gate</dt><dd className="mt-0.5"><Badge tone={data.productionGate === "open" ? "ok" : data.productionGate === "closed" ? "warn" : "neutral"}>{data.productionGate === "open" ? "Scheduled production ON" : data.productionGate === "closed" ? "Scheduled production OFF" : "Unknown"}</Badge></dd></div>
            <div><dt className="text-muted">Latest GitHub run</dt><dd className="mt-0.5 font-medium">{data.recentRuns[0] ? <a className="text-brand hover:underline" href={data.recentRuns[0].url} target="_blank" rel="noopener noreferrer">{data.recentRuns[0].conclusion ?? data.recentRuns[0].status} ↗</a> : "—"}</dd></div>
            <p className="col-span-2 text-muted">{data.gateNote}</p>
          </dl>
        )}
        {!configured && <Notice>Manual runs are not configured. Add <code>GITHUB_OWNER</code>, <code>GITHUB_REPO</code> and <code>GITHUB_DISPATCH_TOKEN</code> in Vercel (see docs/VERCEL_DEPLOYMENT.md). The dashboard keeps working read-only.</Notice>}
        <div className="flex flex-wrap gap-2">
          <Button variant="primary" disabled={!configured} loading={busy === "dry-run"} onClick={() => dispatch("dry-run")}><FlaskConical className="h-4 w-4" aria-hidden />Run Dry Run</Button>
          <Button variant="secondary" disabled={!configured || busy !== null} onClick={() => setConfirm(true)}><Play className="h-4 w-4" aria-hidden />Run Production</Button>
        </div>
        <p className="text-[11px] text-muted">Dry Run is the safe default: it reads sheets and previews, and writes nothing.</p>
        {last && <Notice tone="info"><span>{last.message} <a className="font-medium underline" href={last.runUrl ?? last.workflowUrl} target="_blank" rel="noopener noreferrer">View on GitHub <ExternalLink className="inline h-3 w-3" aria-hidden /></a></span></Notice>}
      </div>
      <Modal open={confirm} onClose={() => { setConfirm(false); setPhrase(""); }} title="Run PRODUCTION?"
        footer={<><Button onClick={() => { setConfirm(false); setPhrase(""); }}>Cancel</Button><Button variant="danger" disabled={phrase !== "RUN PRODUCTION"} loading={busy === "production"} onClick={() => dispatch("production")}>Run production now</Button></>}>
        <div className="flex gap-2 rounded-lg bg-red-50 p-3 text-xs text-red-800"><ShieldAlert className="h-4 w-4 shrink-0" aria-hidden /><span>This is a REAL run. It will:</span></div>
        <ul className="mt-3 list-disc space-y-1 pl-5 text-[13px]"><li>fetch jobs from all configured sources,</li><li>update your Google Sheet (Jobs, Run History, Decision Makers),</li><li>perform the configured free contact discovery,</li><li>send the Gmail digest.</li></ul>
        <div className="mt-4"><Field label='Type "RUN PRODUCTION" to confirm'><input value={phrase} onChange={(e) => setPhrase(e.target.value)} className={inputCls} autoComplete="off" /></Field></div>
      </Modal>
    </Card>
  );
}
