import { Suspense } from "react";
import type { Metadata } from "next";
import { LoginForm } from "./LoginForm";
import { Logo } from "@/components/ui";

export const metadata: Metadata = { title: "Sign in" };

export default function LoginPage() {
  return (
    <main className="grid min-h-screen lg:grid-cols-[1.1fr_1fr]">
      <section className="hidden flex-col justify-between bg-nav p-10 text-white lg:flex">
        <Logo size={34} />
        <div>
          <h1 className="max-w-md text-3xl font-semibold leading-tight tracking-tight">Your automated job discovery and hiring intelligence workspace.</h1>
          <ul className="mt-6 space-y-2 text-sm text-slate-400">
            <li>Strictly eligible jobs only — experience, pay and company rules enforced.</li>
            <li>Hiring decision-makers found from free public sources.</li>
            <li>Every figure comes straight from your Google Sheet.</li>
          </ul>
        </div>
        <p className="text-xs text-slate-500">Private workspace · no public registration</p>
      </section>
      <section className="flex items-center justify-center px-6 py-12">
        <div className="w-full max-w-sm">
          <div className="mb-8 lg:hidden"><Logo dark={false} /></div>
          <h2 className="text-xl font-semibold tracking-tight">Sign in</h2>
          <p className="mt-1 text-sm text-muted">Administrator access only.</p>
          <Suspense><LoginForm /></Suspense>
        </div>
      </section>
    </main>
  );
}
