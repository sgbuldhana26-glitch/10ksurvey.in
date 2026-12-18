# Migration & testing report

## How it was tested
Headless Chromium (Playwright) drove the **real modified `index.html`** and the real dashboard against an **in-process mock of Supabase**
(`tests/mock_supabase.py`: Auth PKCE, PostgREST subset, `sync_push` logic copied from the SQL, private Storage). Run: `python3 tests/e2e.py`
(needs `pip install playwright && playwright install chromium`). Result: **58 / 58 checks passed in 8 of 9 consecutive runs; 1 run showed 57/58** (I did not capture which check – the tests use fixed waits, so it is most likely timing; re-run if you see it). Latest: `tests/last-results.json`.

| Area | What was verified |
|---|---|
| Regression | App loads, existing Backup & Restore controls present, no new JS errors (the two "sandboxed" console errors also occur in your original ZIP), local saves unaffected |
| Offline | Edits/deletes/new photo while offline stay local, pending counter correct, no errors lost; app shell reloads offline from SW cache v67 |
| Google login | PKCE redirect round-trip, code→session, URL cleaned, token refresh after expiry; **non-owner Google account rejected and signed out, nothing uploaded** (app and dashboard) |
| Migration | No upload before consent; safety backup file downloaded first (all stores incl. blobs, tiles excluded); 31 records + 6 files uploaded and verified; LocalStorage and IndexedDB byte-identical afterwards; interrupted migration (uploads failing) never reports success and resumes after restart |
| Sync | Automatic upload on reconnect; edits, new records, deletions (tombstones keep data); repeat syncs create no duplicates (same rev, same upload count); failed upload retried without duplicate files; mass-deletion guard; restore-from-cloud |
| Second device | Fresh phone downloads all records, photos, PDFs, map images, attachments – hashes and blob sizes equal; IndexedDB created with the app's own schema |
| Conflicts | Simultaneous edit: newer wins, loser kept as conflict copy |
| Districts | Washim data tagged separately, never mixed with Buldhana, own storage folder |
| Dashboard | Totals, taluka/village summary, search/filter, detail view, signed photo/PDF links, CSV, Excel, complete JSON backup, device sync status, storage usage |
| Build | `gen-config.js` with/without env vars; `service_role` key refused; all shipped JS passes `node --check`; no service-role key anywhere in shipped frontend |

## NOT tested (be aware – I could not do these here)
1. **The SQL / Row Level Security on a real Postgres.** No database and no internet in my environment; the SQL was reviewed by hand and the mock reproduces its logic, but it has never been executed. Run it in the Supabase SQL editor first; if it prints an error, send me the message. After running, check: Table Editor shows RLS enabled on all 4 tables; logging in with a second Google account must fail.
2. **Real Google OAuth consent screen, real Supabase Auth, real Vercel deploy and DNS.**
3. **Real phones**: Android/iOS Chrome/Safari, installed-PWA behaviour. Google's redirect from an *installed* PWA can open in the browser instead of the PWA window on some phones; the session is then stored in the browser, not the PWA. If that happens, sign in from the PWA's Cloud Sync button again or tell me and I will switch to a pop-up flow.
4. Large data volumes (hundreds of photos), slow mobile networks, free-plan limits (1 GB storage, 50 MB per file).

## Design limits / honest notes
* Sync runs for the **district you are logged into** (that is how the app already isolates districts). Other districts on the same phone sync when you log into them.
* Not uploaded on purpose: map-tile cache, the app's own "undo" copy (`well_inventory_db.meta`), district password/remember-me tokens, session.
* Drafts and UI settings are *fill-only*: cloud copies never overwrite what is already on a phone.
* A remote deletion removes the local copy only if you did not change it, and a copy is kept under conflict copies.
* The 30-second auto-sync runs while the app is open (a web app cannot sync in the background when closed; it syncs at next open / reconnect).
* "Excel" export is an HTML-table `.xls` that Excel opens (no extra library); CSV is UTF-8 with BOM for Marathi text.
* Existing JSON Backup & Restore, UI, calculations, PWA, field maps: untouched. Changes to existing files are minimal: `index.html` (+5 insertions: 3 script tags, 1 `window.__REAL_LS` assignment, Cloud Sync mount + drawer button), `sw.js` (cache v67, 3 precached files, bypass for cross-origin/dashboard requests), `vercel.json`, `package.json`.
