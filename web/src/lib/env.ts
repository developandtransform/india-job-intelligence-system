/** Server-side configuration, read LAZILY at request time (never at import/build time) so `next build` works with no env. */
export class ConfigError extends Error {
  readonly code = "not_configured";
}

const read = (name: string): string => (process.env[name] ?? "").trim();

export function authConfig() {
  const secret = read("SESSION_SECRET");
  const hash = read("DASHBOARD_PASSWORD_HASH");
  const plain = process.env.DASHBOARD_PASSWORD ?? "";
  if (secret.length < 32) throw new ConfigError("SESSION_SECRET is missing or shorter than 32 characters.");
  if (!hash && !plain) throw new ConfigError("Set DASHBOARD_PASSWORD_HASH (preferred) or DASHBOARD_PASSWORD.");
  return { secret, username: read("DASHBOARD_USERNAME") || "admin", hash, plain };
}

export function sessionSecret(): string {
  const secret = read("SESSION_SECRET");
  if (secret.length < 32) throw new ConfigError("SESSION_SECRET is missing or shorter than 32 characters.");
  return secret;
}

export function sheetsConfig() {
  const id = read("GOOGLE_SHEET_ID");
  const b64 = read("GOOGLE_SERVICE_ACCOUNT_JSON_BASE64");
  if (!id) throw new ConfigError("GOOGLE_SHEET_ID is not set.");
  if (!b64) throw new ConfigError("GOOGLE_SERVICE_ACCOUNT_JSON_BASE64 is not set.");
  const ttl = Number(read("SHEETS_CACHE_TTL_SECONDS") || "60");
  return { id, b64, ttlMs: Math.max(0, Number.isFinite(ttl) ? ttl : 60) * 1000 };
}

export function githubConfig() {
  const owner = read("GITHUB_OWNER");
  const repo = read("GITHUB_REPO");
  const token = read("GITHUB_DISPATCH_TOKEN");
  if (!owner || !repo || !token) return null;
  return { owner, repo, token, workflow: read("GITHUB_WORKFLOW_FILE") || "daily_jobs.yml", ref: read("GITHUB_DISPATCH_REF") || "main" };
}

export const APP_VERSION = "2.2.3";
export const isProd = () => process.env.NODE_ENV === "production";
