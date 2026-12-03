"use client";
import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Check, ChevronLeft, ChevronRight, Copy, Inbox, Loader2, X } from "lucide-react";
import { hostOf, safeUrl } from "@/lib/format";

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");

export function Logo({ size = 28, dark = true }: { size?: number; dark?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="8" fill="#4f46e5" /><path d="M9 22V10h3v12H9Zm6-12h3.2l3.8 7V10h3v12h-3.1L18 15v7h-3V10Z" fill="#fff" /></svg>
      <div className="leading-tight">
        <div className={cx("text-[15px] font-semibold tracking-tight", dark ? "text-white" : "text-ink")}>India Job Intelligence</div>
      </div>
    </div>
  );
}

export function Card({ className, children }: { className?: string; children: React.ReactNode }) {
  return <section className={cx("rounded-2xl border border-line bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]", className)}>{children}</section>;
}
export function CardHeader({ title, hint, right }: { title: string; hint?: string; right?: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 border-b border-line px-5 py-3.5">
      <div><h2 className="text-[13px] font-semibold text-ink">{title}</h2>{hint && <p className="mt-0.5 text-xs text-muted">{hint}</p>}</div>
      {right}
    </div>
  );
}

const TONES = {
  neutral: "bg-slate-100 text-slate-700", brand: "bg-brand-soft text-brand", ok: "bg-emerald-50 text-emerald-700",
  warn: "bg-amber-50 text-amber-800", bad: "bg-red-50 text-red-700", info: "bg-sky-50 text-sky-700",
} as const;
export type Tone = keyof typeof TONES;
export function Badge({ tone = "neutral", children, title }: { tone?: Tone; children: React.ReactNode; title?: string }) {
  return <span title={title} className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-medium", TONES[tone])}>{children}</span>;
}
export const matchTone = (m: string): Tone => (m === "Strong" ? "ok" : m === "Possible" ? "brand" : m === "Paid Internship" ? "info" : m === "Needs Verification" ? "warn" : "neutral");
export const runTone = (s: string): Tone => (s === "success" ? "ok" : s === "failed" ? "bad" : s === "partial" || s === "incomplete" ? "warn" : "neutral");
export const verifyTone = (v: string): Tone => (/^Email & Phone Verified|^Verified/.test(v) ? "ok" : /Verified/.test(v) && !/Unverified/.test(v) ? "ok" : v === "Unverified" ? "warn" : "neutral");

export function Button({ variant = "secondary", className, loading, children, ...rest }: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "danger" | "ghost"; loading?: boolean }) {
  const v = {
    primary: "bg-brand text-white hover:bg-indigo-700 disabled:bg-indigo-300", secondary: "border border-line bg-white text-ink hover:bg-slate-50 disabled:text-slate-400",
    danger: "bg-red-600 text-white hover:bg-red-700 disabled:bg-red-300", ghost: "text-muted hover:bg-slate-100 hover:text-ink",
  }[variant];
  return (
    <button {...rest} disabled={rest.disabled || loading} className={cx("inline-flex h-9 items-center justify-center gap-2 rounded-lg px-3.5 text-[13px] font-medium transition-colors disabled:cursor-not-allowed", v, className)}>
      {loading && <Loader2 className="h-4 w-4 animate-spin" aria-hidden />}{children}
    </button>
  );
}

export const Skeleton = ({ className }: { className?: string }) => <div aria-hidden className={cx("skeleton", className)} />;

