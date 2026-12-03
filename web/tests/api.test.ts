import { beforeEach, describe, expect, it, vi } from "vitest";
import { anon, authed, fixtureDataset, setEnv } from "./helpers";
import { resetLimiters } from "@/lib/ratelimit";

let ds = fixtureDataset();
vi.mock("@/lib/data", async (orig) => ({ ...(await orig<typeof import("@/lib/data")>()), getDataset: vi.fn(async () => ds), cacheAgeSeconds: () => 3, clearCache: vi.fn() }));

import { GET as jobs } from "@/app/api/jobs/route";
import { GET as jobById } from "@/app/api/jobs/[id]/route";
import { GET as dms } from "@/app/api/decision-makers/route";
import { GET as companies } from "@/app/api/companies/route";
import { GET as companyById } from "@/app/api/companies/[id]/route";
import { GET as runs } from "@/app/api/runs/route";
import { GET as dashboard } from "@/app/api/dashboard/route";
import { GET as health } from "@/app/api/health/route";
import { POST as refresh } from "@/app/api/refresh/route";

type Ctx = never;
const c = (id = "x") => ({ params: Promise.resolve({ id }) }) as Ctx;
const call = async (h: unknown, path: string, id?: string) => (h as (r: unknown, c: unknown) => Promise<Response>)(await authed(path), id ? c(id) : undefined);

beforeEach(() => { setEnv(); resetLimiters(); ds = fixtureDataset(); });

describe("every data API requires a session", () => {
  const cases: [string, unknown, string?][] = [["/api/jobs", jobs], ["/api/jobs/J1", jobById, "J1"], ["/api/decision-makers", dms], ["/api/companies", companies], ["/api/runs", runs], ["/api/dashboard", dashboard], ["/api/companies/x", companyById, "x"]];
  for (const [path, h, id] of cases) it(`401 ${path}`, async () => {
    const res = await (h as (r: unknown, c: unknown) => Promise<Response>)(anon(path), id ? c(id) : undefined);
    expect(res.status).toBe(401);
  });
  it("401 refresh", async () => { expect((await (refresh as unknown as (r: unknown, c: unknown) => Promise<Response>)(anon("/api/refresh", "POST"), undefined)).status).toBe(401); });
});

describe("jobs filtering", () => {
  const ids = async (qs: string) => ((await (await call(jobs, `/api/jobs?${qs}`)).json()).items as { id: string }[]).map((j) => j.id);
  it("default shows eligible only, newest Run Date first, falling back to First Seen", async () => {
    expect(await ids("")).toEqual(["J1", "J2", "J3"]);
  });
  it("filters by match type", async () => {
    expect(await ids("match=strong")).toEqual(["J1"]);
    expect(await ids("match=internship")).toEqual(["J3"]);
    expect(await ids("match=verification")).toEqual(["J4"]);
    expect((await ids("match=any")).sort()).toEqual(["J1", "J2", "J3", "J4"]);
  });
  it("filters by run date range", async () => {
    expect(await ids("runDateFrom=2026-11-25")).toEqual(["J1"]);
    expect(await ids("runDateFrom=2026-11-01&runDateTo=2026-11-15")).toEqual(["J3"]);
  });
  it("filters by contact availability and verification", async () => {
    expect(await ids("contact=email")).toEqual(["J1"]);
    expect(await ids("contact=phone")).toEqual(["J2"]);
    expect(await ids("contact=verified")).toEqual(["J1"]);
  });
  it("searches, sorts and paginates", async () => {
    expect(await ids("q=intern")).toEqual(["J3"]);
    expect(await ids("sort=title&dir=asc")).toEqual(["J2", "J3", "J1"]);
    const body = await (await call(jobs, "/api/jobs?pageSize=2&page=2")).json();
    expect(body.items).toHaveLength(1); expect(body.total).toBe(3); expect(body.pages).toBe(2);
  });
  it("salary filter", async () => { expect(await ids("salaryMin=8")).toEqual(["J1"]); });
  it("rejects invalid params with 400", async () => {
    expect((await call(jobs, "/api/jobs?match=bogus")).status).toBe(400);
    expect((await call(jobs, "/api/jobs?pageSize=9999")).status).toBe(400);
    expect((await call(jobs, "/api/jobs?runDateFrom=notadate")).status).toBe(400);
  });
  it("list omits description, detail 404s unknown id", async () => {
    const body = await (await call(jobs, "/api/jobs")).json();
    expect(body.items[0]).not.toHaveProperty("description");
    expect((await call(jobById, "/api/jobs/NOPE", "NOPE")).status).toBe(404);
    expect((await call(jobById, "/api/jobs/J1", "J1")).status).toBe(200);
  });
  it("works when the Decision Makers tab is missing", async () => {
    ds = fixtureDataset({ dm: false });
    const body = await (await call(jobs, "/api/jobs")).json();
    expect(body.dmAvailable).toBe(false);
    expect(body.warnings.map((w: { code: string }) => w.code)).toContain("missing_dm_tab");
    expect(body.items.length).toBe(3);
  });
});

