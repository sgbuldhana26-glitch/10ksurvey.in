#!/usr/bin/env python3
"""Merge the LGD "Village To Gram Panchayat Mapping" Excel into index.html (all five district logins).
Usage:  python tools/import_gp_master.py grampanchayt_info.xlsx [--dry-run] [--report report.xlsx]   (run from the app folder)
Safe to re-run with any newer file of the same layout: rows are matched on census code first, then on village name
inside the same taluka, so nothing is duplicated.  Existing watershed / category / spelling / Buldhana data are never overwritten:
the Excel only FILLS census code and Gram Panchayat, and ADDS villages that are missing.  Needs: pip install openpyxl
Columns used (found by heading): District Name, Subdistrict Name, Village Name, Village Census 2011 Code, Local Body Name (grampanchayat)."""
import sys, re, json, collections, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import openpyxl
from _gp_matcher import TAL_ALIAS, tkey, nv, phon, match_taluka
DIST = {"akola": "Akola", "amravati": "Amravati", "washim": "Washim", "yavatmal": "Yavatmal", "buldhana": "Buldhana", "buldana": "Buldhana"}
def read_excel(path):
    out = []
    for ws in openpyxl.load_workbook(path, read_only=True, data_only=True).worksheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        for i, r in enumerate(rows[:30]):
            h = [re.sub(r"\s+", " ", str(x or "").lower()).strip() for x in r]
            find = lambda f: next((c for c, x in enumerate(h) if x and f(x)), None)
            cd = find(lambda x: "district name" in x and "sub" not in x); ct = find(lambda x: "subdistrict name" in x or x in ("taluka", "taluka name"))
            cv = find(lambda x: x in ("village name", "village")); cc = find(lambda x: "village census" in x or x in ("census code", "census"))
            cg = find(lambda x: "grampanchayat" in x or "gram panchayat" in x or x.startswith("local body name"))
            if cd is not None and ct is not None and cv is not None:
                for x in rows[i + 1:]:
                    g = lambda c: re.sub(r"\.0+$", "", str(x[c]).strip()) if c is not None and c < len(x) and x[c] is not None else ""
                    d = DIST.get(re.sub(r"[^a-z]", "", g(cd).lower()))
                    if d and g(ct) and g(cv):
                        cen = g(cc); cen = "" if not re.fullmatch(r"\d+", cen) or int(cen) == 0 else str(int(cen))
                        out.append(dict(d=d, t=g(ct), v=g(cv), c=cen, gp=g(cg)))
                break
    if not out: sys.exit("No district / subdistrict / village columns found.")
    return out
def collapse(rows):  # one record per village; a village served by several GPs gets "GP1 / GP2"
    m = collections.OrderedDict()
    for r in rows:
        k = (r["d"], r["t"], r["c"] or "N:" + nv(r["v"]))
        o = m.setdefault(k, dict(d=r["d"], t=r["t"], v=r["v"], c=r["c"], gps=[]))
        if r["gp"] and r["gp"] not in o["gps"]: o["gps"].append(r["gp"])
    for o in m.values(): o["gp"] = " / ".join(sorted(o["gps"], key=str.lower))
    return list(m.values())
def js_const(html, name):
    m = re.search(r"const " + name + r'=JSON\.parse\(("(?:[^"\\]|\\.)*")\)', html)
    return m, json.loads(json.loads(m.group(1)))
