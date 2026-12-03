import { sheetsConfig } from "./env";
import { SheetError } from "./sheets/errors";
import { fetchTabsRaw, TAB_DM, TAB_JOBS, TAB_RUNS, type RawTabs } from "./sheets/client";
import { parseContact, parseJob, parseRun, parseRunLog, rowsToObjects } from "./sheets/parse";
import type { Dataset, Warning } from "./types";

/** Pure: raw tab values -> validated dataset. Missing Jobs tab is fatal; missing Decision Makers / Run History degrade gracefully. */
export function buildDataset(raw: RawTabs, now = Date.now()): Dataset {
  const warnings: Warning[] = [];
  if (!raw.existing.includes(TAB_JOBS)) {
    throw new SheetError("missing_tab", `The worksheet "${TAB_JOBS}" was not found in the spreadsheet. Check GOOGLE_SHEET_ID (this site never creates worksheets).`, 502);
  }
  const jobs = rowsToObjects(raw.tabs[TAB_JOBS]).rows.map(parseJob).filter((j): j is NonNullable<typeof j> => j !== null);
  const dmAvailable = raw.existing.includes(TAB_DM);
  const contacts = dmAvailable ? rowsToObjects(raw.tabs[TAB_DM]).rows.map(parseContact).filter((c): c is NonNullable<typeof c> => c !== null) : [];
  if (!dmAvailable) warnings.push({ code: "missing_dm_tab", message: "Decision Makers worksheet not found — run the upgrade (python main.py upgrade-sheet). Jobs are shown without contact data." });
  const runsAvailable = raw.existing.includes(TAB_RUNS);
  const runRows = runsAvailable ? rowsToObjects(raw.tabs[TAB_RUNS]).rows : [];
  const runs = runRows.map(parseRun).filter((r): r is NonNullable<typeof r> => r !== null);
  const runLogs = runRows.map(parseRunLog).filter((r): r is NonNullable<typeof r> => r !== null);
  if (!runsAvailable) warnings.push({ code: "missing_runs_tab", message: "Run History worksheet not found — run history and automation status are unavailable." });
  if (jobs.length > 0 && !jobs.some((j) => j.runDate) && !jobs.some((j) => j.firstSeen)) warnings.push({ code: "no_dates", message: "No Run Date / First Seen values found in the Jobs worksheet." });
  return { jobs, contacts, runs, runLogs, warnings, dmAvailable, runsAvailable, fetchedAt: now };
}

type CacheEntry = { at: number; ds: Dataset };
let cache: CacheEntry | null = null;
let inflight: Promise<Dataset> | null = null;

export function clearCache(): void {
  cache = null;
}
export function cacheAgeSeconds(now = Date.now()): number | null {
  return cache ? Math.round((now - cache.at) / 1000) : null;
}

/** Cached read with TTL; if Google fails and an older copy exists it is served (stale-if-error) with a warning. */
export async function getDataset(opts: { force?: boolean } = {}): Promise<Dataset> {
  const { ttlMs } = sheetsConfig();
  const now = Date.now();
  if (!opts.force && cache && now - cache.at < ttlMs) return cache.ds;
  if (inflight) return inflight;
  inflight = (async () => {
    try {
      const ds = buildDataset(await fetchTabsRaw([TAB_JOBS, TAB_DM, TAB_RUNS]));
      cache = { at: Date.now(), ds };
      return ds;
    } catch (e) {
      if (cache && !(e instanceof SheetError && e.code === "missing_tab")) {
        return { ...cache.ds, warnings: [...cache.ds.warnings, { code: "stale", message: "Google Sheets could not be reached; showing the last data that was read." }] };
      }
      throw e;
    } finally {
      inflight = null;
    }
  })();
  return inflight;
}
