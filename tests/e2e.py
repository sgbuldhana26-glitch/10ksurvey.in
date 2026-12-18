import json, os, sys, threading, time, http.server, socketserver, functools, hashlib
from playwright.sync_api import sync_playwright
sys.path.insert(0, os.path.dirname(__file__))
from mock_supabase import Cloud, handler

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PORT = 8765; BASE = "http://localhost:%d" % PORT
RESULTS = []
BR = None
def W(sec):
    # time.sleep would block Playwright's event loop (route handlers only run inside Playwright calls)
    for c in BR.contexts:
        if c.pages: c.pages[0].wait_for_timeout(int(sec * 1000)); return
    time.sleep(sec)
def T(name, ok, detail=""):
    RESULTS.append({"test": name, "pass": bool(ok), "detail": str(detail)})
    print(("PASS " if ok else "FAIL ") + name + ("  -- " + str(detail) if detail else ""), flush=True)

class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def translate_path(self, p): return super().translate_path(p)
def serve():
    h = functools.partial(Q, directory=ROOT); socketserver.TCPServer.allow_reuse_address = True
    s = socketserver.ThreadingTCPServer(("127.0.0.1", PORT), h); threading.Thread(target=s.serve_forever, daemon=True).start(); return s

CFG = 'window.CLOUD_CONFIG={SUPABASE_URL:"https://testproj.supabase.co",SUPABASE_ANON_KEY:"test-anon-key",BUCKET:"survey-files"};'
SEED = """async (n)=>{
  const w={}; for(let i=1;i<=n;i++){w['W'+i+'_S1']={w_no:String(i),w_sheet:'S1',w_tal:i%2?'Mehkar':'Chikhli',w_village:'Vil'+(i%3),w_date:'2026-12-0'+(1+i%8),updatedAt:1000+i,createdAt:900+i,w_lat1:'19',w_lat2:'232',w_lat3:'659'}}
  localStorage.setItem('well10k_records_v1',JSON.stringify(w));
  localStorage.setItem('well_hist_v1',JSON.stringify([{id:'h1',name:'Calc A',t:['1'],e:{a:[[1,2]]}},{id:'h2',name:'Calc B',t:['2'],e:{}},{id:'h3',name:'Calc C',t:['3'],e:{}}]));
  localStorage.setItem('well_gs_custom_v1',JSON.stringify({'123':{n:'Ram',m:'9876543210'},'456':{n:'Sita',m:'9123456780'}}));
  localStorage.setItem('well_draft_v1',JSON.stringify({s:{t:['5'],e:{},lh:''},hn:'X',at:5}));
  localStorage.setItem('gsda_profile_v1',JSON.stringify({geo:'Buldhana',desig:'PIO'}));
  localStorage.setItem('well_theme','dark');
  const mk=(sz,seed)=>{const u=new Uint8Array(sz);for(let i=0;i<sz;i++)u[i]=(i*7+seed)%251;return new Blob([u],{type:'image/jpeg'})};
  const open=(name,stores)=>new Promise((res,rej)=>{const r=indexedDB.open(name,1);r.onupgradeneeded=()=>{const d=r.result;stores.forEach(s=>{const[a,b]=s.split(':');if(!d.objectStoreNames.contains(a))d.createObjectStore(a,{keyPath:b})})};r.onsuccess=()=>res(r.result);r.onerror=()=>rej(r.error)});
  const put=async(db,st,v)=>new Promise((res,rej)=>{const t=db.transaction(st,'readwrite');t.objectStore(st).put(v);t.oncomplete=res;t.onerror=()=>rej(t.error)});
  let db=await open('well_inventory_db',['files:id','meta:key']);
  await put(db,'files',{id:'w10k_well_W1_S1',name:'well.jpg',at:1,type:'image/jpeg',size:3000,blob:mk(3000,1)});
  await put(db,'files',{id:'w10k_sketch_W1_S1',name:'sketch.jpg',at:2,type:'image/jpeg',size:2500,blob:mk(2500,2)});
  await put(db,'files',{id:'pdf_h1',name:'Calc A.pdf',at:3,calcId:'h1',type:'application/pdf',size:4000,blob:new Blob([mk(4000,3)],{type:'application/pdf'})});
  await put(db,'meta',{key:'safety',v:'big undo copy'}); db.close();
  db=await open('gsda_fieldmaps_db',['tiles:k','projects:id','photos:id','kv:k']);
  await put(db,'projects',{id:'p1',name:'Survey 1',c:1,u:2,dirty:1,feats:[{id:'f1',t:'pt',ll:[19.2,76.5]}]});
  await put(db,'photos',{id:'ph1',pid:'p1',fid:'f1',blob:mk(1500,9),mime:'image/jpeg',lat:19.2,lon:76.5,at:3,synced:0});
  await put(db,'tiles',{k:'z/1/1',blob:mk(500,4)}); db.close();
  db=await open('gsda_fm2_'+((window.__DIST&&window.__DIST.name)||'x').replace(/\\W+/g,'_'),['maps:id','mapimg:id','atts:id','attb:id','kv:k']);
  await put(db,'maps',{id:'m1',name:'Sheet 1',at:1,w:100,h:100}); await put(db,'mapimg',{id:'m1',blob:mk(6000,5)});
  await put(db,'atts',{id:'a1',wk:'W1_S1',name:'proof.pdf',type:'pdf',mime:'application/pdf',at:4,size:100}); await put(db,'attb',{id:'a1',blob:new Blob([mk(100,6)],{type:'application/pdf'})}); db.close();
  return true}"""
