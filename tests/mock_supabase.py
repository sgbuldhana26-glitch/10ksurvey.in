"""In-process mock of the Supabase endpoints used by the app (Auth PKCE, PostgREST subset, RPC, Storage).
It reproduces the logic of supabase/01_schema.sql (sync_push, rev sequence, owner check) so the client can be tested without internet.
It can NOT prove that real Row Level Security works - see the testing report."""
import json, re, base64, hashlib, urllib.parse as up

class Cloud:
    def __init__(s, owner="owner@gmail.com"):
        s.owner = owner; s.rev = 0; s.recs = {}; s.versions = []; s.files = {}; s.sfiles = {}; s.status = {}
        s.tokens = {}; s.codes = {}; s.verifiers = {}; s.n = 0
        s.storage_posts = 0; s.fail_storage = 0; s.log = []; s.push_calls = 0; s.login_email = owner
    def uid(s, email): return "uid-" + hashlib.md5(email.encode()).hexdigest()[:12]

def _json(route, status, obj, extra=None):
    h = {"content-type": "application/json", "access-control-allow-origin": "*", "access-control-expose-headers": "*"}
    h.update(extra or {}); route.fulfill(status=status, headers=h, body=json.dumps(obj))

def b64u(b): return base64.urlsafe_b64encode(b).decode().rstrip("=")

def match(row, params):
    for k, v in params.items():
        if k in ("select", "order", "limit", "offset", "on_conflict"): continue
        op, _, val = v.partition(".")
        cur = row.get(k)
        if op == "eq":
            if str(cur).lower() != val.lower() and not (isinstance(cur, bool) and str(cur).lower() == val): return False
        elif op == "gt":
            if not (cur is not None and float(cur) > float(val)): return False
        elif op == "like":
            rx = "^" + re.escape(val).replace("\\*", ".*") + "$"
            if not re.match(rx, str(cur)): return False
    return True

