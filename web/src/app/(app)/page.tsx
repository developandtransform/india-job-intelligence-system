"use client";
import Link from "next/link";
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Briefcase, Building2, CalendarPlus, Mail, Phone, Sparkles, Target, Users } from "lucide-react";
import { useApi } from "@/lib/client";
import { istDateTime, n } from "@/lib/format";
import { Badge, Card, CardHeader, EmptyState, ErrorState, matchTone, Notice, PageHeader, runTone, Skeleton } from "@/components/ui";
import { AutomationPanel } from "@/components/AutomationPanel";

type Slim = { runNo: string; runId: string; date: string; status: string; completion: string; errorSummary: string };
type Dash = {
  kpis: { totalEligibleJobs: number; discoveredToday: number; strong: number; possible: number; companies: number; decisionMakers: number; verifiedEmails: number; verifiedPhones: number; needsVerification: number; today: string };
  charts: { overTime: { date: string; jobs: number }[]; byFunction: { name: string; value: number }[]; byLocation: { name: string; value: number }[]; byMatch: { name: string; value: number }[]; bySalary: { name: string; value: number }[]; contactCoverage: { name: string; value: number }[] };
  recent: { jobs: { id: string; title: string; company: string; runDate: string; matchType: string; location: string }[]; contacts: { id: string; name: string; designation: string; company: string; lastResearched: string; verified: boolean }[] };
  automation: { lastRun: Slim | null; lastSuccess: Slim | null; problemRuns: Slim[]; available: boolean };
  dmAvailable: boolean; warnings: { code: string; message: string }[];
};

const PALETTE = ["#4f46e5", "#0ea5e9", "#10b981", "#f59e0b", "#ec4899", "#8b5cf6", "#14b8a6", "#94a3b8", "#64748b"];
const GRID = "#eef0f6";

function Kpi({ label, value, icon: Icon, hint }: { label: string; value: number; icon: typeof Briefcase; hint?: string }) {
  return (
    <Card className="p-4">
      <div className="flex items-center justify-between"><span className="text-xs font-medium text-muted">{label}</span><span className="rounded-lg bg-brand-soft p-1.5 text-brand"><Icon className="h-4 w-4" aria-hidden /></span></div>
      <div className="tabular mt-2 text-2xl font-semibold tracking-tight">{n(value)}</div>
      {hint && <div className="mt-0.5 text-[11px] text-muted">{hint}</div>}
    </Card>
  );
}

function ChartCard({ title, hint, children, empty }: { title: string; hint?: string; children: React.ReactNode; empty: boolean }) {
  return <Card><CardHeader title={title} hint={hint} />{empty ? <EmptyState title="No data yet" text="This chart fills in as eligible jobs are collected." /> : <div className="h-64 px-2 py-3" role="img" aria-label={title}>{children}</div>}</Card>;
}
const tip = { contentStyle: { borderRadius: 10, border: "1px solid #e5e7ef", fontSize: 12, boxShadow: "0 4px 12px rgba(15,23,42,.08)" } };

function Bars({ data, horizontal }: { data: { name: string; value: number }[]; horizontal?: boolean }) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={data} layout={horizontal ? "vertical" : "horizontal"} margin={{ left: horizontal ? 8 : 0, right: 12 }}>
        <CartesianGrid stroke={GRID} vertical={!horizontal} horizontal={!!horizontal ? false : true} />
        {horizontal ? <><XAxis type="number" tick={{ fontSize: 11 }} allowDecimals={false} /><YAxis type="category" dataKey="name" width={110} tick={{ fontSize: 11 }} /></> : <><XAxis dataKey="name" tick={{ fontSize: 11 }} interval={0} /><YAxis tick={{ fontSize: 11 }} allowDecimals={false} /></>}
        <Tooltip {...tip} cursor={{ fill: "#f5f6fa" }} />
        <Bar dataKey="value" radius={4}>{data.map((_, i) => <Cell key={i} fill={PALETTE[i % PALETTE.length]} />)}</Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

