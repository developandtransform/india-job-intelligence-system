import { describe, expect, it } from "vitest";
import { buildDataset } from "@/lib/data";
import { parseJob, rowsToObjects, matchTypeOf } from "@/lib/sheets/parse";
import { SheetError } from "@/lib/sheets/errors";
import { istDate, nextScheduledRun, SCHEDULE } from "@/lib/query";

describe("sheet parsing", () => {
  it("tolerates missing columns and ragged rows", () => {
    const { rows } = rowsToObjects([["Job ID", "Company"], ["J1"], ["J2", "Acme", "extra"]]);
    expect(parseJob(rows[0])?.company).toBe("");
    expect(parseJob(rows[1])?.runDate).toBe("");
  });
  it("skips rows without an id", () => { expect(parseJob({ "Job Title": "x" })).toBeNull(); });
  it("classifies categories and keeps relevance apart from eligibility", () => {
    expect(matchTypeOf("Strong Matches")).toBe("Strong");
    expect(matchTypeOf("Salary Undisclosed")).toBe("Needs Verification");
    expect(matchTypeOf("Excluded")).toBe("Rejected");
    expect(parseJob({ "Job ID": "1", "Eligibility Category": "Salary Undisclosed" })?.eligible).toBe(false);
  });
  it("throws a clear error if the Jobs tab is absent", () => {
    expect(() => buildDataset({ tabs: {}, existing: [] })).toThrow(SheetError);
  });
  it("Run Date only accepts YYYY-MM-DD", () => {
    expect(parseJob({ "Job ID": "1", "Run Date": "2026-12-01" })?.runDate).toBe("2026-12-01");
    expect(parseJob({ "Job ID": "1", "Run Date": "12/01/2026" })?.runDate).toBe("");
  });
});

describe("schedule + IST", () => {
  it("IST date rolls over at 18:30 UTC", () => {
    expect(istDate(Date.parse("2026-12-01T18:29:00Z"))).toBe("2026-12-01");
    expect(istDate(Date.parse("2026-12-01T18:31:00Z"))).toBe("2026-12-02");
  });
  it("reports the existing GitHub schedule, not a new one", () => {
    expect(SCHEDULE.cron).toBe("30 3 * * *");
    expect(nextScheduledRun(Date.parse("2026-12-01T00:00:00Z"))).toMatch(/2026-12-01/);
  });
});