def js_literal(obj): return json.dumps(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), ensure_ascii=False)
def main(xlsx, dry, report):
    V = collapse(read_excel(xlsx)); html = open("index.html", encoding="utf-8").read()
    mm = re.search(r"/\*BAKED\*/(\{.*?\})/\*END\*/", html, re.S); BK = json.loads(mm.group(1))
    rep = collections.defaultdict(list); summ = []
    for d in ["Akola", "Amravati", "Washim", "Yavatmal"]:
        ex = [v for v in V if v["d"] == d]; rows = [list(r) for r in BK.get(d, [])]
        ex_t = collections.defaultdict(list); bk_t = collections.defaultdict(list)
        for i, o in enumerate(ex): o["idx"] = i; ex_t[o["t"]].append(dict(name=o["v"], census=o["c"], idx=i))
        for i, r in enumerate(rows): bk_t[TAL_ALIAS.get(tkey(r[0]), r[0])].append(dict(name=r[1], census=str(r[2]).strip(), idx=i))
        canon = {TAL_ALIAS.get(tkey(r[0]), r[0]): r[0] for r in rows}   # keep the app's own taluka spelling
        st = collections.Counter(); newrows = []
        for t in sorted(set(ex_t) | set(bk_t)):
            pairs, amb, ub, ue = match_taluka(bk_t[t], ex_t[t])
            for bi, ei, tier in pairs:
                r, o = rows[bi], ex[ei]; st["matched"] += 1
                if not str(r[2]).strip() and o["c"]: r[2] = o["c"]; st["census filled"] += 1
                elif o["c"] and str(r[2]).strip() != o["c"]: rep["Conflicts"].append([d, t, r[1], "census", r[2], o["c"]])
                if not str(r[4]).strip() and o["gp"]: r[4] = o["gp"]; st["GP filled"] += 1
                elif o["gp"] and nv(r[4]) != nv(o["gp"]): rep["Conflicts"].append([d, t, r[1], "gram panchayat", r[4], o["gp"]])
                if not tier.startswith(("census", "exact")): rep["Check (non-exact match)"].append([d, t, r[1], ex[ei]["v"], tier, o["c"]])
            for ei in ue:
                o = ex[ei]; newrows.append([canon.get(o["t"], o["t"]), o["v"], o["c"], "", o["gp"], ""]); st["villages added"] += 1
                rep["Added (not in app list)"].append([d, o["t"], o["v"], o["c"], o["gp"], "name also ambiguous" if any(True for b in amb) and False else ""])
            for bi in ub:
                r = rows[bi]; st["app-only (kept)"] += 1
                rep["App-only (kept, no census/GP)"].append([d, t, r[1], r[2], "ambiguous name" if bi in amb else "not in Excel"])
        BK[d] = rows + newrows; summ.append([d, len(rows), len(ex), len(newrows)] + [st[k] for k in ("census filled", "GP filled", "app-only (kept)")])
    # ---- Buldhana: built-in data stays authoritative; only gaps are filled ----
    mc, CZ = js_const(html, "CZ"); mg, GPD = js_const(html, "GPD"); M = GPD["M"]
    bcen = {}; bname = collections.defaultdict(dict)
    for t, l in CZ.items():
        for v in l: bcen[str(v[1])] = t; bname[t][nv(v[0])] = v; bname[t][phon(v[0])] = v
    bst = collections.Counter(); A = set(GPD["A"])
    for o in [v for v in V if v["d"] == "Buldhana"]:
        t = o["t"]; row = bname[t].get(nv(o["v"])) or bname[t].get(phon(o["v"])) if t in CZ else None
        c = o["c"] if o["c"] in bcen else (str(row[1]) if row and str(row[1]) in bcen else "")
        if not c and o["c"] and t in CZ and not row:
            CZ[t].append([o["v"], int(o["c"]), "", "", 0, 0]); CZ[t].sort(key=lambda x: x[0]); c = o["c"]; bst["villages added"] += 1
            rep["Added (not in app list)"].append(["Buldhana", t, o["v"], o["c"], o["gp"], ""]); bname[t][nv(o["v"])] = CZ[t][0]
        if not c: rep["App-only (kept, no census/GP)"].append(["Buldhana", t, o["v"], o["c"], "Excel row has no census code and no name match"]) if not o["c"] else None; continue
        if not o["gp"]: continue
        if c not in M: M[c] = o["gp"]; bst["GP filled"] += 1; (A.add(int(c)) if len(o["gps"]) > 1 else None)
        elif nv(M[c]) not in {nv(g) for g in o["gps"]} and nv(M[c]) != nv(o["gp"]): rep["Conflicts"].append(["Buldhana", t, o["v"], "gram panchayat", M[c], o["gp"]])
    GPD["A"] = sorted(A)
    summ.append(["Buldhana", sum(len(l) for l in CZ.values()) - bst["villages added"], len([v for v in V if v["d"] == "Buldhana"]), bst["villages added"], 0, bst["GP filled"], 0])
    print("%-10s %8s %8s %6s %7s %5s %9s" % ("District", "in app", "in Excel", "added", "census", "GP", "app-only")); [print("%-10s %8d %8d %6d %7d %5d %9d" % tuple(s)) for s in summ]
    print({k: len(v) for k, v in rep.items()})
    if report:
        wb = openpyxl.Workbook(); w0 = wb.active; w0.title = "Summary"
        w0.append(["District", "Villages in app (before)", "Villages in Excel", "Added", "Census filled", "GP filled", "App-only kept"]); [w0.append(s) for s in summ]
        hd = {"Conflicts": ["District", "Taluka", "Village", "Field", "App value (kept)", "Excel value"], "Check (non-exact match)": ["District", "Taluka", "App village", "Excel village", "Match type", "Census"],
              "Added (not in app list)": ["District", "Taluka", "Village", "Census", "Gram Panchayat", "Note"], "App-only (kept, no census/GP)": ["District", "Taluka", "Village", "Census", "Reason"]}
        for k, h in hd.items(): w = wb.create_sheet(k.replace("/","-")[:31]); w.append(h); [w.append(r) for r in rep[k]]
        wb.save(report); print("report ->", report)
    if dry: return print("dry run: index.html not changed")
    html = html[:mm.start(1)] + json.dumps(BK, ensure_ascii=False, separators=(",", ":")) + html[mm.end(1):]
    mc, _ = js_const(html, "CZ"); html = html[:mc.start(1)] + js_literal(CZ) + html[mc.end(1):]
    mg, _ = js_const(html, "GPD"); html = html[:mg.start(1)] + js_literal(GPD) + html[mg.end(1):]
    open("index.html", "w", encoding="utf-8").write(html); print("index.html updated")
if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    if not a: sys.exit(__doc__)
    rp = sys.argv[sys.argv.index("--report") + 1] if "--report" in sys.argv else None
    if rp and rp in a: a.remove(rp)
    main(a[0], "--dry-run" in sys.argv, rp)