export function EmptyState({ title, text, action }: { title: string; text?: string; action?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
      <div className="mb-3 rounded-full bg-slate-100 p-3 text-slate-400"><Inbox className="h-5 w-5" aria-hidden /></div>
      <p className="text-sm font-medium text-ink">{title}</p>
      {text && <p className="mt-1 max-w-md text-xs leading-relaxed text-muted">{text}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}
export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-center px-6 py-12 text-center">
      <div className="mb-3 rounded-full bg-red-50 p-3 text-bad"><AlertTriangle className="h-5 w-5" aria-hidden /></div>
      <p className="text-sm font-medium">Could not load this data</p>
      <p className="mt-1 max-w-md text-xs text-muted">{message}</p>
      {onRetry && <Button className="mt-4" onClick={onRetry}>Try again</Button>}
    </div>
  );
}
export function Notice({ tone = "warn", children }: { tone?: "warn" | "info"; children: React.ReactNode }) {
  return <div role="note" className={cx("flex items-start gap-2 rounded-xl border px-3.5 py-2.5 text-xs leading-relaxed", tone === "warn" ? "border-amber-200 bg-amber-50 text-amber-900" : "border-sky-200 bg-sky-50 text-sky-900")}><AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden /><div className="min-w-0 flex-1">{children}</div></div>;
}

export function CopyButton({ value, label }: { value: string; label: string }) {
  const [done, setDone] = useState(false);
  if (!value) return null;
  return (
    <button type="button" aria-label={`Copy ${label}`} title={`Copy ${label}`} className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-ink"
      onClick={async () => { try { await navigator.clipboard.writeText(value); setDone(true); setTimeout(() => setDone(false), 1500); } catch { /* clipboard blocked */ } }}>
      {done ? <Check className="h-3.5 w-3.5 text-ok" aria-hidden /> : <Copy className="h-3.5 w-3.5" aria-hidden />}
    </button>
  );
}

export function ExtLink({ href, children }: { href: string; children?: React.ReactNode }) {
  const u = safeUrl(href);
  if (!u) return <span className="text-muted">{href || "—"}</span>;
  return <a href={u} target="_blank" rel="noopener noreferrer nofollow" className="break-all text-brand hover:underline">{children ?? hostOf(u)}</a>;
}

/** A labelled contact value (mailto / tel / link) with a copy button; shows "—" when missing. */
export function ContactValue({ kind, value }: { kind: "email" | "phone" | "linkedin"; value: string }) {
  if (!value) return <span className="text-muted">—</span>;
  const href = kind === "email" ? `mailto:${value}` : kind === "phone" ? `tel:${value.replace(/\s/g, "")}` : safeUrl(value);
  return (
    <span className="inline-flex items-center gap-1">
      {href ? <a href={href} {...(kind === "linkedin" ? { target: "_blank", rel: "noopener noreferrer nofollow" } : {})} className="break-all text-brand hover:underline">{kind === "linkedin" ? "LinkedIn profile" : value}</a> : <span>{value}</span>}
      <CopyButton value={value} label={kind} />
    </span>
  );
}

export function Pagination({ page, pages, total, pageSize, onPage }: { page: number; pages: number; total: number; pageSize: number; onPage: (p: number) => void }) {
  const from = total === 0 ? 0 : (page - 1) * pageSize + 1, to = Math.min(total, page * pageSize);
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-4 py-3 text-xs text-muted">
      <span className="tabular">{from.toLocaleString("en-IN")}–{to.toLocaleString("en-IN")} of {total.toLocaleString("en-IN")}</span>
      <div className="flex items-center gap-1">
        <Button variant="secondary" className="h-8 px-2" aria-label="Previous page" disabled={page <= 1} onClick={() => onPage(page - 1)}><ChevronLeft className="h-4 w-4" aria-hidden /></Button>
        <span className="px-2 tabular">Page {page} / {pages}</span>
        <Button variant="secondary" className="h-8 px-2" aria-label="Next page" disabled={page >= pages} onClick={() => onPage(page + 1)}><ChevronRight className="h-4 w-4" aria-hidden /></Button>
      </div>
    </div>
  );
}

function useDialogKeys(open: boolean, onClose: () => void, ref: React.RefObject<HTMLElement | null>) {
  useEffect(() => {
    if (!open) return;
    const prev = document.activeElement as HTMLElement | null;
    ref.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => { document.removeEventListener("keydown", onKey); document.body.style.overflow = ""; prev?.focus?.(); };
  }, [open, onClose, ref]);
}

