import { JWT } from "google-auth-library";
import { sheetsConfig } from "../env";
import { SheetError } from "./errors";

export const TAB_JOBS = "Jobs";
export const TAB_DM = "Decision Makers";
export const TAB_RUNS = "Run History";
export const SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly";
const BASE = "https://sheets.googleapis.com/v4/spreadsheets";

export type RawTabs = { tabs: Record<string, string[][]>; existing: string[] };

let jwt: { b64: string; client: JWT } | null = null;
function authClient(b64: string): JWT {
  if (jwt && jwt.b64 === b64) return jwt.client;
  let info: { client_email?: string; private_key?: string };
  try {
    info = JSON.parse(Buffer.from(b64, "base64").toString("utf8"));
  } catch {
    throw new SheetError("bad_credentials", "GOOGLE_SERVICE_ACCOUNT_JSON_BASE64 is not valid Base64 of a service-account JSON key.", 503);
  }
  if (!info.client_email || !info.private_key) throw new SheetError("bad_credentials", "The service-account key is missing client_email / private_key.", 503);
  const client = new JWT({ email: info.client_email, key: info.private_key, scopes: [SCOPE] });
  jwt = { b64, client };
  return client;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** GET with exponential back-off on 429 / 5xx (3 retries). Read-only scope: nothing here can modify the spreadsheet. */
export async function sheetsGet<T>(url: string, attempts = 4, baseDelayMs = 500): Promise<T> {
  const { b64 } = sheetsConfig();
  const client = authClient(b64);
  let lastStatus = 0;
  for (let i = 0; i < attempts; i++) {
    try {
      const res = await client.request<T>({ url, method: "GET" });
      return res.data;
    } catch (e) {
      const status = (e as { response?: { status?: number }; code?: number | string }).response?.status ?? Number((e as { code?: number }).code ?? 0);
      lastStatus = status;
      if ((status === 429 || status >= 500 || status === 0) && i < attempts - 1) {
        await sleep(baseDelayMs * 2 ** i);
        continue;
      }
      if (status === 403) throw new SheetError("sheets_forbidden", "Google denied access. Share the spreadsheet with the service-account e-mail (Viewer is enough) and make sure the Sheets API is enabled.", 502);
      if (status === 404) throw new SheetError("sheets_unavailable", "Spreadsheet not found. Check GOOGLE_SHEET_ID.", 502);
      break;
    }
  }
  throw new SheetError("sheets_unavailable", `Google Sheets could not be read (HTTP ${lastStatus || "network error"}). Try again shortly.`, 502);
}

export async function fetchTabsRaw(wanted: string[]): Promise<RawTabs> {
  const { id } = sheetsConfig();
  const meta = await sheetsGet<{ sheets?: { properties?: { title?: string } }[] }>(`${BASE}/${encodeURIComponent(id)}?fields=sheets.properties.title`);
  const existing = (meta.sheets ?? []).map((s) => s.properties?.title ?? "").filter(Boolean);
  const present = wanted.filter((t) => existing.includes(t));
  const tabs: Record<string, string[][]> = {};
  if (present.length) {
    const q = present.map((t) => `ranges=${encodeURIComponent(`'${t.replace(/'/g, "''")}'`)}`).join("&");
    const data = await sheetsGet<{ valueRanges?: { values?: string[][] }[] }>(
      `${BASE}/${encodeURIComponent(id)}/values:batchGet?${q}&valueRenderOption=FORMATTED_VALUE&dateTimeRenderOption=FORMATTED_STRING`,
    );
    present.forEach((t, i) => {
      tabs[t] = data.valueRanges?.[i]?.values ?? [];
    });
  }
  return { tabs, existing };
}
