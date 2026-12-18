import re, difflib, collections
TAL_ALIAS={"anjangaon":"Anjangaon Surji","chandurbazar":"Chandurbazar","chandurrly":"Chandur Railway","dhamangaonrly":"Dhamangaon Railway",
 "nandgaonkhnd":"Nandgaon-Khandeshwar","teosa":"Tiosa","babhulgaon":"Babulgaon","zari":"Zari-Jamani"}
def tkey(s): return re.sub(r"[^a-z]+","",str(s or "").lower())
def nv(s):
    s=str(s or "").lower()
    s=s.replace("khurd","kh").replace("budruk","bk").replace("budruq","bk").replace("bk.","bk").replace("kh.","kh")
    return re.sub(r"[^a-z0-9]+","",s)
def nv2(s): return nv(re.sub(r"\(.*?\)","",str(s or "")))
def phon(s):
    s=nv2(s)
    for a,b in (("sh","s"),("ph","f"),("bh","b"),("dh","d"),("gh","g"),("jh","j"),("ch","c"),("th","t"),("w","v"),("z","j"),("q","k"),
                ("aa","a"),("ee","i"),("ii","i"),("oo","u"),("uu","u"),("ai","e"),("au","o"),("y","i")):
        s=s.replace(a,b)
    s=s.replace("h","")
    return re.sub(r"(.)\1+",r"\1",s)
def skel(s): return re.sub(r"[aeiou]","",phon(s))
def ratio(a,b): return difflib.SequenceMatcher(None,a,b).ratio()
def match_taluka(baked, excel):
    """baked: list of dicts(name, census, idx); excel: list of dicts(name, census, idx) within ONE taluka.
    returns pairs [(bidx, eidx, tier)] and ambiguous bidx set."""
    pairs=[]; ub={b["idx"]:b for b in baked}; ue={e["idx"]:e for e in excel}; amb=set()
    def take(b,e,t): pairs.append((b,e,t)); ub.pop(b,None); ue.pop(e,None)
    # 0 census equality
    ec=collections.defaultdict(list)
    for e in ue.values():
        if e["census"]: ec[e["census"]].append(e["idx"])
    for b in list(ub.values()):
        c=b["census"]
        if c and len(ec.get(c,[]))==1 and ec[c][0] in ue: take(b["idx"],ec[c][0],"census")
    # tiers by key
    for tier,fn in (("exact",nv),("exact-brackets",nv2),("phonetic",phon)):
        gb=collections.defaultdict(list); ge=collections.defaultdict(list)
        for b in ub.values(): gb[fn(b["name"])].append(b["idx"])
        for e in ue.values(): ge[fn(e["name"])].append(e["idx"])
        for k,bl in gb.items():
            el=ge.get(k,[])
            if not k or not el: continue
            if len(bl)==1 and len(el)==1: take(bl[0],el[0],tier)
            else: amb.update(bl)
    amb={b for b in amb if b in ub}
    # fuzzy: mutual best on phonetic string, unique
    def best(sub,pool,key):
        sc=sorted(((ratio(phon(sub),phon(p["name"])),p["idx"]) for p in pool.values()),reverse=True)
        return sc[:2]
    changed=True
    while changed:
        changed=False
        for b in list(ub.values()):
            if b["idx"] in amb or not ue: continue
            sb=best(b["name"],ue,None)
            if not sb or sb[0][0]<0.90: continue
            if len(sb)>1 and sb[1][0]>=sb[0][0]-0.04: continue
            e=ue[sb[0][1]]
            pa,pb=phon(b["name"]),phon(e["name"])
            if pa.startswith(pb) or pb.startswith(pa): continue   # 'X' vs 'X Ujad / X Bhag 1': different villages, never merge
            back=sorted(((ratio(phon(e["name"]),phon(x["name"])),x["idx"]) for x in ub.values()),reverse=True)[:2]
            if back[0][1]!=b["idx"] or (len(back)>1 and back[1][0]>=back[0][0]-0.04): continue
            take(b["idx"],e["idx"],"fuzzy %.2f"%sb[0][0]); changed=True
    # skeleton tier (consonant skeleton equal, unique, long enough)
    gb=collections.defaultdict(list); ge=collections.defaultdict(list)
    for b in ub.values():
        if b["idx"] not in amb: gb[skel(b["name"])].append(b["idx"])
    for e in ue.values(): ge[skel(e["name"])].append(e["idx"])
    for k,bl in gb.items():
        el=ge.get(k,[])
        if len(k)>=4 and len(bl)==1 and len(el)==1: take(bl[0],el[0],"skeleton")
    return pairs,amb,ub,ue
