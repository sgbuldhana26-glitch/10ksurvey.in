#!/usr/bin/env python3
"""Bake the Census-2011 village amenities Excel (Village Directory, Amravati region) into index.html so the
Village Details "Census 2011 details" panel works in every district login.
Usage:  python tools/import_census_data.py villgae__cences_data_amt_region.xlsx [--dry-run]   (run from the app folder)
Rows are keyed by Village Code (= census code used in Village Details); re-running with a newer file replaces that district's
census data.  Buldhana's existing data is never changed (only villages it does not have yet are added).  Needs: pip install pandas openpyxl"""
import sys, re, json, math
import pandas as pd
DIST = {"akola": "Akola", "amravati": "Amravati", "washim": "Washim", "yavatmal": "Yavatmal", "buldana": "Buldhana", "buldhana": "Buldhana"}
HQ = {"Akola": "Akola", "Amravati": "Amravati", "Washim": "Washim", "Yavatmal": "Yavatmal", "Buldhana": "Buldana"}
def num(x):
    try:
        if x is None or (isinstance(x, float) and math.isnan(x)): return None
        v = float(x); return int(v) if v == int(v) else round(v, 2)
    except Exception: return None
def n0(x):
    v = num(x); return 0 if v is None else v
def tname(x):
    s = re.sub(r"\s+", " ", str(x or "")).strip()
    return "" if s.lower() in ("", "nan", "none", "n.a.", "0") else s
def tkey(s): return re.sub(r"[^a-z]+", "", s.lower())
def main(path, dry):
    df = pd.read_excel(path, header=0); cols = [re.sub(r"\s+", " ", str(c)).strip().lower() for c in df.columns]
    def ix(sub, exact=False):
        for i, c in enumerate(cols):
            if (c == sub.lower()) if exact else c.startswith(sub.lower()): return i
        sys.exit("Column not found: " + sub)
    I = dict(area=ix("total geographical"), hh=ix("total households"), pop=ix("total population of village"), m=ix("total male pop"), f=ix("total female pop"),
             sc=ix("total scheduled castes population"), st=ix("total scheduled tribes population"), tap=ix("tap water-treated (status"), land=ix("forest area"),
             pdom=ix("power supply for domestic"), pag=ix("power supply for agriculture"), sub=ix("sub district head quarter (distance"),
             dhq=ix("district head quarter (distance"),
             stn=ix("nearest statutory town (name)"),
             nt=ix("nearest town name"), code=ix("village code", True), dist=ix("district name", True))
    def water(r):
        s = ""
        for k in range(10):
            st, ay, sm = num(r[I["tap"] + 3 * k]), num(r[I["tap"] + 3 * k + 1]), num(r[I["tap"] + 3 * k + 2])
            s += "0" if st == 2 else (("1" if ay == 1 else ("2" if sm == 1 else "3")) if st == 1 else "x")
        return "" if set(s) == {"x"} else s
    def power(r, i):
        st, s, w = num(r[i]), num(r[i + 1]), num(r[i + 2])
        return [n0(s), n0(w)] if st == 1 else (-1 if st == 2 else None)
    html = open("index.html", encoding="utf-8").read()
    mb = re.search(r"var CENB=/\*CENB\*/(\{.*?\})/\*END2\*/", html, re.S); CENB = json.loads(mb.group(1)) if mb else {}
    mc = re.search(r'const CEN=JSON\.parse\(("(?:[^"\\]|\\.)*")\)', html); BCEN = json.loads(json.loads(mc.group(1)))
    new = {}
    for d in set(DIST.values()):
        new[d] = {"T": [] if d != "Buldhana" else list(BCEN["T"]), "V": {}, "H": HQ[d]}
    for r in df.itertuples(index=False):
        r = list(r); d = DIST.get(re.sub(r"[^a-z]", "", str(r[I["dist"]]).lower()))
        code = num(r[I["code"]])
        if not d or not code: continue
        T = new[d]["T"]
        def ti(name):
            n = tname(name)
            if not n: return -1
            for i, t in enumerate(T):
                if tkey(t) == tkey(n): return i
            T.append(n.title()); return len(T) - 1
        a, b = ti(r[I["stn"]]), ti(r[I["nt"]])
        rec = [n0(r[I["hh"]]), n0(r[I["pop"]]), n0(r[I["m"]]), n0(r[I["f"]]), n0(r[I["sc"]]), n0(r[I["st"]]), n0(r[I["area"]]), water(r),
               [n0(r[I["land"] + k]) for k in range(9)], n0(r[I["land"] + 9]), n0(r[I["land"] + 10]), [n0(r[I["land"] + 11 + k]) for k in range(5)],
               power(r, I["pdom"]), power(r, I["pag"]), a, n0(r[I["stn"] + 1]) if a >= 0 else None, b, n0(r[I["nt"] + 1]) if b >= 0 else None, n0(r[I["sub"]]), n0(r[I["dhq"]])]
        new[d]["V"][str(code)] = rec
    out = {}
    for d, v in new.items():
        if d == "Buldhana":   # keep every existing Buldhana record; add only villages it lacks
            add = {k: x for k, x in v["V"].items() if k not in BCEN["V"]}
            print("Buldhana: existing", len(BCEN["V"]), "added", len(add))
            same = sum(1 for k, o in BCEN["V"].items() if k in v["V"] and [x for i, x in enumerate(v["V"][k]) if i not in (14, 15, 16, 17)] == [x for i, x in enumerate(o) if i not in (14, 15, 16, 17)])
            print("Buldhana check: %d of %d existing records reproduced exactly from this Excel (self-test of the column mapping)" % (same, len(BCEN["V"])))
            if add and not dry:
                T0 = BCEN["T"]
                for k, x in add.items():
                    for j in (14, 16):
                        if x[j] >= 0:
                            nm = v["T"][x[j]]; f = next((i for i, t in enumerate(T0) if tkey(t) == tkey(nm)), None)
                            if f is None: T0.append(nm); f = len(T0) - 1
                            x[j] = f
                    BCEN["V"][k] = x
        else:
            out[d] = v; print(d, "census records:", len(v["V"]), "towns:", len(v["T"]))
    if dry: return print("dry run: index.html not changed")
    CENB.update(out); lit = "var CENB=/*CENB*/" + json.dumps(CENB, ensure_ascii=False, separators=(",", ":")) + "/*END2*/;"
    html = re.sub(r"var CENB=/\*CENB\*/\{.*?\}/\*END2\*/;", lambda m: lit, html, flags=re.S) if mb else html.replace("\nvar LOGO=", "\n" + lit + "\nvar LOGO=", 1)
    mc = re.search(r'const CEN=JSON\.parse\(("(?:[^"\\]|\\.)*")\)', html)
    html = html[:mc.start(1)] + json.dumps(json.dumps(BCEN, ensure_ascii=False, separators=(",", ":")), ensure_ascii=False) + html[mc.end(1):]
    open("index.html", "w", encoding="utf-8").write(html); print("index.html updated")
if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    main(a[0], "--dry-run" in sys.argv) if a else sys.exit(__doc__)
