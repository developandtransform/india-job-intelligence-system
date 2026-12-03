// Usage:  npm run hash-password -- "your long password"      (or run without arguments to be prompted)
import { randomBytes, scryptSync } from "node:crypto";
import { createInterface } from "node:readline";

function hash(password) {
  const N = 16384, r = 8, p = 1, salt = randomBytes(16);
  const h = scryptSync(password, salt, 64, { N, r, p, maxmem: 256 * N * r });
  return `scrypt$${N}$${r}$${p}$${salt.toString("base64")}$${h.toString("base64")}`;
}
const arg = process.argv.slice(2).join(" ");
if (arg) {
  console.log(hash(arg));
} else {
  const rl = createInterface({ input: process.stdin, output: process.stderr });
  rl.question("Password to hash (shown on screen): ", (pw) => {
    rl.close();
    if (pw.length < 12) { console.error("Use at least 12 characters."); process.exit(1); }
    console.log(hash(pw));
  });
}