export function Drawer({ open, onClose, title, subtitle, children }: { open: boolean; onClose: () => void; title: string; subtitle?: string; children: React.ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useDialogKeys(open, onClose, ref);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div className="absolute inset-0 bg-slate-900/40" onClick={onClose} aria-hidden />
      <div ref={ref} role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} className="relative flex h-full w-full max-w-[720px] flex-col bg-white shadow-2xl outline-none">
        <div className="flex items-start justify-between gap-3 border-b border-line px-5 py-4">
          <div className="min-w-0"><h2 className="truncate text-base font-semibold">{title}</h2>{subtitle && <p className="mt-0.5 truncate text-xs text-muted">{subtitle}</p>}</div>
          <button aria-label="Close" onClick={onClose} className="rounded-lg p-1.5 text-muted hover:bg-slate-100"><X className="h-5 w-5" aria-hidden /></button>
        </div>
        <div className="flex-1 overflow-y-auto px-5 py-5">{children}</div>
      </div>
    </div>
  );
}

export function Modal({ open, onClose, title, children, footer }: { open: boolean; onClose: () => void; title: string; children: React.ReactNode; footer?: React.ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useDialogKeys(open, onClose, ref);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-slate-900/50" onClick={onClose} aria-hidden />
      <div ref={ref} role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} className="relative w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl outline-none">
        <h2 className="text-base font-semibold">{title}</h2>
        <div className="mt-3 text-sm text-slate-600">{children}</div>
        {footer && <div className="mt-5 flex justify-end gap-2">{footer}</div>}
      </div>
    </div>
  );
}

export function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <label className="flex min-w-0 flex-col gap-1 text-xs font-medium text-slate-600">{label}{children}</label>;
}
export const inputCls = "h-9 w-full rounded-lg border border-line bg-white px-3 text-[13px] text-ink placeholder:text-slate-400 focus:border-brand";

export function DL({ rows }: { rows: [string, React.ReactNode][] }) {
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
      {rows.map(([k, v]) => (
        <div key={k} className="min-w-0"><dt className="text-[11px] font-medium uppercase tracking-wide text-muted">{k}</dt><dd className="mt-0.5 break-words text-[13px]">{v === "" || v === null || v === undefined ? <span className="text-muted">—</span> : v}</dd></div>
      ))}
    </dl>
  );
}
export const SectionTitle = ({ children }: { children: React.ReactNode }) => <h3 className="mb-3 mt-6 border-b border-line pb-2 text-xs font-semibold uppercase tracking-wide text-muted first:mt-0">{children}</h3>;

export function PageHeader({ title, subtitle, right }: { title: string; subtitle?: string; right?: React.ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div><h1 className="text-xl font-semibold tracking-tight">{title}</h1>{subtitle && <p className="mt-0.5 text-[13px] text-muted">{subtitle}</p>}</div>
      {right}
    </div>
  );
}

/** Sortable column header button */
export function Th({ label, sortKey, sort, dir, onSort, className }: { label: string; sortKey?: string; sort?: string; dir?: string; onSort?: (k: string) => void; className?: string }) {
  const active = sortKey && sort === sortKey;
  return (
    <th scope="col" aria-sort={active ? (dir === "asc" ? "ascending" : "descending") : undefined} className={cx("whitespace-nowrap px-3 py-2.5 text-left text-[11px] font-semibold uppercase tracking-wide text-muted", className)}>
      {sortKey && onSort ? <button className="inline-flex items-center gap-1 hover:text-ink" onClick={() => onSort(sortKey)}>{label}<span aria-hidden className={active ? "text-brand" : "text-slate-300"}>{active ? (dir === "asc" ? "↑" : "↓") : "↕"}</span></button> : label}
    </th>
  );
}
export function TableSkeleton({ rows = 8, cols = 6 }: { rows?: number; cols?: number }) {
  return <div className="space-y-2 p-4" aria-busy="true" aria-label="Loading">{Array.from({ length: rows }).map((_, i) => <div key={i} className="flex gap-3">{Array.from({ length: cols }).map((__, j) => <Skeleton key={j} className="h-6 flex-1" />)}</div>)}</div>;
}
