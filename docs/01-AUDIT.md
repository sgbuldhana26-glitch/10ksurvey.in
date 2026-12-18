# Phase 1 – Storage audit (source: 10ksurvey_in-no-cloud.zip)

App = one static `index.html` (~4.1 MB, 5004 lines) + `sw.js` (cache `well-inventory-v66`) + manifest. No build step, no dependencies.

## District layer (affects every storage location)
Login layer at top of index.html. **Buldhana** uses raw browser storage. **Amravati, Akola, Yavatmal, Washim, Other District**
are transparently scoped: `localStorage` is replaced by a Proxy that prefixes keys `gsda:<slug>:`; `IDBFactory.open` is patched to
append `__<slug>` to every database name. Sync therefore runs *inside the logged-in district* (through the same proxy), and every
cloud row is tagged with `district`. Cloud data of different districts can never mix.

## localStorage keys
| Key | Content | Cloud treatment |
|---|---|---|
| `well10k_records_v1` | object `{wellKey: record}` – New 10K Well Inventory (w_no, w_sheet, w_tal, w_village, w_date, lat/lon parts, updatedAt, createdAt…) | **one cloud row per well** (store `w10k`) |
| `well_hist_v1` | array of saved calculations (each has `id`) | one row per calculation (store `history`) |
| `well_gs_custom_v1` | object `{village code: Gram Sevak override}` | one row per entry (store `gs_custom`) |
| `well10k_draft_v1`, `well_draft_v1` | unsaved drafts | whole-key row; cloud→phone only if phone has none |
| `gsda_profile_v1` | user profile (geo/designation/verifier) | whole-key |
| `gsda_villages_v1` | imported village/GP rows | whole-key |
| `bx_report_v1` | water-scarcity report state | whole-key |
| `gsda_fm_set_v1`, `gsda_gv_locks`, `gsda_gv_base`, `gsda_tk_dis_<mapId>` (dynamic) | Field Maps settings/view state | whole-key |
| `well_theme`, `well_accent`, `well_last_backup`, `gsda_last_district` | UI settings | whole-key (never overwritten if present locally) |
| `gsda_remember_v1`, `gsda_dist` (session) | **login token / session** | **excluded on purpose** (security) |
| `well_users_v1`, `well_session_v1` | legacy, removed by app | excluded |

## IndexedDB
| Database | Stores | Cloud treatment |
|---|---|---|
| `well_inventory_db` | `files` (id `w10k_<slot>_<key>` photos/sketches, `pdf_<calcId>` generated PDFs; blob), `meta` | rows + blobs in private Storage |
| `gsda_fieldmaps_db` | `projects` (features, `del`/`dirty`/`u`), `photos` (blob), `kv`, `tiles` | rows + blobs; **`tiles` skipped** (offline map cache, re-downloadable) |
| `gsda_fm2_<district>` | `maps`, `mapimg` (blob), `atts` (metadata), `attb` (blob), `kv` | rows + blobs |
Blob fields are detected generically (any top-level Blob/ArrayBuffer value), so nothing is missed if a store gains a field.

## Not synced (by design)
Service-worker caches, cached map tiles, district password-hash tokens, remember-me token.

## Existing features that must stay unchanged
JSON Backup & Restore (`buildBackup/applyBackup`), PWA, SW offline shell, per-district isolation, draft autosave on `pagehide`.