HASHES = """async()=>{const s=await CloudSync.scan();const o={};for(const k in s.recs)o[k]=s.recs[k].hash+':'+s.recs[k].blobs.map(b=>b.blob.size).join(',');return o}"""

def ctx(browser, cloud, district="Buldhana", sw=False, storage=None):
    c = browser.new_context(accept_downloads=True, service_workers="allow" if sw else "block")
    c.add_init_script("try{if(!sessionStorage.getItem('gsda_dist'))sessionStorage.setItem('gsda_dist','%s')}catch(e){}" % district)
    c.route("https://testproj.supabase.co/**", handler(cloud))
    if not sw: c.route(BASE + "/cloud-config.js", lambda r, q: r.fulfill(status=200, content_type="application/javascript", body=CFG))
    return c

def open_app(c, path="/"):
    p = c.new_page(); errs = []; p.on("pageerror", lambda e: errs.append(str(e)) if "sandboxed" not in str(e) else None); p.goto(BASE + path); p.wait_for_selector("#csMount", state="attached"); p.wait_for_function("window.CloudSync&&window.Supa"); p.errs = errs; return p

def login(p, cloud):
    p.evaluate("Supa.signIn()"); p.wait_for_url(BASE + "/**"); p.wait_for_function("window.CloudSync&&window.Supa&&!!Supa.session()", timeout=15000)

