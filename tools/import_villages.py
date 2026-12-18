#!/usr/bin/env python3
"""Bake a district's village Excel file into index.html (optional).
Usage:  python tools/import_villages.py Akola Akola.xlsx
        python tools/import_villages.py Washim Washim.xlsx
Columns (first row headings): Taluka, Village, Census Code, Watershed, [Gram Panchayat], [District]
Needs: pip install openpyxl.  Users can also import the same file inside the app
(Village Details -> Import Excel / CSV); an in-app import overrides baked data."""
import sys, re, json, openpyxl
RX = [("dist", r"district|जिल्हा"), ("tal", r"taluk|tahsil|tehsil|block|तालुका"), ("cen", r"census|code|कोड"),
      ("ws", r"watershed|water shed|\bmws\b|पाणलोट"), ("gp", r"gram\s?panchayat|\bg\.?\s?p\b|ग्रामपंचायत"),
      ("cat", r"categor|status|exploit|वर्ग"), ("vil", r"village|gaon|गाव|गाँव")]
def role(h):
    h = re.sub(r"\s+", " ", str(h or "").lower()).strip()
    return next((k for k, r in RX if h and re.search(r, h)), None)
def cell(v):
    s = str(v if v is not None else "").strip()
    return re.sub(r"\.0+$", "", s) if re.fullmatch(r"-?\d+\.0+", s) else s
def main(dist, path):
    out = []
    for ws in openpyxl.load_workbook(path, data_only=True).worksheets:
        tab = [list(r) for r in ws.iter_rows(values_only=True)]
        for i, row in enumerate(tab[:20]):
            m = {}
            for c, h in enumerate(row):
                r = role(h)
                if r and r not in m: m[r] = c
            if "tal" in m and "vil" in m:
                rows = []
                for x in tab[i + 1:]:
                    g = lambda k: cell(x[m[k]]) if k in m and m[k] < len(x) else ""
                    if g("tal") and g("vil"): rows.append((g("dist"), [g("tal"), g("vil"), g("cen"), g("ws"), g("gp"), g("cat")]))
                norm = lambda s: re.sub(r"[^a-z\u0900-\u097f]+", "", s.lower())
                hit = [r for d, r in rows if d and norm(dist) in norm(d)]
                out += hit if ("dist" in m and hit) else [r for _, r in rows]
                break
    if not out: sys.exit("No Taluka/Village columns found.")
    html = open("index.html", encoding="utf-8").read()
    mm = re.search(r"/\*BAKED\*/(\{.*?\})/\*END\*/", html, re.S)
    data = json.loads(mm.group(1)); data[dist] = out
    html = html[:mm.start(1)] + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + html[mm.end(1):]
    open("index.html", "w", encoding="utf-8").write(html)
    print(f"{dist}: baked {len(out)} villages into index.html")
if __name__ == "__main__":
    if len(sys.argv) != 3: sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
