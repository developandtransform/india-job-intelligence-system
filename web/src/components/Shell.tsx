"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Building2, Contact, Gauge, History, LogOut, Menu, RefreshCw, Briefcase, X } from "lucide-react";
import { apiFetch, ApiFail, SessionProvider, setCsrf, ToastProvider, useApi, useToast, type SessionInfo } from "@/lib/client";
import { ago } from "@/lib/format";
import { Button, cx, Logo, Skeleton } from "@/components/ui";

const NAV = [
  { href: "/", label: "Overview", icon: Gauge }, { href: "/jobs", label: "Jobs", icon: Briefcase },
  { href: "/decision-makers", label: "Decision Makers", icon: Contact }, { href: "/companies", label: "Companies", icon: Building2 },
  { href: "/runs", label: "Automation", icon: History },
];

function Nav({ onNavigate }: { onNavigate?: () => void }) {
  const path = usePathname();
  return (
    <nav aria-label="Main" className="flex flex-col gap-0.5">
      {NAV.map(({ href, label, icon: Icon }) => {
        const active = href === "/" ? path === "/" : path.startsWith(href);
        return (
          <Link key={href} href={href} onClick={onNavigate} aria-current={active ? "page" : undefined}
            className={cx("flex items-center gap-3 rounded-lg px-3 py-2 text-[13px] font-medium transition-colors", active ? "bg-white/10 text-white" : "text-slate-400 hover:bg-white/5 hover:text-white")}>
            <Icon className="h-4 w-4" aria-hidden />{label}
          </Link>
        );
      })}
    </nav>
  );
}

function Sidebar({ onNavigate, user, onLogout }: { onNavigate?: () => void; user: string; onLogout: () => void }) {
  return (
    <div className="flex h-full flex-col bg-nav px-3 py-4">
      <div className="px-2 pb-5"><Logo /><p className="mt-2 text-[11px] leading-snug text-slate-500">Your automated job discovery and hiring intelligence workspace.</p></div>
      <Nav onNavigate={onNavigate} />
      <div className="mt-auto rounded-xl bg-nav-2 p-3">
        <p className="truncate text-xs font-medium text-slate-200">{user}</p>
        <p className="text-[11px] text-slate-500">Private admin session</p>
        <button onClick={onLogout} className="mt-2 inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-white"><LogOut className="h-3.5 w-3.5" aria-hidden />Sign out</button>
      </div>
    </div>
  );
}

function RefreshBar() {
  const toast = useToast();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [stamp, setStamp] = useState<number | null>(null);
  const [, force] = useState(0);
  useEffect(() => { const t = setInterval(() => force((x) => x + 1), 15000); return () => clearInterval(t); }, []);
  useEffect(() => { const h = (e: Event) => setStamp((e as CustomEvent<number>).detail); window.addEventListener("ijis:fetched", h); return () => window.removeEventListener("ijis:fetched", h); }, []);
  async function refresh() {
    setBusy(true);
    try {
      const r = await apiFetch<{ fetchedAt: number }>("/api/refresh", { method: "POST", body: {} });
      setStamp(r.fetchedAt);
      window.dispatchEvent(new Event("ijis:reload"));
      toast({ kind: "ok", text: "Data re-read from Google Sheets." });
      router.refresh();
    } catch (e) { toast({ kind: "error", text: e instanceof ApiFail ? e.message : "Refresh failed." }); } finally { setBusy(false); }
  }
  return (
    <div className="flex items-center gap-3 text-xs text-muted">
      <span className="hidden sm:inline">{stamp ? `Data read ${ago(stamp)}` : "Live from Google Sheets"}</span>
      <Button onClick={refresh} loading={busy} className="h-8" aria-label="Refresh data from Google Sheets"><RefreshCw className="h-3.5 w-3.5" aria-hidden />Refresh</Button>
    </div>
  );
}

export function Shell({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const { data, error, loading } = useApi<SessionInfo>("/api/auth/session");
  useEffect(() => { if (data) setCsrf(data.csrf); }, [data]);
  async function logout() {
    try { await apiFetch("/api/auth/logout", { method: "POST", body: {} }); } catch { /* cookie may already be gone */ }
    router.replace("/login");
  }
  if (error && error.status !== 401) return <div className="grid min-h-screen place-items-center p-6 text-center text-sm"><div><p className="font-medium">Could not start the dashboard</p><p className="mt-1 text-muted">{error.message}</p></div></div>;
  if (loading || !data) return <div className="grid min-h-screen place-items-center"><Skeleton className="h-10 w-48" /></div>;
  setCsrf(data.csrf);
  return (
    <SessionProvider value={data}>
      <ToastProvider>
        <div className="min-h-screen lg:grid lg:grid-cols-[240px_1fr]">
          <aside className="sticky top-0 hidden h-screen lg:block"><Sidebar user={data.user} onLogout={logout} /></aside>
          {open && (
            <div className="fixed inset-0 z-40 lg:hidden"><div className="absolute inset-0 bg-slate-900/50" onClick={() => setOpen(false)} aria-hidden />
              <div className="relative h-full w-[260px]"><Sidebar user={data.user} onLogout={logout} onNavigate={() => setOpen(false)} />
                <button aria-label="Close menu" onClick={() => setOpen(false)} className="absolute right-3 top-4 text-slate-400"><X className="h-5 w-5" /></button></div></div>
          )}
          <div className="min-w-0">
            <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-3 border-b border-line bg-white/90 px-4 backdrop-blur sm:px-6">
              <button className="rounded-lg p-1.5 text-ink hover:bg-slate-100 lg:hidden" aria-label="Open menu" onClick={() => setOpen(true)}><Menu className="h-5 w-5" /></button>
              <div className="hidden text-xs text-muted lg:block">Google Sheets is the source of truth · automation runs on GitHub Actions</div>
              <RefreshBar />
            </header>
            <main className="mx-auto w-full max-w-[1400px] px-4 py-6 sm:px-6">{children}</main>
          </div>
        </div>
      </ToastProvider>
    </SessionProvider>
  );
}
