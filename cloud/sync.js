/* GSDA cloud sync – offline-first. Local storage stays the source of truth; this file only COPIES to / from Supabase.
   Runs inside the logged-in district (the app's own localStorage proxy and patched indexedDB.open give district isolation). */
(function () {
  "use strict";
  var S = window.Supa; if (!S) return;
  var D = window.__DIST || { name: "Buldhana", isB: true, slug: "buldhana" };
  var RLS = function () { return window.__REAL_LS || window.localStorage; };
  var SYNC_DB = "gsda_cloud_sync", APP_VER = "cloud-1";
  var SKIP_IDB_STORES = { tiles: 1, meta: 1 };                       // offline map-tile cache and the app's own undo copy
  var SCHEMA = [                                                      // exactly the schemas the app itself creates (never invent a different one)
    { re: /^well_inventory_db$/, st: ["files:id", "meta:key"] },
    { re: /^gsda_fieldmaps_db$/, st: ["tiles:k", "projects:id", "photos:id", "kv:k"] },
    { re: /^gsda_fm2_/, st: ["maps:id", "mapimg:id", "atts:id", "attb:id", "kv:k"] }];
  var LS_EXCLUDE = /^(gsda_remember_v1|gsda_dist|well_users_v1|well_session_v1|gsda_last_district|gsda_cloud_|gsda:)/;
  var SPLIT = { well10k_records_v1: "w10k", well_hist_v1: "history", well_gs_custom_v1: "gs_custom" };
  var FILL_ONLY = /^(well_draft_v1|well10k_draft_v1|well_theme|well_accent|well_last_backup|gsda_gv_base|gsda_gv_locks|gsda_fm_set_v1)$/; // never overwritten if present on the phone
  var $ = function (i) { return document.getElementById(i); };
  var st = { running: false, owner: null, email: null, authz: null, offline: !navigator.onLine, msg: "", pend: { rec: 0, files: 0 }, held: 0, errors: [], needReload: false, prog: "" };

  /* ---------- helpers ---------- */
  function cyrb(s) { var a = 0xdeadbeef, b = 0x41c6ce57; for (var i = 0, c; i < s.length; i++) { c = s.charCodeAt(i); a = Math.imul(a ^ c, 2654435761); b = Math.imul(b ^ c, 1597334677); }
    a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909); b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909); return (4294967296 * (2097151 & b) + (a >>> 0)).toString(36) + "." + s.length; }
  function stable(v) { if (v === null || typeof v !== "object") return JSON.stringify(v === undefined ? null : v); if (Array.isArray(v)) return "[" + v.map(stable).join(",") + "]";
    return "{" + Object.keys(v).filter(function (k) { return v[k] !== undefined; }).sort().map(function (k) { return JSON.stringify(k) + ":" + stable(v[k]); }).join(",") + "}"; }
  function canon(v) { return JSON.parse(JSON.stringify(v, function (k, x) { if (x && typeof x === "object" && x.__blob) return { __blob: { size: x.__blob.size, type: x.__blob.type || "" } }; return x; })); }
  var hashOf = function (d) { return cyrb(stable(canon(d))); };
  var sleep = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
  var key = function (s, k) { return s + "|" + k; };
  function devId() { var k = "gsda_cloud_device_v1", v = RLS().getItem(k); if (!v) { v = "dev-" + Math.random().toString(36).slice(2, 10) + Date.now().toString(36); RLS().setItem(k, v); } return v; }
  function req(r) { return new Promise(function (res, rej) { r.onsuccess = function () { res(r.result); }; r.onerror = function () { rej(r.error); }; }); }

  /* ---------- sync-state database (district-scoped automatically by the app's patched indexedDB.open) ---------- */
  var _sdb = null;
  function sdb() { return _sdb || (_sdb = new Promise(function (res, rej) {
    var r = indexedDB.open(SYNC_DB, 1);
    r.onupgradeneeded = function () { var d = r.result; d.createObjectStore("idx", { keyPath: "k" }); d.createObjectStore("meta", { keyPath: "k" }); d.createObjectStore("conflicts", { keyPath: "id", autoIncrement: true }); };
    r.onsuccess = function () { res(r.result); }; r.onerror = function () { _sdb = null; rej(r.error); }; })); }
  function sx(store, mode, fn) { return sdb().then(function (d) { return new Promise(function (res, rej) { var t = d.transaction(store, mode), q = fn(t.objectStore(store)); t.oncomplete = function () { res(q && q.result); }; t.onerror = t.onabort = function () { rej(t.error); }; }); }); }
  var idxAll = function () { return sx("idx", "readonly", function (s) { return s.getAll(); }); };
  var idxPut = function (e) { return sx("idx", "readwrite", function (s) { return s.put(e); }); };
  var idxDel = function (k) { return sx("idx", "readwrite", function (s) { return s.delete(k); }); };
  var mget = function (k, d) { return sx("meta", "readonly", function (s) { return s.get(k); }).then(function (r) { return r ? r.v : d; }, function () { return d; }); };
  var mset = function (k, v) { return sx("meta", "readwrite", function (s) { return s.put({ k: k, v: v }); }); };
  var addConflict = function (c) { c.at = Date.now(); return sx("conflicts", "readwrite", function (s) { return s.add(c); }); };

  /* ---------- scan everything stored on this phone (for this district) ---------- */
  function lsKeys() { var o = []; for (var i = 0; i < localStorage.length; i++) { var k = localStorage.key(i); if (k && !LS_EXCLUDE.test(k)) o.push(k); } return o; }
  async function idbList() {
    var names = []; try { names = (await indexedDB.databases()).map(function (x) { return x.name; }); } catch (e) { names = []; }
    var suf = D.isB ? null : "__" + D.slug, out = [];
    names.forEach(function (n) { if (!n) return; var l = n; if (suf) { if (n.slice(-suf.length) !== suf) return; l = n.slice(0, -suf.length); } if (SCHEMA.some(function (s) { return s.re.test(l); })) out.push(l); });
    return out;
  }
  function openIdb(name, create) {
    return new Promise(function (res, rej) {
      var sch = SCHEMA.filter(function (s) { return s.re.test(name); })[0]; if (!sch) return rej(new Error("unknown db " + name));
      var r = indexedDB.open(name, 1), made = false;
      r.onupgradeneeded = function () { if (!create) { made = true; return; } var d = r.result; sch.st.forEach(function (x) { var p = x.split(":"); if (!d.objectStoreNames.contains(p[0])) d.createObjectStore(p[0], { keyPath: p[1] }); }); };
      r.onsuccess = function () { if (made) { var d = r.result; d.close(); indexedDB.deleteDatabase(r.result.name); return rej(new Error("absent")); } res(r.result); };
      r.onerror = function () { rej(r.error); };
    });
  }
  function toBlob(v) { if (v instanceof Blob) return v; if (v instanceof ArrayBuffer) return new Blob([v]); if (ArrayBuffer.isView(v)) return new Blob([v.buffer.slice(v.byteOffset, v.byteOffset + v.byteLength)]); return null; }
  function splitBlobs(rec) {            // top-level Blob fields -> stubs
    var data = {}, blobs = [];
    Object.keys(rec).forEach(function (f) { var b = toBlob(rec[f]); if (b) { blobs.push({ field: f, blob: b }); data[f] = { __blob: { size: b.size, type: b.type || "" } }; } else data[f] = rec[f]; });
    return { data: data, blobs: blobs };
  }
  async function scan() {
    var recs = {}, i;
    var add = function (store, rkey, data, extra) { recs[key(store, rkey)] = Object.assign({ store: store, rkey: String(rkey), data: data, blobs: [] }, extra || {}); };
    lsKeys().forEach(function (k) {
      var raw = localStorage.getItem(k); if (raw == null) return;
      var sp = SPLIT[k];
      if (sp) { var j = null; try { j = JSON.parse(raw); } catch (e) {}
        if (sp === "history" && Array.isArray(j)) { j.forEach(function (h) { if (h && h.id != null) add("history", h.id, h); }); return; }
        if (sp !== "history" && j && typeof j === "object" && !Array.isArray(j)) { Object.keys(j).forEach(function (x) { add(sp, x, j[x]); }); return; } }
      add("ls_key", k, { raw: raw });
    });
    var dbs = await idbList(), errs = [];
    for (i = 0; i < dbs.length; i++) {
      var db; try { db = await openIdb(dbs[i], false); } catch (e) { continue; }
      try { var names = Array.prototype.slice.call(db.objectStoreNames);
        for (var n = 0; n < names.length; n++) { if (SKIP_IDB_STORES[names[n]]) continue;
          var os = db.transaction(names[n], "readonly").objectStore(names[n]), kp = os.keyPath, rows = await req(os.getAll());
          rows.forEach(function (r) { if (!r || typeof r !== "object" || typeof kp !== "string" || r[kp] == null) return; var sb = splitBlobs(r); add("idb:" + dbs[i] + "/" + names[n], r[kp], sb.data, { blobs: sb.blobs }); }); }
      } catch (e) { errs.push(dbs[i] + ": " + e.message); } finally { db.close(); }
    }
    Object.keys(recs).forEach(function (k) { recs[k].hash = hashOf(recs[k].data); });
    return { recs: recs, errs: errs };
  }

  /* ---------- write cloud data back to this phone ---------- */
  function lsGetJson(k, d) { try { var v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch (e) { return d; } }
  async function applyLocal(store, rkey, data, blobs, del) {
    var sk = Object.keys(SPLIT).filter(function (k) { return SPLIT[k] === store; })[0];
    if (sk) { var cur;
      if (store === "history") { cur = lsGetJson(sk, []); if (!Array.isArray(cur)) cur = []; var i = cur.findIndex(function (h) { return h && String(h.id) === String(rkey); });
        if (del) { if (i >= 0) cur.splice(i, 1); } else if (i >= 0) cur[i] = data; else cur.unshift(data); }
      else { cur = lsGetJson(sk, {}); if (!cur || typeof cur !== "object" || Array.isArray(cur)) cur = {}; if (del) delete cur[rkey]; else cur[rkey] = data; }
      localStorage.setItem(sk, JSON.stringify(cur)); return; }
    if (store === "ls_key") { if (del) return; if (FILL_ONLY.test(rkey) && localStorage.getItem(rkey) != null) return; localStorage.setItem(rkey, data.raw); return; }
    var m = /^idb:([^/]+)\/(.+)$/.exec(store); if (!m) throw new Error("unknown store " + store);
    var db = await openIdb(m[1], true);
    try { if (!db.objectStoreNames.contains(m[2])) return;
      var os0 = db.transaction(m[2], "readonly").objectStore(m[2]), kp = os0.keyPath;
      var tx = db.transaction(m[2], "readwrite"), os = tx.objectStore(m[2]), done = new Promise(function (res, rej) { tx.oncomplete = res; tx.onabort = tx.onerror = function () { rej(tx.error); }; });
      if (del) os.delete(isNaN(+rkey) || typeof data[kp] === "string" ? rkey : (data && typeof data[kp] === "number" ? +rkey : rkey));
      else { var rec = Object.assign({}, data); Object.keys(rec).forEach(function (f) { if (rec[f] && rec[f].__blob) rec[f] = blobs[f]; }); os.put(rec); }
      await done;
    } finally { db.close(); }
  }
  async function deleteLocalIdb(store, rkey, localRec) {   // key type must match the stored key (number vs string)
    var m = /^idb:([^/]+)\/(.+)$/.exec(store), db = await openIdb(m[1], true);
    try { var os0 = db.transaction(m[2], "readonly").objectStore(m[2]), kp = os0.keyPath, kv = localRec && localRec.data ? localRec.data[kp] : rkey;
      var tx = db.transaction(m[2], "readwrite"); tx.objectStore(m[2]).delete(kv); await new Promise(function (res, rej) { tx.oncomplete = res; tx.onerror = tx.onabort = function () { rej(tx.error); }; }); } finally { db.close(); }
  }

  /* ---------- cloud paths / blobs ---------- */
  async function blobPath(rec, field, sha) { var id = await S.sha256hex(new TextEncoder().encode(D.name + "|" + rec.store + "|" + rec.rkey + "|" + field)); return st.owner + "/" + D.slug + "/" + id.slice(0, 24) + "-" + sha.slice(0, 16); }
  async function uploadBlobs(rec) {            // returns data with full __blob stubs. Content-addressed => re-running never duplicates, interrupted uploads resume.
    var data = JSON.parse(JSON.stringify(rec.data)), filesRows = [];
    for (var i = 0; i < rec.blobs.length; i++) {
      var b = rec.blobs[i], sha = await S.sha256hex(b.blob), path = await blobPath(rec, b.field, sha);
      var have = await S.remoteSize(path);
      if (have !== b.blob.size) { await S.upload(path, b.blob, b.blob.type); have = await S.remoteSize(path); if (have !== b.blob.size) throw new Error("Upload verification failed for " + rec.rkey); }
      data[b.field] = { __blob: { path: path, size: b.blob.size, type: b.blob.type || "", sha: sha } };
      filesRows.push({ district: D.name, path: path, store: rec.store, rkey: rec.rkey, field: b.field, size: b.blob.size, mime: b.blob.type || "", sha256: sha });
    }
    return { data: data, files: filesRows };
  }

  /* ---------- one synchronisation cycle ---------- */
  async function pushPhase(local, idx, force, rep) {
    var ix = {}; idx.forEach(function (e) { ix[e.k] = e; });
    var now = Date.now(), up = [], dels = [];
    Object.keys(local).forEach(function (k) { var r = local[k], e = ix[k]; if (!e || e.h !== r.hash || e.del) up.push(r); });
    idx.forEach(function (e) { if (!local[e.k] && !e.del) dels.push(e); });
    // ls_key removals are never propagated (a cleared draft must not erase another device's draft)
    dels = dels.filter(function (e) { if (e.k.indexOf("ls_key|") === 0) { idxDel(e.k); return false; } return true; });
    st.pend = { rec: up.length + dels.length, files: up.reduce(function (n, r) { return n + r.blobs.length; }, 0) };
    var limit = Math.max(10, Math.ceil(idx.length * 0.2));
    if (dels.length > limit && !force.deletes) { st.held = dels.length; dels = []; } else st.held = 0;
    var batch = [], batchRecs = [];
    var flush = async function () {
      if (!batch.length) return;
      var res = await S.rpc("sync_push", { p_items: batch }), byK = {}; res.forEach(function (x) { byK[key(x.store, x.rkey)] = x; });
      for (var i = 0; i < batchRecs.length; i++) { var br = batchRecs[i], x = byK[br.k]; if (!x) continue;
        if (x.status === "conflict_cloud_newer") { await addConflict({ store: br.store, rkey: br.rkey, kind: "local copy (cloud was newer)", data: br.localData }); rep.conflicts++; await idxDel(br.k); /* next pull brings cloud copy */ await mset("pullRev", Math.min(await mget("pullRev", 0), x.rev - 1)); continue; }
        if (x.status === "conflict_local_newer") rep.conflicts++;
        await idxPut({ k: br.k, h: br.hash, rev: x.rev, del: !!br.del, ts: Date.now() }); rep.pushed++; }
      batch = []; batchRecs = [];
    };
    var work = up.map(function (r) { return { r: r }; }).concat(dels.map(function (e) { return { e: e }; })), n = 0;
    for (var w = 0; w < work.length; w++) {
      var it = work[w], k = it.r ? key(it.r.store, it.r.rkey) : it.e.k, e0 = ix[k];
      if (e0 && e0.fail && e0.fail.next > now && !force.now) { rep.deferred++; continue; }
      try {
        st.prog = "Uploading " + (++n) + " of " + work.length;
        if (it.r) { var up1 = await uploadBlobs(it.r);
          if (up1.files.length) await S.upsert("sync_files", up1.files, "owner,path");
          batch.push({ district: D.name, store: it.r.store, rkey: it.r.rkey, data: up1.data, deleted: false, base_rev: e0 && e0.rev != null ? e0.rev : -1, client_ts: numTs(it.r.data) || (e0 && e0.dts) || now, device_id: devId() });
          batchRecs.push({ k: k, store: it.r.store, rkey: it.r.rkey, hash: it.r.hash, localData: it.r.data }); }
        else { var p = it.e.k.indexOf("|"); batch.push({ district: D.name, store: it.e.k.slice(0, p), rkey: it.e.k.slice(p + 1), deleted: true, base_rev: it.e.rev != null ? it.e.rev : -1, client_ts: now, device_id: devId() });
          batchRecs.push({ k: k, store: it.e.k.slice(0, p), rkey: it.e.k.slice(p + 1), hash: it.e.h, del: true }); }
        if (batch.length >= 20) await flush();
      } catch (e) { if (e.offline) throw e; if (e.status === 401) throw e; var f = (e0 && e0.fail) || { n: 0 }; f.n++; f.msg = e.message; f.next = now + Math.min(300000 * 3, 5000 * Math.pow(2, f.n));
        await idxPut(Object.assign({ k: k, h: null }, e0 || {}, { fail: f })); rep.failed++; st.errors.unshift(new Date().toLocaleTimeString() + " – " + e.message); batch = batch.filter(function (b) { return key(b.store, b.rkey) !== k; }); batchRecs = batchRecs.filter(function (b) { return b.k !== k; }); }
    }
    await flush();
  }
  function numTs(d) { var v = d && (d.updatedAt || d.u); return typeof v === "number" ? v : 0; }

  async function pullPhase(local, idx, rep, firstMerge) {
    var ix = {}; idx.forEach(function (e) { ix[e.k] = e; });
    var rev = await mget("pullRev", 0), more = true;
    while (more) {
      var rows = await S.select("sync_records", "district=eq." + encodeURIComponent(D.name) + "&rev=gt." + rev + "&order=rev.asc&limit=200");
      more = rows.length === 200;
      for (var i = 0; i < rows.length; i++) { var r = rows[i], k = key(r.store, r.rkey), e = ix[k], l = local[k];
        try {
          if (e && e.rev === r.rev) { rev = r.rev; continue; }              // that is our own push
          var localChanged = l ? (!e || e.h !== l.hash) : false;
          if (l && localChanged) {                                           // both sides have something
            if (!r.deleted && hashOf(r.data) === l.hash) { await idxPut({ k: k, h: l.hash, rev: r.rev, ts: Date.now() }); rev = r.rev; continue; }
            var cloudWins = !firstMerge && !r.deleted && (r.client_ts || 0) > (numTs(l.data) || (e && e.dts) || 0) && e;
            if (cloudWins) { await addConflict({ store: l.store, rkey: l.rkey, kind: "local copy replaced by newer cloud copy", data: l.data }); rep.conflicts++; }
            else { await idxPut(Object.assign({}, e || { k: k, h: null }, { k: k, rev: r.rev, del: false })); rev = r.rev; rep.conflicts += (e ? 1 : 0); continue; }   // local wins; next push updates cloud (old cloud copy archived server-side)
          }
          if (r.deleted) { if (l) { if (l.store.indexOf("idb:") === 0) await deleteLocalIdb(l.store, l.rkey, l); else await applyLocal(l.store, l.rkey, null, null, true);
              await addConflict({ store: l.store, rkey: l.rkey, kind: "deleted on another device (copy kept here)", data: l.data }); rep.deleted++; st.needReload = true; }
            await idxPut({ k: k, h: l ? l.hash : "-", rev: r.rev, del: true, ts: Date.now() }); rev = r.rev; continue; }
          var blobs = {}, fields = Object.keys(r.data || {});
          for (var f = 0; f < fields.length; f++) { var v = r.data[fields[f]]; if (v && v.__blob && v.__blob.path) { st.prog = "Downloading file…"; var bl = await S.download(v.__blob.path); blobs[fields[f]] = v.__blob.type ? new Blob([bl], { type: v.__blob.type }) : bl; } }
          await applyLocal(r.store, r.rkey, r.data, blobs, false);
          var skipped = r.store === "ls_key" && FILL_ONLY.test(r.rkey) && l;
          await idxPut({ k: k, h: skipped ? "-" : hashOf(r.data), rev: r.rev, ts: Date.now() }); rep.pulled++; if (!skipped) st.needReload = true;
        } catch (e2) { if (e2.offline || e2.status === 401) throw e2; rep.failed++; st.errors.unshift("Download " + r.store + "/" + r.rkey + ": " + e2.message); return rev; /* stop here; retried next cycle, pullRev not advanced past it */ }
        rev = r.rev;
      }
      await mset("pullRev", rev);
    }
    return rev;
  }

  async function ensureAuth() {
    if (!S.configured()) { st.authz = null; st.msg = "Cloud is not configured (placeholders in cloud-config.js)."; return false; }
    var fin = await S.finishSignIn(); if (fin.status === "error") st.msg = "Sign-in error: " + fin.message;
    var ses = S.session(); if (!ses) { st.owner = null; st.authz = null; return false; }
    st.owner = ses.user && ses.user.id; st.email = ses.user && ses.user.email;
    if (st.authz == null) { var ok = await S.isOwner(); st.authz = ok; if (!ok) { st.msg = "This Google account (" + (st.email || "?") + ") is not the authorised owner. Nothing was uploaded."; await S.signOut(); st.owner = null; return false; } }
    return st.authz === true;
  }

  async function cycle(opt) {
    opt = opt || {}; if (st.running) return null;
    if (!navigator.onLine) { st.offline = true; render(); return null; }
    st.running = true; st.errors = opt.keepErrors ? st.errors : []; var rep = { pushed: 0, pulled: 0, deleted: 0, conflicts: 0, failed: 0, deferred: 0 }; render();
    try {
      if (!(await ensureAuth())) return null;
      var mig = await mget("mig", null); if (!mig || (mig.state !== "done" && !opt.migrating)) { st.msg = "Migration not started"; return null; }
      st.offline = false; st.msg = "";
      var sc = await scan(); sc.errs.forEach(function (x) { st.errors.push(x); });
      var idx = await idxAll();
      var first = !!opt.migrating && !(await mget("firstPullDone", false));
      await pullPhase(sc.recs, idx, rep, first); if (first) await mset("firstPullDone", true);
      sc = await scan(); idx = await idxAll();                               // state after pull
      await pushPhase(sc.recs, idx, { now: !!opt.now, deletes: !!opt.confirmDeletes }, rep);
      var after = await pendingCount(); st.pend = after;
      if (!rep.failed && !after.rec) { await mset("lastSync", Date.now()); await mset("lastErr", ""); }
      else if (rep.failed) await mset("lastErr", st.errors[0] || "Some items failed");
      heartbeat(after);
      return rep;
    } catch (e) { if (e.offline) { st.offline = true; } else { st.errors.unshift(e.message); await mset("lastErr", e.message); } return null; }
    finally { st.running = false; st.prog = ""; render(); }
  }
  async function pendingCount() { var sc = await scan(), idx = await idxAll(), ix = {}; idx.forEach(function (e) { ix[e.k] = e; }); var rec = 0, files = 0;
    Object.keys(sc.recs).forEach(function (k) { var e = ix[k]; if (!e || e.h !== sc.recs[k].hash || e.del) { rec++; files += sc.recs[k].blobs.length; } });
    idx.forEach(function (e) { if (!sc.recs[e.k] && !e.del && e.k.indexOf("ls_key|") !== 0) rec++; }); return { rec: rec, files: files }; }
  async function heartbeat(p) { try { await S.upsert("sync_status", [{ district: D.name, device_id: devId(), last_sync_at: new Date(await mget("lastSync", 0) || Date.now()).toISOString(), pending: p.rec, failed: st.errors.length, last_error: st.errors[0] || null, app_version: APP_VER, updated_at: new Date().toISOString() }], "owner,district,device_id"); } catch (e) {} }

  /* ---------- migration (first login) ---------- */
  async function safetyBackup() {                // complete raw dump of this district; downloads as a file
    var parts = ['{"app":"gsda-safety-dump","version":1,"district":' + JSON.stringify(D.name) + ',"created":' + JSON.stringify(new Date().toISOString()) + ',"ls":{'], first = true;
    lsKeys().forEach(function (k) { parts.push((first ? "" : ",") + JSON.stringify(k) + ":" + JSON.stringify(localStorage.getItem(k))); first = false; });
    parts.push('},"idb":{'); var dbs = await idbList(), fd = true;
    for (var i = 0; i < dbs.length; i++) { var db; try { db = await openIdb(dbs[i], false); } catch (e) { continue; }
      try { var stores = []; var names = Array.prototype.slice.call(db.objectStoreNames);
        for (var n = 0; n < names.length; n++) { if (names[n] === "tiles") continue; var rows = await req(db.transaction(names[n], "readonly").objectStore(names[n]).getAll()), out = [];
          for (var r = 0; r < rows.length; r++) { var o = {}, row = rows[r]; for (var f in row) { var b = toBlob(row[f]); o[f] = b ? { __b64: await b2b64(b), type: b.type } : row[f]; } out.push(o); }
          stores.push(JSON.stringify(names[n]) + ":" + JSON.stringify(out)); }
        parts.push((fd ? "" : ",") + JSON.stringify(dbs[i]) + ":{" + stores.join(",") + "}"); fd = false; } finally { db.close(); } }
    parts.push("}}"); var blob = new Blob(parts, { type: "application/json" });
    var name = "GSDA-safety-backup-" + D.slug + "-" + new Date().toISOString().slice(0, 10) + ".json";
    await mset("safety", { at: Date.now(), name: name, size: blob.size });
    if (window.dlFile) await window.dlFile(blob, name); else { var a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; document.body.append(a); a.click(); a.remove(); setTimeout(function () { URL.revokeObjectURL(a.href); }, 20000); }
    return blob.size;
  }
  function b2b64(b) { return new Promise(function (res, rej) { var r = new FileReader(); r.onload = function () { res(String(r.result).split(",")[1] || ""); }; r.onerror = function () { rej(r.error); }; r.readAsDataURL(b); }); }
  async function restoreDump(file) {            // MERGE ONLY: adds what is missing, never overwrites or deletes
    var d = JSON.parse(await file.text()); if (!d || d.app !== "gsda-safety-dump") throw new Error("Not a safety backup file");
    if (d.district !== D.name) throw new Error("This backup belongs to " + d.district);
    var added = 0; Object.keys(d.ls || {}).forEach(function (k) { if (localStorage.getItem(k) == null) { localStorage.setItem(k, d.ls[k]); added++; } });
    var names = Object.keys(d.idb || {});
    for (var i = 0; i < names.length; i++) { var db = await openIdb(names[i], true);
      try { var ss = Object.keys(d.idb[names[i]]); for (var s = 0; s < ss.length; s++) { if (!db.objectStoreNames.contains(ss[s])) continue; var kp = db.transaction(ss[s], "readonly").objectStore(ss[s]).keyPath;
        var have = {}; (await req(db.transaction(ss[s], "readonly").objectStore(ss[s]).getAllKeys())).forEach(function (k) { have[String(k)] = 1; });
        for (var r = 0; r < d.idb[names[i]][ss[s]].length; r++) { var rec = d.idb[names[i]][ss[s]][r]; if (have[String(rec[kp])]) continue;
          Object.keys(rec).forEach(function (f) { if (rec[f] && rec[f].__b64 !== undefined) { var bin = atob(rec[f].__b64), u = new Uint8Array(bin.length); for (var q = 0; q < bin.length; q++) u[q] = bin.charCodeAt(q); rec[f] = new Blob([u], { type: rec[f].type }); } });
          var tx = db.transaction(ss[s], "readwrite"); tx.objectStore(ss[s]).put(rec); await new Promise(function (res, rej) { tx.oncomplete = res; tx.onabort = function () { rej(tx.error); }; }); added++; } } } finally { db.close(); } }
    st.needReload = true; return added;
  }
  async function verifyCloud() {                // compares every synced record + file with what is really in the cloud
    var sc = await scan(), idx = await idxAll(), ix = {}; idx.forEach(function (e) { ix[e.k] = e; });
    var cloud = {}, off = 0, rows;
    do { rows = await S.select("sync_records", "district=eq." + encodeURIComponent(D.name) + "&select=store,rkey,data,deleted&order=rev.asc&limit=300&offset=" + off); rows.forEach(function (r) { cloud[key(r.store, r.rkey)] = r; }); off += rows.length; } while (rows.length === 300);
    var files = {}; off = 0; do { rows = await S.select("sync_files", "district=eq." + encodeURIComponent(D.name) + "&select=path,size&limit=1000&offset=" + off); rows.forEach(function (r) { files[r.path] = +r.size; }); off += rows.length; } while (rows.length === 1000);
    var bad = [], ok = 0, nfiles = 0;
    for (var k in sc.recs) { var l = sc.recs[k], c = cloud[k], miss = !c || c.deleted || hashOf(c.data) !== l.hash;
      if (!miss) l.blobs.forEach(function (b) { var ref = c.data[b.field] && c.data[b.field].__blob; if (!ref || files[ref.path] !== b.blob.size) miss = true; else nfiles++; });
      if (miss) { bad.push(k); var e = ix[k]; if (e) await idxPut(Object.assign({}, e, { h: null })); } else ok++; }
    return { local: Object.keys(sc.recs).length, ok: ok, bad: bad.length, files: nfiles, badKeys: bad.slice(0, 20) };
  }
  async function startMigration() {
    var mig = (await mget("mig", null)) || {}; if (mig.state === "done") return;
    try {
      if (!mig.safetyDone) { st.prog = "Creating safety backup…"; render(); var sz = await safetyBackup(); mig.safetyDone = true; mig.safetySize = sz; }
      mig.state = "uploading"; mig.started = mig.started || Date.now(); await mset("mig", mig); render();
      var rep = await cycle({ migrating: true, now: true });
      if (!rep) { mig.msg = "Waiting – will resume automatically when the connection / sign-in is back"; await mset("mig", mig); return; }
      mig.state = "verifying"; await mset("mig", mig); st.prog = "Verifying uploaded data…"; render();
      var v = await verifyCloud(); mig.verify = v;
      if (v.bad === 0) { mig.state = "done"; mig.finished = Date.now(); mig.msg = ""; } else { mig.state = "uploading"; mig.msg = v.bad + " item(s) did not verify – retrying"; }
      await mset("mig", mig);
      if (mig.state !== "done") { var r2 = await cycle({ migrating: true, now: true }); if (r2) { v = await verifyCloud(); mig.verify = v; if (!v.bad) { mig.state = "done"; mig.finished = Date.now(); mig.msg = ""; } await mset("mig", mig); } }
    } catch (e) { mig.msg = e.message; await mset("mig", mig); st.errors.unshift(e.message); }
    finally { st.prog = ""; render(); }
  }

  /* ---------- UI: "Cloud Sync" section inside Backup & Restore ---------- */
  var ago = function (t) { if (!t) return "never"; var s = Math.round((Date.now() - t) / 1000); if (s < 60) return "just now"; if (s < 3600) return Math.round(s / 60) + " min ago"; if (s < 86400) return Math.round(s / 3600) + " h ago"; return new Date(t).toLocaleString(); };
  var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); };
  async function render() {
    var m = $("csMount"); if (!m) return;
    var mig = (await mget("mig", null)) || {}, last = await mget("lastSync", 0), lerr = await mget("lastErr", ""), auto = await mget("auto", true), cf = await sx("conflicts", "readonly", function (s) { return s.count(); }).catch(function () { return 0; });
    var signed = !!S.session(), conf = S.configured(), h = "";
    h += '<div class="bkc" id="csBox"><h4>Cloud Sync (Supabase)</h4>';
    h += '<p class="bkp">Your data stays on this phone first. When online it is also copied to your private cloud. District: <b>' + esc(D.name) + "</b></p>";
    h += '<p class="bkp">Connection: <b>' + (!conf ? "not configured" : signed ? "connected as " + esc((S.session().user || {}).email || "Google account") : "not connected") + "</b>" + (st.offline || !navigator.onLine ? " · <b>offline</b>" : "") + "</p>";
    var ms = mig.state === "done" ? "complete (" + new Date(mig.finished).toLocaleDateString() + ")" : mig.state === "uploading" ? "in progress" : mig.state === "verifying" ? "verifying" : "not started";
    h += '<p class="bkp">Migration: <b>' + ms + "</b>" + (mig.msg ? " – " + esc(mig.msg) : "") + "</p>";
    h += '<p class="bkp">Automatic sync: <b>' + (mig.state === "done" ? (auto ? "on" : "paused") : "starts after migration") + "</b> · Pending: <b>" + st.pend.rec + "</b> record(s), <b>" + st.pend.files + "</b> file(s) · Last successful sync: <b>" + ago(last) + "</b></p>";
    if (st.prog) h += '<p class="bkp"><b>' + esc(st.prog) + "</b></p>";
    if (st.msg) h += '<p class="bkp" style="color:#b3261e">' + esc(st.msg) + "</p>";
    if (lerr || st.errors.length) h += '<p class="bkp" style="color:#b3261e">Last error: ' + esc(st.errors[0] || lerr) + "</p>";
    if (st.held) h += '<p class="bkp" style="color:#b3261e"><b>' + st.held + ' records are missing on this phone.</b> They were NOT deleted in the cloud.</p><div class="bkr"><button id="csRestoreHeld" class="pri" type="button">Restore them from cloud</button><button id="csDelHeld" type="button">Delete them in cloud</button></div>';
    if (cf) h += '<p class="bkp">' + cf + ' conflict copy(ies) kept on this phone. <a href="#" style="color:inherit;text-decoration:underline;font-weight:600" id="csCf">Download</a></p>';
    if (st.needReload) h += '<div class="bkr"><button id="csReload" class="pri" type="button">Cloud data downloaded – tap to reload</button></div>';
    h += '<div class="bkr">';
    if (conf && !signed) h += '<button id="csIn" class="pri" type="button">Connect Google account</button>';
    if (signed && mig.state !== "done") h += '<button id="csMig" class="pri" type="button"' + (st.running ? " disabled" : "") + ">" + (mig.state ? "Resume migration" : "Create safety backup &amp; start migration") + "</button>";
    if (signed && mig.state === "done") h += '<button id="csNow" class="pri" type="button"' + (st.running ? " disabled" : "") + ">Sync Now</button><button id=\"csAuto\" type=\"button\">" + (auto ? "Pause auto-sync" : "Resume auto-sync") + "</button>";
    if (signed) h += '<button id="csOut" type="button">Sign out</button>';
    h += "</div>";
    if (signed) h += '<p class="bkp"><a href="#" style="color:inherit;text-decoration:underline;font-weight:600" id="csVer">Verify cloud copy</a> · <a href="#" style="color:inherit;text-decoration:underline;font-weight:600" id="csRd">Restore from safety backup file</a><input id="csRf" type="file" accept=".json,application/json" hidden></p><p class="bkp" id="csVr"></p>';
    h += "</div>"; m.innerHTML = h;
    var on = function (id, f) { var b = $(id); if (b) b.onclick = function (ev) { ev.preventDefault(); f(); }; };
    on("csIn", function () { S.signIn(location.origin + "/"); });
    on("csOut", async function () { await S.signOut(); st.authz = null; render(); });
    on("csMig", startMigration);
    on("csNow", async function () { await cycle({ now: true, keepErrors: false }); });
    on("csAuto", async function () { await mset("auto", !auto); render(); });
    on("csReload", function () { window.__noAutosave = true; location.reload(); });
    on("csCf", async function () { var all = await sx("conflicts", "readonly", function (s) { return s.getAll(); }); var b = new Blob([JSON.stringify(all, null, 1)], { type: "application/json" }); var a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = "conflict-copies-" + D.slug + ".json"; a.click(); });
    on("csVer", async function () { $("csVr").textContent = "Verifying…"; try { var v = await verifyCloud(); $("csVr").textContent = v.bad ? v.bad + " of " + v.local + " records differ from the cloud – run Sync Now." : "All " + v.ok + " records and " + v.files + " files verified in the cloud."; } catch (e) { $("csVr").textContent = "Could not verify: " + e.message; } });
    on("csRd", function () { $("csRf").value = ""; $("csRf").click(); });
    if ($("csRf")) $("csRf").onchange = async function (e) { try { var n = await restoreDump(e.target.files[0]); $("csVr").textContent = "Added " + n + " missing item(s). Nothing was overwritten."; render(); } catch (x) { $("csVr").textContent = x.message; } };
    on("csRestoreHeld", async function () { var idx = await idxAll(), sc = await scan(); for (var i = 0; i < idx.length; i++) if (!sc.recs[idx[i].k] && idx[i].k.indexOf("ls_key|") !== 0) await idxDel(idx[i].k); await mset("pullRev", 0); st.held = 0; await cycle({ now: true }); });
    on("csDelHeld", async function () { if (confirm("Mark these " + st.held + " records as deleted in the cloud? (Cloud keeps recoverable copies.)")) await cycle({ now: true, confirmDeletes: true }); });
  }

  /* ---------- triggers ---------- */
  var timer = null;
  async function auto() { if (document.visibilityState === "hidden") return; var mig = await mget("mig", null); if (!mig || mig.state !== "done" || !(await mget("auto", true))) { var p = await pendingCount().catch(function () { return st.pend; }); st.pend = p; render(); return; } if (S.session()) cycle({}); }
  function boot() {
    render(); window.addEventListener("online", function () { st.offline = false; auto(); });
    window.addEventListener("offline", function () { st.offline = true; render(); });
    document.addEventListener("visibilitychange", function () { if (document.visibilityState === "visible") auto(); });
    window.addEventListener("w10k:changed", function () { clearTimeout(timer); timer = setTimeout(auto, 4000); });
    setInterval(auto, 30000); setTimeout(async function () { var fin = await S.finishSignIn(); if (fin.status === "error") { st.msg = fin.message; } auto(); }, 1500);
  }
  window.CloudSync = { cycle: cycle, scan: scan, state: function () { return st; }, startMigration: startMigration, verify: verifyCloud, render: render, idxAll: idxAll, mget: mget, mset: mset, safetyBackup: safetyBackup, restoreDump: restoreDump, pending: pendingCount };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
