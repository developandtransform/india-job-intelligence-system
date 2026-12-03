"use client";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

// ------------------------------------------------------------------ session (CSRF token kept in memory only)
export type SessionInfo = { user: string; csrf: string; expiresAt: number; dispatchConfigured: boolean };
const SessionCtx = createContext<SessionInfo | null>(null);
export const useSession = () => useContext(SessionCtx);
export const SessionProvider = SessionCtx.Provider;

export class ApiFail extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

let csrfToken = "";
export const setCsrf = (t: string) => { csrfToken = t; };

export async function apiFetch<T>(url: string, init?: { method?: string; body?: unknown; signal?: AbortSignal }): Promise<T> {
  const method = init?.method ?? "GET";
  const res = await fetch(url, {
    method, signal: init?.signal, credentials: "same-origin",
    headers: { ...(init?.body !== undefined ? { "Content-Type": "application/json" } : {}), ...(method !== "GET" ? { "x-csrf-token": csrfToken } : {}) },
    body: init?.body !== undefined ? JSON.stringify(init.body) : undefined,
  });
  const data = await res.json().catch(() => null);
  if (res.status === 401 && typeof window !== "undefined" && !url.includes("/auth/")) window.location.href = "/login";
  if (!res.ok) throw new ApiFail(res.status, data?.error?.code ?? "error", data?.error?.message ?? `Request failed (${res.status}).`);
  return data as T;
}

export function useReloadNonce(): number {
  const [n, setN] = useState(0);
  useEffect(() => { const h = () => setN((x) => x + 1); window.addEventListener("ijis:reload", h); return () => window.removeEventListener("ijis:reload", h); }, []);
  return n;
}

export type ApiState<T> = { data: T | null; error: ApiFail | null; loading: boolean; reload: () => void };
/** Fetch a JSON endpoint; refetches when `url` changes (null = idle). Stale data stays visible while reloading. */
export function useApi<T>(url: string | null): ApiState<T> {
  const nonce = useReloadNonce();
  const [state, set] = useState<{ data: T | null; error: ApiFail | null; loading: boolean }>({ data: null, error: null, loading: !!url });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!url) return;
    const ctl = new AbortController();
    set((s) => ({ ...s, loading: true, error: null }));
    apiFetch<T>(url, { signal: ctl.signal })
      .then((data) => {
        set({ data, error: null, loading: false });
        const at = (data as { fetchedAt?: unknown } | null)?.fetchedAt;
        if (typeof at === "number") window.dispatchEvent(new CustomEvent("ijis:fetched", { detail: at }));
      })
      .catch((e) => { if (!ctl.signal.aborted) set((s) => ({ data: s.data, error: e instanceof ApiFail ? e : new ApiFail(0, "network", "Network error."), loading: false })); });
    return () => ctl.abort();
  }, [url, tick, nonce]);
  return { ...state, reload: useCallback(() => setTick((t) => t + 1), []) };
}

// ------------------------------------------------------------------ URL-synced filter state
export function useQueryState<T extends Record<string, string>>(defaults: T) {
  const sp = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const values = useMemo(() => {
    const o: Record<string, string> = { ...defaults };
    sp.forEach((v, k) => { if (k in defaults) o[k] = v; });
    return o as T;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sp]);
  const set = useCallback((patch: Partial<T>, keepPage = false) => {
    const next = new URLSearchParams(sp.toString());
    for (const [k, v] of Object.entries(patch)) { if (v === undefined || v === "" || v === defaults[k]) next.delete(k); else next.set(k, v as string); }
    if (!keepPage && !("page" in patch)) next.delete("page");
    const qs = next.toString();
    router.replace(qs ? `${path}?${qs}` : path, { scroll: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sp, path, router]);
  const queryString = useMemo(() => {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(values)) if (v !== "" && k !== "id") q.set(k, v);
    return q.toString();
  }, [values]);
  return { values, set, queryString };
}

export function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  const t = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => { t.current = setTimeout(() => setV(value), ms); return () => clearTimeout(t.current); }, [value, ms]);
  return v;
}

// ------------------------------------------------------------------ toasts
type Toast = { id: number; kind: "ok" | "error" | "info"; text: string; href?: string };
const ToastCtx = createContext<(t: Omit<Toast, "id">) => void>(() => {});
export const useToast = () => useContext(ToastCtx);
export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((t: Omit<Toast, "id">) => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x.slice(-3), { ...t, id }]);
    setTimeout(() => setItems((x) => x.filter((i) => i.id !== id)), 8000);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed bottom-4 right-4 z-[60] flex w-[min(92vw,380px)] flex-col gap-2">
        {items.map((t) => (
          <div key={t.id} role="status" className={`pointer-events-auto rounded-xl border bg-white p-3 text-sm shadow-lg ${t.kind === "error" ? "border-red-200" : t.kind === "ok" ? "border-emerald-200" : "border-line"}`}>
            <span className={t.kind === "error" ? "text-bad" : t.kind === "ok" ? "text-ok" : "text-ink"}>{t.text}</span>
            {t.href && <a className="ml-2 font-medium text-brand underline" href={t.href} target="_blank" rel="noopener noreferrer">Open on GitHub ↗</a>}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}