export default function Overview() {
  const { data, error, loading, reload } = useApi<Dash>("/api/dashboard");
  if (error && !data) return <><PageHeader title="Overview" /><Card><ErrorState message={error.message} onRetry={reload} /></Card></>;
  if (loading && !data) {
    return <><PageHeader title="Overview" subtitle="Loading live data from Google Sheets…" /><div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{Array.from({ length: 8 }).map((_, i) => <Skeleton key={i} className="h-24" />)}</div><div className="mt-4 grid gap-4 lg:grid-cols-2">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-72" />)}</div></>;
  }
  if (!data) return null;
  const { kpis: k, charts: c, recent, automation: a } = data;
  const empty = k.totalEligibleJobs === 0;
  return (
    <>
      <PageHeader title="Overview" subtitle={`Eligible jobs only · today is ${k.today} (IST)`} />
      <div className="mb-4 space-y-2">{data.warnings.map((w) => <Notice key={w.code}>{w.message}</Notice>)}</div>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Kpi label="Total eligible jobs" value={k.totalEligibleJobs} icon={Briefcase} hint={k.needsVerification ? `+ ${n(k.needsVerification)} awaiting verification` : undefined} />
        <Kpi label="Discovered today" value={k.discoveredToday} icon={CalendarPlus} />
        <Kpi label="Strong matches" value={k.strong} icon={Target} />
        <Kpi label="Possible matches" value={k.possible} icon={Sparkles} />
        <Kpi label="Companies represented" value={k.companies} icon={Building2} />
        <Kpi label="Decision-makers discovered" value={k.decisionMakers} icon={Users} />
        <Kpi label="Verified professional emails" value={k.verifiedEmails} icon={Mail} />
        <Kpi label="Verified business phones" value={k.verifiedPhones} icon={Phone} />
      </div>
      {empty && <div className="mt-4"><Card><EmptyState title="No eligible jobs in the sheet yet" text="Once the daily run (or a manual one) stores eligible jobs, every figure here fills in automatically." /></Card></div>}
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <ChartCard title="Jobs discovered over time" hint="By Run Date, last 30 days (IST)" empty={empty}>
          <ResponsiveContainer width="100%" height="100%"><LineChart data={c.overTime} margin={{ left: 0, right: 12 }}><CartesianGrid stroke={GRID} vertical={false} /><XAxis dataKey="date" tickFormatter={(d: string) => d.slice(5)} tick={{ fontSize: 11 }} minTickGap={24} /><YAxis allowDecimals={false} tick={{ fontSize: 11 }} /><Tooltip {...tip} /><Line type="monotone" dataKey="jobs" stroke="#4f46e5" strokeWidth={2} dot={false} /></LineChart></ResponsiveContainer>
        </ChartCard>
        <ChartCard title="Jobs by category" hint="Function / role family" empty={empty || c.byFunction.length === 0}><Bars data={c.byFunction} horizontal /></ChartCard>
        <ChartCard title="Jobs by location" hint="City" empty={empty || c.byLocation.length === 0}><Bars data={c.byLocation} horizontal /></ChartCard>
        <ChartCard title="Jobs by match type" empty={c.byMatch.every((x) => x.value === 0)}>
          <ResponsiveContainer width="100%" height="100%"><PieChart><Pie data={c.byMatch.filter((x) => x.value > 0)} dataKey="value" nameKey="name" innerRadius={56} outerRadius={88} paddingAngle={2}>{c.byMatch.filter((x) => x.value > 0).map((_, i) => <Cell key={i} fill={PALETTE[i % PALETTE.length]} />)}</Pie><Tooltip {...tip} /></PieChart></ResponsiveContainer>
          <ul className="-mt-1 flex flex-wrap justify-center gap-x-4 gap-y-1 text-[11px] text-muted">{c.byMatch.filter((x) => x.value > 0).map((x, i) => <li key={x.name} className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full" style={{ background: PALETTE[i % PALETTE.length] }} />{x.name} · {n(x.value)}</li>)}</ul>
        </ChartCard>
        <ChartCard title="Jobs by salary range" hint="Fixed CTC, LPA (internships grouped separately)" empty={empty || c.bySalary.length === 0}><Bars data={c.bySalary} /></ChartCard>
        <ChartCard title="Decision-maker contact coverage" hint="Companies with eligible jobs" empty={!data.dmAvailable || c.contactCoverage.every((x) => x.value === 0)}><Bars data={c.contactCoverage} /></ChartCard>
      </div>
      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-1"><CardHeader title="Latest discovered jobs" right={<Link href="/jobs" className="text-xs font-medium text-brand">View all</Link>} />
          {recent.jobs.length === 0 ? <EmptyState title="No jobs yet" /> : <ul className="divide-y divide-line">{recent.jobs.map((j) => <li key={j.id}><Link href={`/jobs?id=${encodeURIComponent(j.id)}`} className="block px-5 py-3 hover:bg-slate-50"><div className="truncate text-[13px] font-medium">{j.title}</div><div className="mt-0.5 flex items-center gap-2 text-xs text-muted"><span className="truncate">{j.company}</span><Badge tone={matchTone(j.matchType)}>{j.matchType}</Badge><span className="ml-auto tabular">{j.runDate || "—"}</span></div></Link></li>)}</ul>}
        </Card>
        <Card><CardHeader title="Recent contact discoveries" right={<Link href="/decision-makers" className="text-xs font-medium text-brand">View all</Link>} />
          {recent.contacts.length === 0 ? <EmptyState title={data.dmAvailable ? "No contacts discovered yet" : "Decision Makers worksheet not found"} text={data.dmAvailable ? "Contact research runs as part of the daily automation." : "Run python main.py upgrade-sheet to add it."} /> : <ul className="divide-y divide-line">{recent.contacts.map((p) => <li key={p.id}><Link href={`/decision-makers?id=${encodeURIComponent(p.id)}`} className="block px-5 py-3 hover:bg-slate-50"><div className="truncate text-[13px] font-medium">{p.name}</div><div className="mt-0.5 flex items-center gap-2 text-xs text-muted"><span className="truncate">{p.designation} · {p.company}</span><span className="ml-auto tabular">{p.lastResearched || "—"}</span></div></Link></li>)}</ul>}
        </Card>
        <div className="space-y-4">
          <AutomationPanel />
          <Card><CardHeader title="Run status" right={<Link href="/runs" className="text-xs font-medium text-brand">History</Link>} />
            <div className="space-y-3 p-5 text-xs">
              {!a.available ? <p className="text-muted">Run History worksheet not found.</p> : <>
                <div className="flex items-center justify-between"><span className="text-muted">Last run</span>{a.lastRun ? <span className="flex items-center gap-2"><Badge tone={runTone(a.lastRun.status)}>{a.lastRun.status}</Badge>{a.lastRun.date}</span> : "—"}</div>
                <div className="flex items-center justify-between"><span className="text-muted">Last successful run</span>{a.lastSuccess ? <span>{a.lastSuccess.date} {a.lastSuccess.completion ? `· ${istDateTime(a.lastSuccess.completion.replace(" ", "T") + "Z")}` : ""}</span> : "—"}</div>
                <div><span className="text-muted">Failed / incomplete runs</span>{a.problemRuns.length === 0 ? <p className="mt-1 font-medium text-ok">None recently</p> : <ul className="mt-1 space-y-1">{a.problemRuns.map((r) => <li key={r.runNo} className="flex items-center gap-2"><Badge tone={runTone(r.status)}>{r.status}</Badge><span>{r.date}</span><span className="truncate text-muted" title={r.errorSummary}>{r.errorSummary}</span></li>)}</ul>}</div>
              </>}
            </div>
          </Card>
        </div>
      </div>
    </>
  );
}
