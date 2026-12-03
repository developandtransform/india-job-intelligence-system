import { beforeEach, describe, expect, it, vi } from "vitest";
import { anon, authed, resetShared, setEnv } from "./helpers";
import { resetLimiters } from "@/lib/ratelimit";
import { dispatchWorkflow, describeGithubFailure, readGate } from "@/lib/github";
import { POST as dispatch } from "@/app/api/automation/dispatch/route";

const GH = { GITHUB_OWNER: "me", GITHUB_REPO: "jobs", GITHUB_DISPATCH_TOKEN: "ghp_FAKETOKEN123" };
const send = async (body: unknown, o: { csrf?: boolean | string; origin?: string | null; reuse?: boolean } = {}) =>
  (dispatch as (r: unknown, c: unknown) => Promise<Response>)(await authed("/api/automation/dispatch", { method: "POST", body, ...o }), undefined);
const fetchMock = (status: number, runs: unknown[] = []) =>
  vi.fn(async (url: string | URL | Request, init?: RequestInit) => {
    if (init?.method === "POST") return new Response(null, { status });
    return new Response(JSON.stringify({ workflow_runs: runs }), { status: 200 });
  });

beforeEach(() => {
  setEnv(GH); resetLimiters(); resetShared();
  vi.spyOn(globalThis, "setTimeout").mockImplementation(((fn: () => void) => { fn(); return 0; }) as never);
});

describe("dispatch API", () => {
  it("requires auth, CSRF and same origin", async () => {
    const noAuth = await (dispatch as (r: unknown, c: unknown) => Promise<Response>)(anon("/api/automation/dispatch", "POST") as never, undefined);
    expect(noAuth.status).toBe(401);
    expect((await send({ mode: "dry-run" }, { csrf: false })).status).toBe(403);
    expect((await send({ mode: "dry-run" }, { csrf: "wrong" })).status).toBe(403);
    expect((await send({ mode: "dry-run" }, { origin: "https://evil.example" })).status).toBe(403);
  });
  it("is disabled with a setup message when GitHub is not configured", async () => {
    setEnv();
    const res = await send({ mode: "dry-run" });
    expect(res.status).toBe(503);
    expect((await res.json()).error.code).toBe("dispatch_not_configured");
  });
  it("production needs explicit confirmation", async () => {
    const f = fetchMock(204); vi.stubGlobal("fetch", f);
    for (const body of [{ mode: "production" }, { mode: "production", confirm: true }, { mode: "production", confirm: true, confirmText: "yes" }, { mode: "production", confirm: false, confirmText: "RUN PRODUCTION" }]) {
      resetLimiters();
      const res = await send(body);
      expect(res.status).toBe(400);
    }
    expect(f).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });
  it("rejects unknown modes", async () => { expect((await send({ mode: "nuke" })).status).toBe(400); });
  it("dry-run is the default and dispatches daily_jobs.yml on main with mode input", async () => {
    const f = fetchMock(204); vi.stubGlobal("fetch", f);
    const res = await send({});
    expect(res.status).toBe(202);
    const post = f.mock.calls.find((c) => c[1]?.method === "POST")!;
    expect(String(post[0])).toBe("https://api.github.com/repos/me/jobs/actions/workflows/daily_jobs.yml/dispatches");
    expect(JSON.parse(String(post[1]!.body))).toEqual({ ref: "main", inputs: { mode: "dry-run" } });
    vi.unstubAllGlobals();
  });
  it("confirmed production dispatches mode=production and never claims completion", async () => {
    const f = fetchMock(204); vi.stubGlobal("fetch", f);
    const res = await send({ mode: "production", confirm: true, confirmText: "RUN PRODUCTION" });
    expect(res.status).toBe(202);
    const body = await res.json();
    expect(JSON.parse(String(f.mock.calls.find((c) => c[1]?.method === "POST")![1]!.body)).inputs.mode).toBe("production");
    expect(body.message).toMatch(/NOT necessarily started or finished/);
    expect(body.message).not.toMatch(/completed successfully/i);
    expect(JSON.stringify(body)).not.toContain("ghp_FAKETOKEN123");
    vi.unstubAllGlobals();
  });
  it("surfaces GitHub failures without leaking the token", async () => {
    vi.stubGlobal("fetch", fetchMock(403));
    const res = await send({ mode: "dry-run" });
    expect(res.status).toBe(502);
    expect(JSON.stringify(await res.json())).not.toContain("ghp_FAKETOKEN123");
    vi.unstubAllGlobals();
  });
  it("enforces a cooldown between dispatches", async () => {
    vi.stubGlobal("fetch", fetchMock(204));
    expect((await send({ mode: "dry-run" }, { reuse: true })).status).toBe(202);
    expect((await send({ mode: "dry-run" }, { reuse: true })).status).toBe(429);
    vi.unstubAllGlobals();
  });
});

describe("github helpers", () => {
  it("finds the new run url when GitHub lists it", async () => {
    const run = { id: 1, html_url: "https://github.com/me/jobs/actions/runs/1", status: "queued", conclusion: null, event: "workflow_dispatch", created_at: new Date(Date.now() + 1000).toISOString(), head_branch: "main" };
    const r = await dispatchWorkflow("dry-run", fetchMock(204, [run]) as never, 0);
    expect(r.runUrl).toBe(run.html_url);
  });
  it("explains common failures", () => { for (const s of [401, 403, 404, 422, 500]) expect(describeGithubFailure(s).length).toBeGreaterThan(10); });
  it("reads the schedule gate strictly", async () => {
    const f = (status: number, value?: string) => (async () => new Response(JSON.stringify({ value }), { status })) as never;
    expect(await readGate(f(200, "true"))).toBe("open");
    expect(await readGate(f(200, "TRUE"))).toBe("closed");
    expect(await readGate(f(404))).toBe("closed");
    expect(await readGate(f(500))).toBe("unknown");
  });
});
