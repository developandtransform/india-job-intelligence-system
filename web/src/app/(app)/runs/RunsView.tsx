"use client";
import { Fragment, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { useApi, useQueryState } from "@/lib/client";
import { dash, duration, n } from "@/lib/format";
import type { Page, Run, RunLog } from "@/lib/types";
import { Badge, Card, EmptyState, ErrorState, inputCls, Notice, PageHeader, Pagination, runTone, TableSkeleton, Th } from "@/components/ui";
import { AutomationPanel } from "@/components/AutomationPanel";

const DEFAULTS = { status: "any", page: "1" };
type Resp = Page<Run & { logs: RunLog[] }> & { available: boolean; warnings: { code: string; message: string }[] };

export function RunsView() {
  const { values: v, set, queryString } = useQueryState(DEFAULTS);
  const { data, error, loading, reload } = useApi<Resp>(`/api/runs?${queryString}&pageSize=20`);
  const [openRow, setOpenRow] = useState<string | null>(null);
  return (
    <>
      <PageHeader title="Automation" subtitle="Run history from your Google Sheet · the daily run is scheduled on GitHub Actions at 9:00 AM IST" />
      <div className="mb-4 max-w-2xl"><AutomationPanel /></div>
      <div className="mb-3 space-y-2">{data?.warnings.map((w) => <Notice key={w.code}>{w.message}</Notice>)}</div>
      <Card>
        <div className="flex items-center justify-between gap-2 border-b border-line p-3">
          <h2 className="text-[13px] font-semibold">Run history</h2>
          <select aria-label="Filter by status" className={`${inputCls} w-auto`} value={v.status} onChange={(e) => set({ status: e.target.value })}><option value="any">All statuses</option><option value="success">Successful</option><option value="partial">Partial</option><option value="failed">Failed</option><option value="skipped">Skipped</option><option value="incomplete">Incomplete</option></select>
        </div>
        {error && !data ? <ErrorState message={error.message} onRetry={reload} /> : loading && !data ? <TableSkeleton cols={8} /> : data && !data.available ? <EmptyState title="Run History worksheet not found" text="Check GOOGLE_SHEET_ID and that the workbook has been migrated." /> : data && data.items.length === 0 ? <EmptyState title="No runs recorded" text="Runs appear here after the first execution." /> : data && (
          <>
            <div className={`overflow-x-auto ${loading ? "opacity-60" : ""}`}>
              <table className="w-full min-w-[1240px] text-[13px]">
                <thead className="border-b border-line bg-slate-50/70"><tr><Th label="" /><Th label="Run ID" /><Th label="Date" /><Th label="Start" /><Th label="End" /><Th label="Duration" /><Th label="Status" /><Th label="Fetched" /><Th label="Eligible added" /><Th label="Duplicates" /><Th label="Rejected" /><Th label="Companies researched" /><Th label="Contacts" /><Th label="Emails ✓" /><Th label="Phones ✓" /></tr></thead>
                <tbody className="divide-y divide-line">
                  {data.items.map((r) => {
                    const isOpen = openRow === r.runNo;
                    return (
                      <Fragment key={r.runNo + r.runId}>
                        <tr className="hover:bg-slate-50">
                          <td className="px-2 py-2.5"><button aria-label={isOpen ? "Hide details" : "Show details"} aria-expanded={isOpen} onClick={() => setOpenRow(isOpen ? null : r.runNo)} className="rounded p-1 text-muted hover:bg-slate-100">{isOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}</button></td>
                          <td className="whitespace-nowrap px-3 py-2.5 font-medium">{r.runId}</td><td className="whitespace-nowrap px-3 py-2.5 tabular">{dash(r.date)}</td>
                          <td className="whitespace-nowrap px-3 py-2.5 tabular" title="UTC">{dash(r.startTime)}</td><td className="whitespace-nowrap px-3 py-2.5 tabular" title="UTC">{dash(r.completion.slice(11) || "")}</td>
                          <td className="px-3 py-2.5 tabular">{duration(r.durationSeconds)}</td><td className="px-3 py-2.5"><Badge tone={runTone(r.status)} title={r.rawStatus}>{r.status}</Badge></td>
                          <td className="px-3 py-2.5 tabular">{n(r.fetched)}</td><td className="px-3 py-2.5 tabular">{n(r.eligibleAdded ?? r.newJobs)}</td><td className="px-3 py-2.5 tabular">{n(r.duplicatesRemoved)}</td><td className="px-3 py-2.5 tabular">{n(r.rejected)}</td>
                          <td className="px-3 py-2.5 tabular">{n(r.companiesResearched)}</td><td className="px-3 py-2.5 tabular">{n(r.contactsDiscovered)}</td><td className="px-3 py-2.5 tabular">{n(r.emailsVerified)}</td><td className="px-3 py-2.5 tabular">{n(r.phonesVerified)}</td>
                        </tr>
                        {isOpen && (
                          <tr><td colSpan={15} className="bg-slate-50/70 px-6 py-4 text-xs">
                            <dl className="grid gap-x-8 gap-y-2 sm:grid-cols-2">
                              <div><dt className="text-muted">Rejection reasons</dt><dd>{dash(r.rejectionReasons)}</dd></div><div><dt className="text-muted">Needs verification</dt><dd>{n(r.needsVerification)}</dd></div>
                              <div><dt className="text-muted">Research status</dt><dd>{dash(r.researchStatus)}</dd></div><div><dt className="text-muted">E-mail digest</dt><dd>{dash(r.emailStatus)}</dd></div>
                              <div className="sm:col-span-2"><dt className="text-muted">Errors</dt><dd>{r.errors ? `${r.errors} · ` : ""}{dash(r.errorSummary)}</dd></div>
                            </dl>
                            <h3 className="mb-1 mt-3 font-semibold">Run log</h3>
                            {r.logs.length === 0 ? <p className="text-muted">No per-source log lines were recorded.</p> : <ul className="max-h-60 space-y-1 overflow-y-auto font-mono text-[11px]">{r.logs.map((l, i) => <li key={i}><span className="text-muted">{l.type}</span> {l.source} <Badge tone={/fail|error/i.test(l.status) ? "bad" : "neutral"}>{l.status || "—"}</Badge> {l.message}</li>)}</ul>}
                          </td></tr>
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <Pagination page={data.page} pages={data.pages} total={data.total} pageSize={data.pageSize} onPage={(p) => set({ page: String(p) }, true)} />
          </>
        )}
      </Card>
    </>
  );
}
