"use client";
import { useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { apiFetch, ApiFail } from "@/lib/client";
import { Button, Field, inputCls } from "@/components/ui";

export function LoginForm() {
  const router = useRouter();
  const next = useSearchParams().get("next");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true); setError("");
    try {
      await apiFetch("/api/auth/login", { method: "POST", body: { username: String(f.get("username")), password: String(f.get("password")) } });
      router.replace(next && next.startsWith("/") && !next.startsWith("//") ? next : "/");
      router.refresh();
    } catch (err) { setError(err instanceof ApiFail ? err.message : "Could not sign in."); setBusy(false); }
  }
  return (
    <form onSubmit={submit} className="mt-6 space-y-4" noValidate>
      <Field label="Username"><input name="username" autoComplete="username" required defaultValue="admin" className={inputCls} /></Field>
      <Field label="Password"><input name="password" type="password" autoComplete="current-password" required className={inputCls} /></Field>
      {error && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-xs text-bad">{error}</p>}
      <Button type="submit" variant="primary" loading={busy} className="w-full">Sign in</Button>
    </form>
  );
}
