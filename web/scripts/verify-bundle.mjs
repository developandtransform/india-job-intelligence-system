// Scans everything that is SENT TO THE BROWSER (.next/static) for secrets. Run after `npm run build`.
import { readdirSync, readFileSync, statSync, existsSync } from "node:fs";
import { join } from "node:path";

const root = ".next/static";
if (!existsSync(root)) { console.error("Run `npm run build` first."); process.exit(2); }
// Variable NAMES that must never appear in client code. GITHUB_DISPATCH_TOKEN is allowed by name only (the setup message tells you to set it);
// its VALUE is still checked below.
const names = ["GOOGLE_SERVICE_ACCOUNT_JSON_BASE64", "SESSION_SECRET", "DASHBOARD_PASSWORD", "DASHBOARD_PASSWORD_HASH"];
const valueNames = [...names, "GITHUB_DISPATCH_TOKEN"];
const patterns = [/BEGIN (RSA )?PRIVATE KEY/, /private_key/, /ghp_[A-Za-z0-9]{20,}/, /github_pat_[A-Za-z0-9_]{20,}/, /AIza[0-9A-Za-z_\-]{30,}/];
const values = valueNames.map((n) => process.env[n]).filter((v) => v && v.length >= 8);
function* walk(d) { for (const f of readdirSync(d)) { const p = join(d, f); statSync(p).isDirectory() ? yield* walk(p) : yield p; } }
const problems = [];
let files = 0;
for (const f of walk(root)) {
  if (!/\.(js|css|html|json|map)$/.test(f)) continue;
  files++;
  const t = readFileSync(f, "utf8");
  for (const n of names) if (t.includes(n)) problems.push(`${f}: mentions ${n}`);
  for (const rx of patterns) if (rx.test(t)) problems.push(`${f}: matches ${rx}`);
  for (const v of values) if (t.includes(v)) problems.push(`${f}: contains the value of a secret env var`);
}
if (problems.length) { console.error("SECRET EXPOSURE:\n" + problems.join("\n")); process.exit(1); }
console.log(`verify:bundle OK - ${files} client files scanned, no secrets or secret variable names found.`);
