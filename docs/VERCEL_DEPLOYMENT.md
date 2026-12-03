# Deploying the website to Vercel (beginner guide, Windows)

The website lives in the **`web/`** folder. It is a private, password-protected dashboard that **reads** your Google Sheet and can **ask GitHub to start a run**. The daily job itself keeps running on **GitHub Actions** at 09:00 IST exactly as before. Vercel does **not** run the job and has **no scheduler** (`web/vercel.json` has no `crons`). Cost: Vercel Hobby (free) and GitHub (free) – ₹0.

> You can stop after step 5 and still have a working read-only dashboard. Steps 6–7 (the Run buttons) are optional.

## What you need first
- This project pushed to a **private** GitHub repository (see `docs/DEPLOYMENT.md`).
- Your existing values `GOOGLE_SHEET_ID` and the Base64 service-account key (`GOOGLE_SERVICE_ACCOUNT_JSON_BASE64`) – the same ones in your `.env`.
- Node.js 20 or newer for the one local command in step 2 ([nodejs.org](https://nodejs.org), "LTS").

## 1. Let the website read your Sheet
The service account that the Python app uses already has access to the Sheet. The website uses the **same** account in read-only mode, so there is nothing new to share. If you ever use a different account, open the Sheet → **Share** → add its `client_email` as **Viewer**.

## 2. Make a password hash (so your real password is never stored)
Open PowerShell in the project folder:
```powershell
cd web
npm ci
npm run hash-password
```
Type a long password when asked. It prints one line starting with `scrypt$`. **Copy that whole line.** Also create the session secret:
```powershell
node -e "console.log(require('crypto').randomBytes(48).toString('base64url'))"
```
Copy that output too.

## 3. Create the Vercel project
1. Sign in at [vercel.com](https://vercel.com) with GitHub (Hobby plan).
2. **Add New → Project** → import your private repository.
3. **Root Directory:** click *Edit* and choose **`web`**. (Important.)
4. **Framework Preset:** *Next.js* (detected automatically). Leave build/install commands as they are.

## 4. Add the environment variables
Still on the import page (or later: *Project → Settings → Environment Variables*). Add these for **Production**:

| Name | Value |
|---|---|
| `DASHBOARD_USERNAME` | `admin` (or any name) |
| `DASHBOARD_PASSWORD_HASH` | the `scrypt$…` line from step 2 |
| `SESSION_SECRET` | the long random string from step 2 |
| `GOOGLE_SHEET_ID` | your Sheet ID (unchanged) |
| `GOOGLE_SERVICE_ACCOUNT_JSON_BASE64` | your Base64 key, one line |

Never put `NEXT_PUBLIC_` in front of any name – that would publish it to every visitor. Do **not** set `DASHBOARD_PASSWORD` (plain) unless you cannot use the hash.

## 5. Deploy and check
Click **Deploy**. When it finishes, open the address Vercel shows you:
- You should see the **Sign in** page. Log in with your username and password.
- **Overview** shows your numbers. If it shows "Could not load this data", see *Troubleshooting*.
- `https://<your-site>/api/health` shows `ok` (it never shows secrets).

If you have **not** yet upgraded your Sheet to v2.1.0 the site still works: Jobs appear without contact columns and the Decision Makers page tells you the upgrade is pending. See `docs/MIGRATION.md` / the README section *Upgrading the Sheet to v2.1.0* (`python main.py upgrade-sheet` previews; `--apply --confirm UPGRADE` applies and makes a hidden backup first).

## 6. (Optional) Turn on the Run buttons
The buttons ask GitHub to start the **existing** workflow `.github/workflows/daily_jobs.yml` on `main` with `mode` = `dry-run` or `production`.
1. GitHub → your avatar → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. **Repository access → Only select repositories →** your repository.
3. **Permissions → Repository permissions:** *Actions* = **Read and write**; *Metadata* = Read (automatic); *Variables* = **Read** (optional – lets the site show whether scheduled production is enabled).
4. Set an expiry (e.g. 90 days), generate, and copy the token once.

## 7. Add the three GitHub variables in Vercel
| Name | Value |
|---|---|
| `GITHUB_OWNER` | your GitHub username |
| `GITHUB_REPO` | the repository name |
| `GITHUB_DISPATCH_TOKEN` | the token from step 6 |

Then **Deployments → ⋯ → Redeploy** (environment variables only apply to new deployments).

## Using the Run buttons safely
- **Run Dry Run** (default) reads and previews. It writes nothing to your Sheet and sends no email.
- **Run Production** opens a confirmation box; you must type `RUN PRODUCTION`. It **writes to your Sheet and sends the digest.**
- After you click, the site says the run was **requested**. It never claims the run finished: follow it in GitHub → *Actions → Daily job run*. Results appear in *Run History* afterwards.
- Pressing a button does **not** change `ENABLE_SCHEDULED_PRODUCTION`. The 09:00 IST schedule stays gated until you set that repository variable to `true` yourself.

## Updating later
Push to the repository; Vercel redeploys automatically. After changing an environment variable, redeploy.

## Troubleshooting
| Symptom | Fix |
|---|---|
| Build fails: "No Next.js version detected" | Root Directory is not `web` (step 3). |
| "Sign in" always says incorrect | You pasted only part of the hash; it must start with `scrypt$`. Re-run step 2. Check there is no trailing space. |
| "SESSION_SECRET is missing or shorter than 32 characters" | Set it (step 2/4), redeploy. |
| "Could not load this data" / 503 | Wrong `GOOGLE_SHEET_ID`, or the Base64 key is wrong/cut. Compare with your `.env`. |
| "The worksheet 'Jobs' was not found" | `GOOGLE_SHEET_ID` points at a different spreadsheet. |
| Decision Makers page is empty | The Sheet is not upgraded yet, or research has not run (it runs after each production run, a few companies at a time). |
| Run buttons greyed out with a setup message | Step 6–7 not done, or you did not redeploy. |
| Run button says 403 / 404 from GitHub | Token lacks *Actions: Read and write*, is not granted this repository, or `GITHUB_OWNER`/`GITHUB_REPO` is misspelt. |
| "Too many failed attempts" | Wait 15 minutes. (This limit is best-effort on Vercel because each server instance counts separately; a long unguessable password is the real protection.) |

## Security notes
- Only you can sign in; there is no registration page. Sessions are signed, HTTP-only cookies (Secure on Vercel), valid 8 hours; state-changing requests also need a CSRF token and a same-origin check.
- Every API route checks the session on the server. The browser never receives your Sheet key, GitHub token or password.
- The site's Google access is read-only (`spreadsheets.readonly`); it cannot change your Sheet.
- Rotate the GitHub token and `SESSION_SECRET` if you ever suspect a leak (changing `SESSION_SECRET` signs everyone out).
