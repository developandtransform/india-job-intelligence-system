# India Job Intelligence – website (`web/`)

Next.js (App Router) · React · TypeScript · Tailwind v4 · Recharts · Lucide. Private admin dashboard on Vercel Hobby.
It **reads** the Google Sheet (read-only) and can **request** the existing GitHub Actions workflow. It never runs the Python job.
Full beginner deployment guide: [`../docs/VERCEL_DEPLOYMENT.md`](../docs/VERCEL_DEPLOYMENT.md).

## Local development
```
cd web
npm ci
copy .env.example .env.local      # then fill it in (Windows); the file is git-ignored
npm run hash-password             # makes DASHBOARD_PASSWORD_HASH
npm run dev                       # http://localhost:3000
```
## Checks
```
npm run lint && npm run typecheck && npm test
npm run build && npm run verify:bundle   # verify:bundle scans the browser files for secrets
```
`npm test` uses mocked Google/GitHub responses only (no network). Environment variables are read at request time, so `npm run build` needs none.

## Layout
- `src/app/(app)/…` – Overview, Jobs, Decision Makers, Companies, Automation pages
- `src/app/api/…` – server-side API (every route checks the session; POSTs need CSRF + same origin)
- `src/lib/` – env, session/password/rate-limit, Google Sheets client (read-only, cached, retried), parsing, filtering
- `src/middleware.ts` – redirects unauthenticated page requests to `/login`, 401 for `/api/*`
