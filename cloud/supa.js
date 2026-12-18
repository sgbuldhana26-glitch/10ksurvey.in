/* Minimal Supabase client (no dependency): Google OAuth (PKCE), session refresh, REST/RPC, private Storage.
   Used by the app (cloud/sync.js) and by the dashboard. Only the public anon key is ever used. */
(function () {
  "use strict";
  var C = window.CLOUD_CONFIG || {}, SK = "gsda_cloud_session_v1", VK = "gsda_cloud_pkce_v1", CK = "gsda_cloud_code_v1";
  var RLS = function () { return window.__REAL_LS || window.localStorage; };   // real storage, never district-scoped
  var configured = function () { return /^https:\/\/[a-z0-9-]+\.supabase\.co$/i.test(C.SUPABASE_URL || "") && !/YOUR-/.test(C.SUPABASE_ANON_KEY || "YOUR-"); };
  var BUCKET = C.BUCKET || "survey-files", listeners = [], refreshing = null, exchanging = null;
  function emit(t, d) { listeners.forEach(function (f) { try { f(t, d); } catch (e) {} }); }
  function jget(k) { try { return JSON.parse(RLS().getItem(k) || "null"); } catch (e) { return null; } }
  function jset(k, v) { RLS().setItem(k, JSON.stringify(v)); }
  function b64u(buf) { var s = "", b = new Uint8Array(buf); for (var i = 0; i < b.length; i++) s += String.fromCharCode(b[i]); return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""); }
  async function sha256(buf) { return crypto.subtle.digest("SHA-256", buf); }
  function hex(buf) { return Array.prototype.map.call(new Uint8Array(buf), function (x) { return ("0" + x.toString(16)).slice(-2); }).join(""); }
  function err(msg, status, offline) { var e = new Error(msg); e.status = status; e.offline = !!offline; return e; }

  async function raw(url, opt) {            // fetch wrapper: network failure => e.offline = true
    try { return await fetch(url, opt); } catch (e) { throw err("No internet connection", 0, true); }
  }
  function hdr(extra, token) {
    var h = { apikey: C.SUPABASE_ANON_KEY }; if (token) h.Authorization = "Bearer " + token;
    for (var k in (extra || {})) h[k] = extra[k]; return h;
  }
  function saveSession(s) {
    if (!s || !s.access_token) return null;
    var ses = { access_token: s.access_token, refresh_token: s.refresh_token, expires_at: s.expires_at || (Math.floor(Date.now() / 1000) + (s.expires_in || 3600)), user: s.user || (jget(SK) || {}).user || null };
    jset(SK, ses); emit("session", ses); return ses;
  }
  function session() { return jget(SK); }
  async function refresh() {
    if (refreshing) return refreshing;
    refreshing = (async function () {
      var s = session(); if (!s || !s.refresh_token) throw err("Not signed in", 401);
      var r = await raw(C.SUPABASE_URL + "/auth/v1/token?grant_type=refresh_token", { method: "POST", headers: hdr({ "Content-Type": "application/json" }), body: JSON.stringify({ refresh_token: s.refresh_token }) });
      if (r.status === 400 || r.status === 401) { RLS().removeItem(SK); emit("signedout", "expired"); throw err("Session expired – please sign in again", 401); }
      if (!r.ok) throw err("Could not refresh session (" + r.status + ")", r.status);
      return saveSession(await r.json());
    })();
    try { return await refreshing; } finally { refreshing = null; }
  }
  async function token() {
    var s = session(); if (!s) return null;
    if (s.expires_at - 60 < Date.now() / 1000) s = await refresh();
    return s.access_token;
  }
  async function authed(url, opt, retry) {
    var t = await token(); if (!t) throw err("Not signed in", 401);
    opt = opt || {}; opt.headers = hdr(opt.headers, t);
    var r = await raw(url, opt);
    if (r.status === 401 && !retry) { await refresh(); return authed(url, opt, true); }
    return r;
  }
  async function jres(r) {
    var txt = await r.text(), j = null; try { j = txt ? JSON.parse(txt) : null; } catch (e) { if (r.ok) throw err("Unexpected (non-JSON) response – probably offline", r.status, true); }
    if (!r.ok) throw err((j && (j.message || j.error_description || j.error || j.hint)) || ("Request failed (" + r.status + ")"), r.status);
    return j;
  }

  /* ----- Google sign-in (OAuth PKCE through Supabase Auth) ----- */
  async function signIn(redirectTo) {
    if (!configured()) throw err("Cloud is not configured yet (cloud-config.js still has placeholders)");
    var v = new Uint8Array(48); crypto.getRandomValues(v); var verifier = b64u(v);
    var challenge = b64u(await sha256(new TextEncoder().encode(verifier)));
    redirectTo = redirectTo || (location.origin + "/");
    jset(VK, { v: verifier, t: Date.now(), r: redirectTo });
    location.href = C.SUPABASE_URL + "/auth/v1/authorize?provider=google&redirect_to=" + encodeURIComponent(redirectTo) +
      "&code_challenge=" + challenge + "&code_challenge_method=s256&prompt=select_account";
  }
  /* Capture ?code= as early as possible (this file loads before the district login) and keep it until exchanged. */
  function captureRedirect() {
    try {
      var u = new URL(location.href), code = u.searchParams.get("code"), ed = u.searchParams.get("error_description") || new URLSearchParams(u.hash.replace(/^#/, "")).get("error_description");
      if (ed) { jset(CK, { error: ed, t: Date.now() }); }
      else if (code && jget(VK)) { jset(CK, { code: code, t: Date.now() }); }
      else return;
      ["code", "error", "error_code", "error_description"].forEach(function (p) { u.searchParams.delete(p); });
      history.replaceState(null, "", u.pathname + (u.search || "") + (u.hash && /error/.test(u.hash) ? "" : u.hash));
    } catch (e) {}
  }
  async function finishSignIn() {           // exchanges a captured code for a session; safe to call repeatedly
    var c = jget(CK); if (!c) return { status: "none" };
    if (c.error) { RLS().removeItem(CK); return { status: "error", message: c.error }; }
    if (exchanging) return exchanging;
    exchanging = (async function () {
      var p = jget(VK); if (!p || Date.now() - c.t > 10 * 60e3) { RLS().removeItem(CK); return { status: "error", message: "Sign-in expired – please try again" }; }
      var r = await raw(C.SUPABASE_URL + "/auth/v1/token?grant_type=pkce", { method: "POST", headers: hdr({ "Content-Type": "application/json" }), body: JSON.stringify({ auth_code: c.code, code_verifier: p.v }) });
      var j = null; try { j = await r.json(); } catch (e) {}
      if (!r.ok) { RLS().removeItem(CK); RLS().removeItem(VK); return { status: "error", message: (j && (j.error_description || j.msg || j.message)) || "Sign-in failed" }; }
      RLS().removeItem(CK); RLS().removeItem(VK); saveSession(j); return { status: "ok" };
    })();
    try { return await exchanging; } catch (e) { return { status: "retry", message: e.message }; } finally { exchanging = null; }
  }
  async function signOut() {
    try { var t = (session() || {}).access_token; if (t) await raw(C.SUPABASE_URL + "/auth/v1/logout", { method: "POST", headers: hdr({}, t) }); } catch (e) {}
    RLS().removeItem(SK); emit("signedout", "manual");
  }
  async function isOwner() { var r = await authed(C.SUPABASE_URL + "/rest/v1/rpc/is_owner", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }); return (await jres(r)) === true; }

  /* ----- data API ----- */
  async function select(table, query, opt) {
    var r = await authed(C.SUPABASE_URL + "/rest/v1/" + table + (query ? "?" + query : ""), { headers: Object.assign({ Accept: "application/json" }, (opt && opt.headers) || {}) });
    var j = await jres(r); if (opt && opt.withCount) return { rows: j, count: +((r.headers.get("content-range") || "").split("/")[1]) || (j || []).length }; return j;
  }
  async function rpc(name, args) { var r = await authed(C.SUPABASE_URL + "/rest/v1/rpc/" + name, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(args || {}) }); return jres(r); }
  async function upsert(table, rows, onConflict) {
    var r = await authed(C.SUPABASE_URL + "/rest/v1/" + table + "?on_conflict=" + onConflict, { method: "POST", headers: { "Content-Type": "application/json", Prefer: "resolution=merge-duplicates,return=minimal" }, body: JSON.stringify(rows) });
    if (!r.ok) await jres(r);
  }
  /* ----- private Storage ----- */
  function enc(p) { return p.split("/").map(encodeURIComponent).join("/"); }
  async function upload(path, blob, mime) {
    var r = await authed(C.SUPABASE_URL + "/storage/v1/object/" + BUCKET + "/" + enc(path), { method: "POST", headers: { "Content-Type": mime || blob.type || "application/octet-stream", "x-upsert": "true", "cache-control": "max-age=0" }, body: blob });
    await jres(r);
  }
  async function remoteSize(path) {
    var r = await authed(C.SUPABASE_URL + "/storage/v1/object/authenticated/" + BUCKET + "/" + enc(path), { method: "HEAD" });
    if (r.status === 404 || r.status === 400) return -1; if (!r.ok) throw err("Verify failed (" + r.status + ")", r.status);
    return +r.headers.get("content-length");
  }
  async function download(path) {
    var r = await authed(C.SUPABASE_URL + "/storage/v1/object/authenticated/" + BUCKET + "/" + enc(path), {});
    if (!r.ok) throw err("Download failed (" + r.status + ")", r.status); return r.blob();
  }
  async function signedUrl(path, secs) {
    var r = await authed(C.SUPABASE_URL + "/storage/v1/object/sign/" + BUCKET + "/" + enc(path), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ expiresIn: secs || 300 }) });
    var j = await jres(r); var u = j.signedURL || j.signedUrl; return /^https?:/.test(u) ? u : C.SUPABASE_URL + "/storage/v1" + u;
  }

  captureRedirect();
  window.Supa = { configured: configured, session: session, token: token, signIn: signIn, finishSignIn: finishSignIn, signOut: signOut, isOwner: isOwner,
    select: select, rpc: rpc, upsert: upsert, upload: upload, download: download, remoteSize: remoteSize, signedUrl: signedUrl,
    on: function (f) { listeners.push(f); }, sha256hex: async function (blobOrBuf) { var b = blobOrBuf.arrayBuffer ? await blobOrBuf.arrayBuffer() : blobOrBuf; return hex(await sha256(b)); }, BUCKET: BUCKET };
})();