describe("decision makers, companies, runs, dashboard", () => {
  it("filters contacts", async () => {
    const all = await (await call(dms, "/api/decision-makers")).json();
    expect(all.total).toBe(2);
    expect((await (await call(dms, "/api/decision-makers?hasEmail=true")).json()).items.map((c: { id: string }) => c.id)).toEqual(["DM-1"]);
    expect((await (await call(dms, "/api/decision-makers?verification=verified")).json()).total).toBe(1);
    expect((await (await call(dms, "/api/decision-makers?designation=hr")).json()).items[0].id).toBe("DM-2");
    expect((await call(dms, "/api/decision-makers?verification=zzz")).status).toBe(400);
  });
  it("reports dmAvailable=false instead of failing", async () => {
    ds = fixtureDataset({ dm: false });
    const body = await (await call(dms, "/api/decision-makers")).json();
    expect(body.dmAvailable).toBe(false); expect(body.items).toEqual([]);
  });
  it("companies list and detail", async () => {
    const body = await (await call(companies, "/api/companies")).json();
    expect(body.items.map((x: { name: string }) => x.name)).toContain("Acme");
    const acme = body.items.find((x: { name: string }) => x.name === "Acme");
    expect(acme.eligibleJobs).toBe(1);
    const d = await call(companyById, `/api/companies/${encodeURIComponent(acme.id)}`, acme.id);
    expect(d.status).toBe(200);
    expect((await call(companyById, "/api/companies/none", "none")).status).toBe(404);
  });
  it("runs hide source log lines from the run list but attach them", async () => {
    const body = await (await call(runs, "/api/runs")).json();
    expect(body.total).toBe(1); expect(body.items[0].status).toBe("success");
    expect(body.items[0].logs.length).toBe(1);
    expect((await (await call(runs, "/api/runs?status=failed")).json()).total).toBe(0);
  });
  it("runs tab missing degrades", async () => {
    ds = fixtureDataset({ runs: false });
    expect((await (await call(runs, "/api/runs")).json()).available).toBe(false);
  });
  it("dashboard has KPIs and charts", async () => {
    const res = await call(dashboard, "/api/dashboard");
    expect(res.status).toBe(200);
    const b = await res.json();
    expect(b.kpis).toBeTruthy();
    expect(JSON.stringify(b)).not.toMatch(/private_key|SESSION_SECRET/);
  });
});

describe("health + refresh", () => {
  it("health is public and exposes no secrets", async () => {
    const res = await Promise.resolve((health as unknown as () => Response)());
    expect(res.status).toBe(200);
    expect(JSON.stringify(await res.json())).not.toContain(process.env.SESSION_SECRET!);
  });
});
