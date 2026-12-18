import openpyxl,re,collections,json,difflib
UP="/mnt/user-data/uploads/"
def nv(s):
    s=str(s or "").lower()
    s=s.replace("khurd","kh").replace("budruk","bk").replace("bk.","bk").replace("kh.","kh")
    return re.sub(r"[^a-z0-9]+","",s)
def nv2(s): return nv(re.sub(r"\(.*?\)","",str(s or "")))   # fallback: ignore brackets
def nw(s): return re.sub(r"[^a-z0-9]+","",str(s or "").lower())
def cap(s): return " ".join(w[:1].upper()+w[1:] for w in re.sub(r"\s+"," ",str(s).strip()).split(" "))
CAT={"safe":"Safe","semicritical":"Semi-critical","critical":"Critical","overexploited":"Over-exploited","salinity":"Saline","saline":"Saline","salinepoorquality":"Saline"}
def cat(s): return CAT.get(re.sub(r"[^a-z]+","",str(s or "").lower()),str(s or "").strip().title())

# ---------- Akola: village+watershed list is the master; census file supplies ONLY the census code ----------
V=openpyxl.load_workbook(UP+"Akola_dist_Village_and_watershed_list.xlsx",data_only=True)
C=openpyxl.load_workbook(UP+"Akola_cences_code_list_.xlsx",data_only=True)
vil=[]
for sh in ["Safe","Semi Critical","Critical","OE","Saline"]:
    for r in V[sh].iter_rows(min_row=5,values_only=True):
        if r[0] is None or not isinstance(r[3],str): continue
        vil.append(dict(tal=cap(r[2]),vil=re.sub(r"\s+"," ",r[3]).strip(),ws=re.sub(r"\s+"," ",str(r[4]).strip()),cat=cat(r[5])))
cen=[]
for ws in C.worksheets:
    rows=list(ws.iter_rows(values_only=True)); hi=None
    for i,r in enumerate(rows[:5]):
        if any('census' in str(x or '').lower() for x in r): hi=i;break
    if hi is None: continue
    h=[str(x or '').lower().strip() for x in rows[hi]]
    ci=[i for i,x in enumerate(h) if 'census' in x][0]; ti=h.index('taluka')
    if ws.title in('Mini_Watershed','combo2'): vi=[i for i,x in enumerate(h) if x==''][0]
    else: vi=[i for i,x in enumerate(h) if x in('name of village','village')][0]
    wi=[i for i,x in enumerate(h) if 'elementary' in x]; wi=wi[0] if wi else None
    for r in rows[hi+1:]:
        if r[ci] is None or not r[vi]: continue
        code=re.sub(r"\.0+$","",str(r[ci]).strip())
        if re.fullmatch(r"\d{6}",code): cen.append((nv(r[ti]),str(r[vi]).strip(),nw(r[wi]) if wi is not None and r[wi] else "",code))
idx=collections.defaultdict(lambda:collections.defaultdict(set)); idx2=collections.defaultdict(lambda:collections.defaultdict(set))
for t,v,w,c in cen: idx[(t,nv(v))][w].add(c); idx2[(t,nv2(v))][w].add(c)
def look(t,v,w):
    for ix,key in ((idx,nv(v)),(idx2,nv2(v))):
        d=ix.get((t,key))
        if not d: continue
        if w in d and len(d[w])==1: return next(iter(d[w])),"ok"
        allc=set().union(*d.values())
        if len(allc)==1: return next(iter(allc)),"ok"
        return "", "ambiguous"
    return "", "missing"
ak=[];amb=[];miss=[]
for v in vil:
    c,st=look(nv(v['tal']),v['vil'],nw(v['ws']))
    if st=="ambiguous": amb.append(v)
    if st=="missing": miss.append(v)
    ak.append([v['tal'],v['vil'],c,v['ws'],"",v['cat']])
print("Akola villages",len(ak),"with census",sum(1 for r in ak if r[2]),"ambiguous",len(amb),"missing",len(miss))
# ---------- Amravati ----------
A=openpyxl.load_workbook(UP+"Amravati_Dist_Village_and_watershed_list.xlsx",data_only=True)
am=[]
for ws in A.worksheets:
    for r in ws.iter_rows(min_row=3,values_only=True):
        if r[0] is None or not isinstance(r[3],str) or not r[3].strip() or not r[2]: continue
        am.append([cap(r[2]),re.sub(r"\s+"," ",r[3]).strip(),"",re.sub(r"\s+"," ",str(r[4] or "")).strip(),"",cat(r[5])])
print("Amravati villages",len(am),"talukas",sorted(set(r[0] for r in am)))
json.dump({"Akola":ak,"Amravati":am},open("baked.json","w",encoding="utf-8"),ensure_ascii=False,separators=(",",":"))
json.dump({"ambiguous":[[v['tal'],v['vil'],v['ws']] for v in amb]},open("akola_unresolved.json","w"),ensure_ascii=False)
print(collections.Counter(r[5] for r in ak),collections.Counter(r[5] for r in am))