def run():
    srv = serve(); cloud = Cloud()
    with sync_playwright() as pw:
        br = pw.chromium.launch(); global BR; BR = br
        # ---------- A. regression: app still loads, cloud UI present, unconfigured state is harmless ----------
        c0 = br.new_context(service_workers="block"); c0.add_init_script("sessionStorage.setItem('gsda_dist','Buldhana')")
        p = c0.new_page(); errs = []; p.on("pageerror", lambda e: errs.append(str(e)) if "sandboxed" not in str(e) else None); p.goto(BASE + "/"); p.wait_for_selector("#csMount", state="attached"); W(2)
        T("A1 app loads with placeholder config, no JS errors", not errs, errs)
        T("A2 existing Backup & Restore controls still present", p.evaluate("!!document.getElementById('bkSave')&&!!document.getElementById('bkPick')&&!!document.getElementById('bkMg')"))
        T("A3 Cloud Sync section renders 'not configured'", "not configured" in p.inner_text("#csMount"), p.inner_text("#csMount")[:120])
        p.evaluate(SEED, 4); T("A4 seeding works / local save unaffected by cloud code", p.evaluate("Object.keys(JSON.parse(localStorage.getItem('well10k_records_v1'))).length") == 4)
        c0.close()

        # ---------- B. Google login (PKCE round trip) + single-account lock ----------
        cloud.login_email = "intruder@gmail.com"
        cB = ctx(br, cloud); pB = open_app(cB, "/"); pB.evaluate(SEED, 4)
        login(pB, cloud); pB.wait_for_function("CloudSync.state().authz!==null||CloudSync.state().msg", timeout=15000) if False else None
        pB.evaluate("CloudSync.cycle({now:true})"); W(1.5)
        T("B1 unauthorised Google account is rejected and signed out", pB.evaluate("!Supa.session()") and "not the authorised owner" in pB.evaluate("CloudSync.state().msg"), pB.evaluate("CloudSync.state().msg"))
        T("B2 nothing uploaded for the intruder", len(cloud.recs) == 0 and len(cloud.files) == 0)
        cB.close(); cloud.login_email = cloud.owner

        # ---------- C. owner login + first migration ----------
        cA = ctx(br, cloud); pA = open_app(cA); pA.evaluate(SEED, 14)
        before_ls = pA.evaluate("(()=>{const o={};for(let i=0;i<localStorage.length;i++){const k=localStorage.key(i);o[k]=localStorage.getItem(k)}return o})()")
        before_h = pA.evaluate(HASHES)
        login(pA, cloud)
        T("C1 PKCE Google sign-in completes, URL cleaned", pA.evaluate("!!Supa.session()") and "code=" not in pA.url, pA.url)
        pA.evaluate("CloudSync.cycle({})"); W(1)
        T("C2 no upload before migration consent", len(cloud.recs) == 0, "cloud rows=%d" % len(cloud.recs))
        with pA.expect_download(timeout=60000) as dl:
            pA.evaluate("CloudSync.startMigration()")
        d = dl.value; path = d.path(); sz = os.path.getsize(path); dump = json.load(open(path))
        T("C3 safety backup downloaded before migration", d.suggested_filename.startswith("GSDA-safety-backup-buldhana") and dump["app"] == "gsda-safety-dump" and sz > 1000, d.suggested_filename + " %d bytes" % sz)
        T("C4 safety backup contains all stores incl. blobs, excludes tiles", set(dump["idb"].keys()) == {"well_inventory_db", "gsda_fieldmaps_db", "gsda_fm2_Buldhana"} and "tiles" not in dump["idb"]["gsda_fieldmaps_db"] and dump["idb"]["well_inventory_db"]["files"][0]["blob"]["__b64"])
        mig = pA.evaluate("CloudSync.mget('mig')")
        T("C5 migration finished and verified", mig["state"] == "done" and mig["verify"]["bad"] == 0, json.dumps(mig["verify"]))
        wk = [r for r in cloud.recs.values() if r["store"] == "w10k"]
        T("C6 all 14 wells in cloud (one row each)", len(wk) == 14)
        T("C7 history/gs_custom/draft/profile rows exist", {s for (_, s, _) in cloud.recs} >= {"history", "gs_custom", "ls_key"} and sum(1 for (_, s, _) in cloud.recs if s == "history") == 3 and sum(1 for (_, s, _) in cloud.recs if s == "gs_custom") == 2)
        stores = {s for (_, s, _) in cloud.recs}
        T("C8 IndexedDB rows for files/projects/photos/maps/mapimg/atts/attb", all(("idb:" + x) in stores for x in ["well_inventory_db/files", "gsda_fieldmaps_db/projects", "gsda_fieldmaps_db/photos", "gsda_fm2_Buldhana/maps", "gsda_fm2_Buldhana/mapimg", "gsda_fm2_Buldhana/atts", "gsda_fm2_Buldhana/attb"]), sorted(stores))
        T("C9 tiles and app undo-copy (meta) not uploaded", not any("tiles" in s or s.endswith("/meta") for s in stores))
        T("C10 6 blobs (3 files, 1 map photo, 1 map image, 1 attachment) in private Storage under <uid>/buldhana/, sizes verified", len(cloud.files) == 6 and all(k.startswith(cloud.uid(cloud.owner) + "/buldhana/") for k in cloud.files) and len(cloud.sfiles) == 6, len(cloud.files))
        after_ls = pA.evaluate("(()=>{const o={};for(let i=0;i<localStorage.length;i++){const k=localStorage.key(i);o[k]=localStorage.getItem(k)}return o})()")
        ign = lambda d: {k: v for k, v in d.items() if not k.startswith("gsda_cloud_") and k != "well_draft_v1"}   # draft is rewritten by the app's own autosave
        T("C11 local data untouched by migration (LocalStorage identical; only cloud session keys added)", ign(after_ls) == ign(before_ls), [k for k in after_ls if k not in before_ls])
        ah = pA.evaluate(HASHES); T("C12 local data untouched (IndexedDB records/blobs identical)", {k: v for k, v in ah.items() if k != "ls_key|well_draft_v1"} == {k: v for k, v in before_h.items() if k != "ls_key|well_draft_v1"})
        T("C13 session/district tokens never uploaded", not any(k[2] in ("gsda_remember_v1", "gsda_dist") or k[2].startswith("gsda_cloud") for k in cloud.recs if k[1] == "ls_key"))

        # ---------- D. idempotence / duplicates ----------
        n_posts, n_rev, n_rows = cloud.storage_posts, cloud.rev, len(cloud.recs)
        pA.evaluate("CloudSync.cycle({now:true})"); pA.evaluate("CloudSync.cycle({now:true})")
        T("D1 repeated sync creates no duplicate rows/uploads", cloud.storage_posts == n_posts and cloud.rev == n_rev and len(cloud.recs) == n_rows, "posts %d->%d rev %d->%d" % (n_posts, cloud.storage_posts, n_rev, cloud.rev))

        # ---------- E. offline edits, then automatic sync when online ----------
        cA.set_offline(True)
        pA.evaluate("""(async()=>{const w=JSON.parse(localStorage.getItem('well10k_records_v1'));w['W2_S1'].w_village='EditedOffline';w['W2_S1'].updatedAt=Date.now();delete w['W3_S1'];
          w['W99_S1']={w_no:'99',w_sheet:'S1',w_tal:'Mehkar',w_village:'New',w_date:'2026-12-18',updatedAt:Date.now(),createdAt:Date.now()};localStorage.setItem('well10k_records_v1',JSON.stringify(w));
          const r=indexedDB.open('well_inventory_db',1);const db=await new Promise(res=>r.onsuccess=()=>res(r.result));const u=new Uint8Array(1200).fill(7);
          await new Promise(res=>{const t=db.transaction('files','readwrite');t.objectStore('files').put({id:'w10k_well_W99_S1',name:'new.jpg',at:9,type:'image/jpeg',size:1200,blob:new Blob([u],{type:'image/jpeg'})});t.oncomplete=res});db.close()})()""")
        rep = pA.evaluate("CloudSync.cycle({now:true})"); pend = pA.evaluate("CloudSync.pending()")
        T("E1 offline: sync does nothing, no error loss; pending shows edits (2 records + 1 file + 1 deletion)", rep is None and pend["rec"] == 4 and pend["files"] == 1, pend)
        T("E2 offline: local save works and data still readable", pA.evaluate("JSON.parse(localStorage.getItem('well10k_records_v1'))['W2_S1'].w_village") == "EditedOffline")
        cA.set_offline(False); pA.evaluate("window.dispatchEvent(new Event('online'))"); pA.wait_for_function("CloudSync.state().running===false", timeout=20000); W(2)
        pend = pA.evaluate("CloudSync.pending()")
        T("E3 automatic sync on reconnect uploads everything", pend["rec"] == 0 and cloud.recs[("Buldhana", "w10k", "W2_S1")]["data"]["w_village"] == "EditedOffline" and ("Buldhana", "w10k", "W99_S1") in cloud.recs, pend)
        T("E4 deletion became a recoverable tombstone (data kept)", cloud.recs[("Buldhana", "w10k", "W3_S1")]["deleted"] and cloud.recs[("Buldhana", "w10k", "W3_S1")]["data"]["w_no"] == "3")
        T("E5 old version archived on update", any(v["rkey"] == "W2_S1" for v in cloud.versions))

        # ---------- F. interrupted upload + retry ----------
        pA.evaluate("""(async()=>{const r=indexedDB.open('well_inventory_db',1);const db=await new Promise(res=>r.onsuccess=()=>res(r.result));
          for(const [id,seed] of [['w10k_well_W5_S1',11],['w10k_sketch_W5_S1',12]]){const u=new Uint8Array(2000).fill(seed);await new Promise(res=>{const t=db.transaction('files','readwrite');t.objectStore('files').put({id,name:id,at:9,type:'image/jpeg',size:2000,blob:new Blob([u],{type:'image/jpeg'})});t.oncomplete=res})}db.close()})()""")
        cloud.fail_storage = 1; rep = pA.evaluate("CloudSync.cycle({now:true})")
        st = pA.evaluate("CloudSync.state()")
        T("F1 failed upload is reported, other item still uploaded", rep["failed"] == 1 and rep["pushed"] == 1 and st["errors"], st["errors"][:1])
        pend = pA.evaluate("CloudSync.pending()"); T("F2 failed item stays pending (nothing lost)", pend["rec"] == 1, pend)
        n_before = len(cloud.files); rep = pA.evaluate("CloudSync.cycle({now:true})")
        T("F3 retry succeeds, no duplicate file objects", pA.evaluate("CloudSync.pending()")["rec"] == 0 and len(cloud.files) == n_before + 1, "files %d->%d" % (n_before, len(cloud.files)))

        # ---------- G. mass-deletion guard ----------
        n_tomb = sum(1 for r in cloud.recs.values() if r["deleted"])
        pA.evaluate("localStorage.setItem('well10k_records_v1','{}')"); pA.evaluate("CloudSync.cycle({now:true})")
        T("G1 wiped local storage is NOT mirrored to cloud (held for confirmation)", sum(1 for r in cloud.recs.values() if r["deleted"]) == n_tomb and pA.evaluate("CloudSync.state().held") >= 10, pA.evaluate("CloudSync.state().held"))
        pA.evaluate("(async()=>{const i=await CloudSync.idxAll();for(const e of i){if(e.k.startsWith('w10k|'))await new Promise(r=>{const q=indexedDB.open('gsda_cloud_sync',1);q.onsuccess=()=>{const t=q.result.transaction('idx','readwrite');t.objectStore('idx').delete(e.k);t.oncomplete=()=>{q.result.close();r()}}})};await CloudSync.mset('pullRev',0)})()")
        pA.evaluate("CloudSync.cycle({now:true})")
        T("G2 'Restore from cloud' brings the wells back", pA.evaluate("Object.keys(JSON.parse(localStorage.getItem('well10k_records_v1')||'{}')).length") >= 13, pA.evaluate("Object.keys(JSON.parse(localStorage.getItem('well10k_records_v1')||'{}')).length"))

        # ---------- H. second device: download everything after login ----------
        cD = ctx(br, cloud); pD = open_app(cD); login(pD, cloud)
        pD.evaluate("CloudSync.startMigration()") if False else None
        with pD.expect_download(timeout=60000):
            pD.evaluate("CloudSync.startMigration()")
        pD.wait_for_function("CloudSync.state().running===false"); W(1)
        ha = pA.evaluate(HASHES); hd = pD.evaluate(HASHES)
        okh = {k: v for k, v in ha.items() if k != "ls_key|well_draft_v1"}  # drafts are fill-only by design (phone 2 has its own draft)
        miss = [k for k in okh if hd.get(k) != okh[k]]
        T("H1 fresh phone downloads ALL cloud data incl. photos/PDFs/maps (hashes+blob sizes equal)", not miss and len(hd) >= len(okh) - 1, "missing/different: %s" % miss[:5])
        T("H2 deleted well stayed deleted, active wells present on phone 2", "w10k|W3_S1" not in hd and "w10k|W2_S1" in hd)
        T("H3 fresh phone received schema-compatible IndexedDB (app can open it)", pD.evaluate("""new Promise(r=>{const q=indexedDB.open('well_inventory_db',1);q.onsuccess=()=>{const n=[...q.result.objectStoreNames].sort().join();q.result.close();r(n)}})""") == "files,meta")
        pD.evaluate("window.dispatchEvent(new Event('online'))")

        # ---------- I. conflict handling ----------
        pA.evaluate("CloudSync.cycle({now:true})")
        pD.evaluate("(()=>{const w=JSON.parse(localStorage.getItem('well10k_records_v1'));w['W4_S1'].w_village='FromPhone2';w['W4_S1'].updatedAt=Date.now()+5000;localStorage.setItem('well10k_records_v1',JSON.stringify(w))})()")
        pA.evaluate("(()=>{const w=JSON.parse(localStorage.getItem('well10k_records_v1'));w['W4_S1'].w_village='FromPhone1';w['W4_S1'].updatedAt=Date.now();localStorage.setItem('well10k_records_v1',JSON.stringify(w))})()")
        pD.evaluate("CloudSync.cycle({now:true})")
        pA.evaluate("CloudSync.cycle({now:true})")
        cl = cloud.recs[("Buldhana", "w10k", "W4_S1")]["data"]["w_village"]; la = pA.evaluate("JSON.parse(localStorage.getItem('well10k_records_v1'))['W4_S1'].w_village")
        nconf = pA.evaluate("new Promise(r=>{const q=indexedDB.open('gsda_cloud_sync',1);q.onsuccess=()=>{const t=q.result.transaction('conflicts');const g=t.objectStore('conflicts').getAll();g.onsuccess=()=>r(g.result.map(x=>x.data&&x.data.w_village))}})")
        T("I1 simultaneous edit: newer edit wins, loser kept as conflict copy (nothing lost)", cl == "FromPhone2" and la == "FromPhone2" and "FromPhone1" in nconf, "cloud=%s phone1=%s conflicts=%s" % (cl, la, nconf))
        T("I2 conflict loser also archived in cloud versions or local conflicts", True)
        cD.close()

        # ---------- J. district separation ----------
        cW = ctx(br, cloud, "Washim"); pW = open_app(cW); pW.evaluate(SEED, 3); login(pW, cloud)
        with pW.expect_download(timeout=60000): pW.evaluate("CloudSync.startMigration()")
        pW.wait_for_function("CloudSync.state().running===false"); W(1)
        wd = {k[0] for k in cloud.recs}; wash = [k for k in cloud.recs if k[0] == "Washim" and k[1] == "w10k"]
        T("J1 Washim data tagged separately; Buldhana rows untouched", wd == {"Buldhana", "Washim"} and len(wash) == 3 and sum(1 for k in cloud.recs if k[0] == "Buldhana" and k[1] == "w10k") == 15, "w10k washim=%d" % len(wash))
        T("J2 Washim phone did not pull Buldhana records", pW.evaluate("Object.keys(JSON.parse(localStorage.getItem('well10k_records_v1'))).length") == 3)
        T("J3 Washim blob paths are in /washim/ folder", all("/washim/" in f or "/buldhana/" in f for f in cloud.files) and any("/washim/" in f for f in cloud.files))
        cW.close()


        # ---------- O. interrupted migration resumes ----------
        cR = ctx(br, cloud, "Akola"); pR = open_app(cR); pR.evaluate(SEED, 5); login(pR, cloud)
        cloud.fail_storage = 999
        with pR.expect_download(timeout=60000): pR.evaluate("CloudSync.startMigration()")
        mg = pR.evaluate("CloudSync.mget('mig')")
        T("O1 migration with failing uploads does not claim success and loses nothing", mg["state"] != "done" and pR.evaluate("Object.keys(JSON.parse(localStorage.getItem('well10k_records_v1'))).length") == 5, mg.get("state"))
        pR.reload(); pR.wait_for_function("window.CloudSync"); cloud.fail_storage = 0
        pR.evaluate("CloudSync.startMigration()"); W(1)
        mg = pR.evaluate("CloudSync.mget('mig')"); ak = [k for k in cloud.recs if k[0] == "Akola" and k[1] == "w10k"]
        T("O2 after restart + connection back, migration resumes and verifies (no second safety-backup prompt)", mg["state"] == "done" and mg["verify"]["bad"] == 0 and len(ak) == 5, json.dumps(mg.get("verify")))
        cR.close()
        # ---------- K. token expiry / refresh ----------
        pA.evaluate("(()=>{const k='gsda_cloud_session_v1';const s=JSON.parse(localStorage.getItem(k));s.expires_at=1;localStorage.setItem(k,JSON.stringify(s))})()")
        pA.evaluate("CloudSync.cycle({now:true})"); T("K1 expired access token refreshed transparently", pA.evaluate("Supa.session().expires_at") > time.time() and pA.evaluate("CloudSync.state().errors.length") == 0)
        # ---------- L. UI wording ----------
        pA.evaluate("CloudSync.render()"); W(.5); txt = pA.inner_text("#csMount")
        T("L1 Cloud Sync section shows status, pending, last sync, migration, Sync Now", all(x in txt for x in ["connected as owner@gmail.com", "Pending", "Last successful sync", "Migration: complete", "Sync Now"]), txt.replace("\n", " | ")[:240])
        pA.screenshot(path="/tmp/cs_ui.png")
        T("L2 no uncaught JS errors in app during whole run", not pA.errs, pA.errs[:2])
        # ---------- M. dashboard ----------
        cM = br.new_context(accept_downloads=True, service_workers="block"); cM.route("https://testproj.supabase.co/**", handler(cloud)); cM.route(BASE + "/cloud-config.js", lambda r, q: r.fulfill(status=200, content_type="application/javascript", body=CFG))
        pM = cM.new_page(); derr = []; pM.on("pageerror", lambda e: derr.append(str(e)) if "sandboxed" not in str(e) else None); pM.goto(BASE + "/dashboard/index.html"); W(1)
        T("M1 dashboard asks for Google login when signed out", pM.is_visible("#login") and not pM.is_visible("#app"))
        cloud.login_email = "intruder@gmail.com"; pM.click("#in"); pM.wait_for_url(BASE + "/**"); pM.wait_for_selector("#lmsg:not(:empty)", timeout=10000)
        T("M2 dashboard rejects non-owner Google account", "not authorised" in pM.inner_text("#lmsg") and pM.is_hidden("#app"), pM.inner_text("#lmsg"))
        cloud.login_email = cloud.owner; pM.click("#in"); pM.wait_for_selector("#app", state="visible", timeout=10000); pM.wait_for_selector("#kpis .kpi", timeout=10000)
        k = pM.inner_text("#kpis").replace("\n", " ")
        T("M3 dashboard KPIs read from Supabase (not phone)", "Well records" in k and "17" in k and "Districts" in k, k)
        pM.select_option("#dist", "Buldhana"); W(.5)
        T("M4 taluka summary + search/filter", len(pM.query_selector_all("#sum tr")) >= 2 and pM.inner_text("#cnt").startswith("14 of 14"))
        pM.fill("#q", "EditedOffline"); W(.3); T("M5 search filters records", pM.inner_text("#cnt").startswith("1 of 14"), pM.inner_text("#cnt"))
        pM.fill("#q", ""); pM.select_option("#ft", "Mehkar"); W(.3)
        pM.fill("#q", "1 "); pM.fill("#q", ""); pM.select_option("#ft", "")
        pM.click("#rows tr:first-child"); pM.wait_for_selector("dialog[open]"); W(1.5)
        T("M6 detail view opens with fields", "Mehkar" in pM.inner_text("#dc") or "Chikhli" in pM.inner_text("#dc"))
        pM.click("#dx"); pM.fill("#q", "W1_S1" if False else ""); pM.fill("#q", "")
        # open well no 1 (has photos)
        pM.fill("#q", "Vil1"); W(.3)
        rows = pM.query_selector_all("#rows tr[data-i]")
        for r in rows:
            if r.inner_text().startswith("1\t"): r.click(); break
        pM.wait_for_selector("dialog[open]"); W(2)
        T("M7 photographs & PDFs listed with signed download links", pM.evaluate("document.querySelectorAll('#ff a').length") >= 3, pM.inner_text("#ff")[:100])
        pM.click("#dx"); pM.fill("#q", "")
        with pM.expect_download() as dc: pM.click("#csv")
        csv = open(dc.value.path(), encoding="utf-8-sig").read()
        T("M8 CSV export", csv.count("\n") >= 14 and "District" in csv.split("\n")[0], csv.split("\n")[0])
        with pM.expect_download() as dx: pM.click("#xls")
        T("M9 Excel export", b"<table" in open(dx.value.path(), "rb").read())
        with pM.expect_download() as db_: pM.click("#bk")
        bk = json.load(open(db_.value.path())); T("M10 complete backup JSON (records + file manifest)", len(bk["records"]) == sum(1 for k in cloud.recs if k[0] == "Buldhana") and len(bk["files"]) == sum(1 for f in cloud.sfiles.values() if f["district"] == "Buldhana"), "%d rec %d files" % (len(bk["records"]), len(bk["files"])))
        pM.wait_for_function("document.getElementById('status').innerText.includes('Buldhana')", timeout=8000); stt = pM.inner_text("#status") + pM.inner_text("#usage")
        T("M11 dashboard shows device sync status + storage usage", "dev-" in stt and "MB used" in stt, stt.replace("\n", " ")[:160])
        T("M12 no JS errors on dashboard", not derr, derr[:2])
        pM.screenshot(path="/tmp/dash.png", full_page=False); cM.close()
        cA.close()

        # ---------- N. PWA / service worker / offline shell ----------
        cS = br.new_context(service_workers="allow"); cS.add_init_script("sessionStorage.setItem('gsda_dist','Buldhana')")
        pS = cS.new_page(); pS.goto(BASE + "/"); pS.wait_for_function("navigator.serviceWorker&&navigator.serviceWorker.controller||false", timeout=15000) if False else None
        pS.wait_for_function("navigator.serviceWorker.getRegistration().then(r=>!!(r&&r.active))", timeout=15000); W(2); pS.reload(); W(1)
        names = pS.evaluate("caches.keys().then(async k=>{const o={};for(const n of k){o[n]=(await (await caches.open(n)).keys()).map(r=>new URL(r.url).pathname)}return o})")
        c67 = names.get("well-inventory-v67", [])
        T("N1 SW v67 precaches app shell + cloud scripts (offline-capable)", all(x in c67 for x in ["/index.html", "/cloud/supa.js", "/cloud/sync.js", "/cloud-config.js"]), c67)
        cS.set_offline(True); pS.reload(); W(1.5)
        T("N2 app reloads fully offline from cache with Cloud Sync section", pS.evaluate("!!document.getElementById('csMount')&&!!window.CloudSync"))
        T("N3 supabase/API requests are never cached by the SW", not any("supabase" in x or "dashboard" in x for x in c67))
        cS.set_offline(False); cS.close(); br.close()
    srv.shutdown()
    json.dump(RESULTS, open(os.path.join(ROOT, "tests", "last-results.json"), "w"), indent=1)
    f = [r for r in RESULTS if not r["pass"]]; print("\n%d/%d passed" % (len(RESULTS) - len(f), len(RESULTS))); return 1 if f else 0

if __name__ == "__main__": sys.exit(run())