def handler(cloud):
    def h(route, request):
        try: return h2(route, request)
        except Exception as e:
            import traceback; traceback.print_exc(); route.fulfill(status=500, headers={'access-control-allow-origin': '*'}, body=json.dumps({'message': 'mock error ' + repr(e)}))
    def h2(route, request):
        u = up.urlparse(request.url); path = u.path; q = dict(up.parse_qsl(u.query)); m = request.method
        if m == "OPTIONS":
            return route.fulfill(status=204, headers={"access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*", "access-control-max-age": "600"})
        cloud.log.append((m, path))
        if path == "/auth/v1/authorize":
            red = q["redirect_to"]; code = "code%d" % (len(cloud.codes) + 1); cloud.codes[code] = q["code_challenge"]
            return route.fulfill(status=302, headers={"location": red + ("&" if "?" in red else "?") + "code=" + code})
        if path == "/auth/v1/token":
            body = json.loads(request.post_data or "{}"); gt = q.get("grant_type")
            if gt == "pkce":
                ch = cloud.codes.pop(body.get("auth_code"), None)
                if ch is None or b64u(hashlib.sha256(body.get("code_verifier", "").encode()).digest()) != ch:
                    return _json(route, 400, {"error_description": "invalid PKCE"})
                email = cloud.login_email
            else:
                t = cloud.tokens.get(body.get("refresh_token"))
                if not t or t.get("revoked"): return _json(route, 400, {"error_description": "invalid refresh token"})
                email = t["email"]
            cloud.n += 1; at = "at-%d" % cloud.n; rt = "rt-%d" % cloud.n
            cloud.tokens[at] = {"email": email}; cloud.tokens[rt] = {"email": email}
            return _json(route, 200, {"access_token": at, "refresh_token": rt, "expires_in": 3600, "user": {"id": cloud.uid(email), "email": email}})
        if path == "/auth/v1/logout": return _json(route, 204, {})
        # everything below needs a valid bearer token
        tok = (request.headers.get("authorization") or "").replace("Bearer ", "")
        who = cloud.tokens.get(tok)
        if not who: return _json(route, 401, {"message": "JWT invalid"})
        email = who["email"]; uid = cloud.uid(email); is_owner = email == cloud.owner
        if path == "/rest/v1/rpc/is_owner": return _json(route, 200, is_owner)
        if not is_owner: return _json(route, 403, {"message": "row-level security: not authorised"})
        if path.startswith("/rest/v1/rpc/sync_push"):
            cloud.push_calls += 1; items = json.loads(request.post_data)["p_items"]; res = []
            for it in items:
                k = (it["district"], it["store"], it["rkey"]); cur = cloud.recs.get(k); dele = bool(it.get("deleted")); cts = it.get("client_ts", 0)
                def put(st):
                    cloud.rev += 1
                    if cur: cloud.versions.append(dict(cur))
                    d = it["data"] if "data" in it else (cur or {}).get("data")
                    cloud.recs[k] = dict(owner=uid, district=k[0], store=k[1], rkey=k[2], data=d, deleted=dele, rev=cloud.rev, client_ts=cts, device_id=it.get("device_id"))
                    return st
                if not cur: st = put("created")
                elif cur["rev"] == it.get("base_rev", -1): st = put("updated")
                elif ("data" not in it or cur["data"] == it["data"]) and cur["deleted"] == dele: st = "unchanged"
                elif cur["client_ts"] > cts: st = "conflict_cloud_newer"
                else: st = put("conflict_local_newer")
                res.append(dict(district=k[0], store=k[1], rkey=k[2], status=st, rev=cloud.recs[k]["rev"]))
            return _json(route, 200, res)
        if path.startswith("/rest/v1/rpc/storage_usage"):
            agg = {}
            for r in cloud.sfiles.values(): a = agg.setdefault(r["district"], [0, 0]); a[0] += 1; a[1] += r["size"]
            return _json(route, 200, [dict(district=d, files=a[0], bytes=a[1]) for d, a in agg.items()])
        mt = re.match(r"/rest/v1/(\w+)$", path)
        if mt:
            t = mt.group(1)
            if m == "POST":
                rows = json.loads(request.post_data)
                for r in rows:
                    if t == "sync_files": cloud.sfiles[r["path"]] = dict(r, owner=uid)
                    elif t == "sync_status": cloud.status[(r["district"], r["device_id"])] = dict(r, owner=uid)
                return route.fulfill(status=201, headers={"access-control-allow-origin": "*"}, body="")
            if t == "sync_records": rows = list(cloud.recs.values())
            elif t == "v_wells":
                rows = [dict(district=r["district"], well_key=r["rkey"], well_no=r["data"].get("w_no"), sheet_no=r["data"].get("w_sheet"), taluka=r["data"].get("w_tal"), village=r["data"].get("w_village"), survey_date=r["data"].get("w_date"), record=r["data"], updated_at="", rev=r["rev"]) for r in cloud.recs.values() if r["store"] == "w10k" and not r["deleted"]]
            elif t == "sync_files": rows = list(cloud.sfiles.values())
            elif t == "sync_status": rows = [dict(v) for v in cloud.status.values()]
            else: return _json(route, 404, {"message": "no table"})
            rows = [r for r in rows if match(r, q)]
            o = q.get("order")
            if o: f, _, d = o.partition("."); rows.sort(key=lambda r: (r.get(f) is None, r.get(f) if not isinstance(r.get(f), str) else r.get(f)), reverse=(d == "desc"))
            off = int(q.get("offset", 0)); lim = int(q.get("limit", 1000)); total = len(rows)
            return _json(route, 200, rows[off:off + lim], {"content-range": "%d-%d/%d" % (off, off + min(lim, total - off) - 1, total)})
        ms = re.match(r"/storage/v1/object/(?:authenticated/)?survey-files/(.+)$", path)
        if ms:
            p = up.unquote(ms.group(1))
            if p.split("/")[0] != uid: return _json(route, 403, {"message": "storage policy"})
            if m == "POST":
                cloud.storage_posts += 1
                if cloud.fail_storage > 0: cloud.fail_storage -= 1; return _json(route, 500, {"message": "simulated storage failure"})
                cloud.files[p] = request.post_data_buffer or b""; return _json(route, 200, {"Key": "survey-files/" + p})
            if p not in cloud.files: return route.fulfill(status=404, headers={"access-control-allow-origin": "*"}, body="")
            if m == "HEAD": return route.fulfill(status=200, headers={"access-control-allow-origin": "*", "access-control-expose-headers": "*", "content-length": str(len(cloud.files[p]))}, body=b"")
            return route.fulfill(status=200, headers={"access-control-allow-origin": "*", "content-type": "application/octet-stream"}, body=cloud.files[p])
        ms = re.match(r"/storage/v1/object/sign/survey-files/(.+)$", path)
        if ms: return _json(route, 200, {"signedURL": "/object/sign/survey-files/" + ms.group(1) + "?token=t"})
        return _json(route, 404, {"message": "mock: unhandled " + path})
    return h
