# Setup guide – Supabase, Google login, Vercel, dashboard

Everything below uses **placeholders**. Nothing is connected until you do these steps. Order matters.

## 1. Supabase project (free plan is enough)
1. https://supabase.com → New project (note the **Project URL** and the **anon public key**: Project Settings → API).
   Never copy the `service_role` key anywhere in this app.
2. SQL Editor → open `supabase/01_schema.sql`, change `YOUR_GOOGLE_EMAIL@gmail.com` to **your** Google address, Run.
   This creates the tables, Row Level Security, the single-owner lock, the private bucket `survey-files` and the dashboard views.
   (Re-running is safe.) If you type the wrong address you lock yourself out: fix it with `update public.app_owner set email='right@gmail.com';`.
3. Leave sign-ups as they are: the SQL already rejects every e-mail except yours. You may switch the Email provider off (only Google is used).
4. Authentication → URL Configuration:
   * Site URL: `https://10ksurvey.in`
   * Redirect URLs (add both): `https://10ksurvey.in/` and `https://dashboard.10ksurvey.in/`

## 2. Google OAuth
1. https://console.cloud.google.com → create/select a project → APIs & Services → OAuth consent screen: User type *External*, app name e.g. "10K Survey", your e-mail; add yourself under **Test users** (you may leave it in Testing mode – only you log in).
2. Credentials → Create credentials → **OAuth client ID** → Web application.
   * Authorised JavaScript origins: `https://10ksurvey.in` and `https://dashboard.10ksurvey.in`
   * Authorised redirect URI: `https://<YOUR-PROJECT-REF>.supabase.co/auth/v1/callback`  (shown in Supabase → Authentication → Providers → Google)
3. Copy the Client ID and Client secret into Supabase → Authentication → Providers → **Google** → Enable → Save.

## 3. Environment variables (existing Vercel project `10ksurvey-fieldmap-v16-1`)
Vercel → the project → Settings → Environment Variables (Production + Preview):

| Name | Value |
|---|---|
| `SUPABASE_URL` | `https://<YOUR-PROJECT-REF>.supabase.co` |
| `SUPABASE_ANON_KEY` | the **anon public** key |

`scripts/gen-config.js` (the build command in `vercel.json`) writes them into `cloud-config.js`; it refuses a `service_role` key.
Alternative without env vars: edit the two placeholders in `cloud-config.js` by hand (the anon key is public by design; RLS protects the data).
After changing variables, redeploy.

## 4. Deploy to the SAME Vercel project (no new project)
* Replace the project's source with this ZIP's content (Git push or `vercel --prod` from the unzipped folder linked to the existing project). Do **not** run `vercel link` to a new project.
* Framework preset: *Other*; Build command and Output directory are taken from `vercel.json` (`node scripts/gen-config.js`, `.`).

## 5. Dashboard subdomain `dashboard.10ksurvey.in`
1. Vercel → project → Settings → Domains → **Add** `dashboard.10ksurvey.in` (to this same project).
2. DNS at your registrar for `10ksurvey.in`:
   `CNAME  dashboard  →  cname.vercel-dns.com.`  (Vercel shows the exact target; if it asks for an A record use `76.76.21.21`).
3. Wait for the certificate (minutes). `vercel.json` serves `/dashboard/index.html` for `/` **only** on that host, with
   `Cache-Control: private, no-store`, `X-Robots-Tag: noindex`, `X-Frame-Options: DENY`.
4. Open https://dashboard.10ksurvey.in → *Sign in with Google* with the owner account. Any other Google account is signed out immediately and the database refuses its requests.

## 6. First use on the phone
1. Open the app, log in to your district as usual → menu → **Cloud Sync** (or Backup & Restore page, top section).
2. **Connect Google account**. After returning, tap **Create safety backup & start migration**:
   a safety-backup file (`GSDA-safety-backup-<district>-<date>.json`) is downloaded first, then everything is uploaded and verified.
   Keep the backup file until the section shows "Migration: complete".
3. From then on automatic sync runs when online (every 30 s while the app is open, on reconnect, when the app is shown again); **Sync Now** forces it.
4. Repeat once per district you use (each district logs in separately and is stored separately in the cloud).

## Daily behaviour you should know
* Data is always saved on the phone first; the cloud only receives copies.
* A record deleted on the phone becomes a "deleted" marker in the cloud (copy kept). If more than 20 % of records (min. 10) suddenly vanish from the phone, nothing is deleted in the cloud – you are asked to restore or confirm.
* When two devices edit the same record, the newer edit is kept and the other version is saved as a *conflict copy* (Cloud Sync → "conflict copies → Download") and in the cloud version history (last 10 versions).
* If cloud data was downloaded to the phone, a "tap to reload" button appears so the open screens show it.
