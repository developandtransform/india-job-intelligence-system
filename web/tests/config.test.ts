import { describe, expect, it } from "vitest";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const read = (p: string) => readFileSync(join(__dirname, "..", p), "utf8");
function* walk(d: string): Generator<string> { for (const f of readdirSync(d)) { const p = join(d, f); if (statSync(p).isDirectory()) yield* walk(p); else yield p; } }

describe("Vercel + deployment safety", () => {
  const vercel = JSON.parse(read("vercel.json"));
  it("is a Next.js project with no cron (no second scheduler)", () => {
    expect(vercel.framework).toBe("nextjs");
    expect(vercel.crons).toBeUndefined();
  });
  it("API functions stay short (the Python pipeline never runs on Vercel)", () => {
    expect(vercel.functions["src/app/api/**/*.ts"].maxDuration).toBeLessThanOrEqual(60);
  });
  it("the daily workflow still has the 9 AM IST cron and a mode input", () => {
    const wf = readFileSync(join(__dirname, "../../.github/workflows/daily_jobs.yml"), "utf8");
    expect(wf).toContain('cron: "30 3 * * *"');
    expect(wf).toMatch(/workflow_dispatch:[\s\S]*mode:/);
    expect(wf).toContain("ENABLE_SCHEDULED_PRODUCTION");
  });
});

describe("secrets hygiene", () => {
  it("no NEXT_PUBLIC_ variables anywhere in source or .env.example", () => {
    expect(read(".env.example")).not.toMatch(/^\s*NEXT_PUBLIC_\w+\s*=/m);
    for (const f of walk(join(__dirname, "../src"))) expect(readFileSync(f, "utf8"), f).not.toMatch(/NEXT_PUBLIC_/);
  });
  it(".env.example documents every variable and holds no values", () => {
    const text = read(".env.example");
    for (const k of ["DASHBOARD_PASSWORD_HASH", "DASHBOARD_PASSWORD", "SESSION_SECRET", "GOOGLE_SHEET_ID", "GOOGLE_SERVICE_ACCOUNT_JSON_BASE64", "GITHUB_OWNER", "GITHUB_REPO", "GITHUB_DISPATCH_TOKEN"]) {
      expect(text).toMatch(new RegExp(`^${k}=$`, "m"));
    }
  });
  it("secret env vars are only read in server-side lib/routes, never in client components", () => {
    for (const f of walk(join(__dirname, "../src"))) {
      const t = readFileSync(f, "utf8");
      if (/^\s*["']use client["']/.test(t)) expect(t, f).not.toMatch(/process\.env\.(SESSION_SECRET|GITHUB_DISPATCH_TOKEN|DASHBOARD_|GOOGLE_SERVICE)/);
    }
  });
  it("the Google client is read-only", () => {
    expect(read("src/lib/sheets/client.ts")).toContain("spreadsheets.readonly");
  });
  it("is git-ignored for env files", () => {
    expect(read(".gitignore")).toMatch(/\.env/);
  });
});
