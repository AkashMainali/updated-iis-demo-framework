#!/usr/bin/env python3
"""Live check of the data gateway: upload -> screen -> hold -> review -> approve -> catalog -> reveal, then a model call.

Run from platform/ with the usual terminal setup (KUBECONFIG set, OC pointing at oc):
    python3 scripts/data-gateway-e2e.py

It signs in as real demo users: it reads their passwords from secrets/demo-users.txt on this computer and never prints
them. To get tokens it makes a short-lived sign-in client in the realm, and deletes it again at the end.
Standard library only; nothing is installed. The test upload uses made-up values and stays in the catalog afterwards.
"""
import json
import os
import re
import signal
import ssl
import subprocess
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OC = os.environ.get("OC") or os.path.join(ROOT, ".work/bin/stable-5.0/oc")
os.environ.setdefault("KUBECONFIG", os.path.join(ROOT, ".work/iis-demo/auth/kubeconfig"))
CTX = ssl.create_default_context()
CTX.check_hostname, CTX.verify_mode = False, ssl.CERT_NONE  # the lab uses self-signed certificates
REALM = "iis"
results = []


def oc(*args, check=True):
    p = subprocess.run([OC, *args], capture_output=True, text=True)
    if check and p.returncode:
        sys.exit("oc %s failed: %s" % (" ".join(args[:4]), p.stderr.strip()[:300]))
    return p.stdout.strip()


def check(name, ok, detail=""):
    results.append(ok)
    print("  %s  %s%s" % ("PASS" if ok else "FAIL", name, ("  (" + detail + ")") if detail and not ok else ""))


def http(method, url, headers=None, body=None, form=None, files=None):
    data = None
    h = dict(headers or {})
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded"
    elif files is not None:
        b = "----e2e" + str(int(time.time()))
        parts = []
        for k, v in files.items():
            fn, content = v
            parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\n\r\n" % (b, k, fn)).encode() + content + b"\r\n")
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"data_class\"\r\n\r\nrestricted\r\n--%s--\r\n" % (b, b)).encode())
        data = b"".join(parts)
        h["Content-Type"] = "multipart/form-data; boundary=" + b
    elif body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, context=CTX, timeout=60) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"raw": raw.decode(errors="replace")[:200]}


def main():
    domain = oc("get", "ingresses.config/cluster", "-o", "jsonpath={.spec.domain}")
    kc = "https://keycloak." + domain
    secret = oc("get", "secret", "iis-keycloak-initial-admin", "-n", "iis-identity", "-o", "json")
    import base64
    s = json.loads(secret)["data"]
    adm = {k: base64.b64decode(s[k]).decode() for k in ("username", "password")}
    users = {}
    for line in open(os.path.join(ROOT, "secrets/demo-users.txt")):
        m = re.match(r"(\w+) \((\w+)\): (\S+)", line.strip())
        if m:
            users[m.group(1)] = m.group(3)

    _, t = http("POST", kc + "/realms/master/protocol/openid-connect/token",
                form={"client_id": "admin-cli", "grant_type": "password", "username": adm["username"], "password": adm["password"]})
    admin = {"Authorization": "Bearer " + t["access_token"]}
    http("POST", kc + "/admin/realms/%s/clients" % REALM, admin,
         body={"clientId": "data-e2e", "publicClient": True, "directAccessGrantsEnabled": True, "standardFlowEnabled": False})
    cid = http("GET", kc + "/admin/realms/%s/clients?clientId=data-e2e" % REALM, admin)[1][0]["id"]
    forwards = []
    try:
        def token(user):
            c, j = http("POST", kc + "/realms/%s/protocol/openid-connect/token" % REALM,
                        form={"client_id": "data-e2e", "grant_type": "password", "username": user, "password": users[user]})
            if c != 200:
                sys.exit("could not sign in as %s (%s)" % (user, c))
            return {"Authorization": "Bearer " + j["access_token"]}
        casey, jordan, riley, avery, sam = token("casey"), token("jordan"), token("riley"), token("avery"), token("sam")

        for name, port in (("intake-agent", 18081), ("review-queue", 18082), ("approved-catalog", 18083)):
            forwards.append(subprocess.Popen([OC, "-n", "iis-data", "port-forward", "svc/" + name, "%d:8080" % port],
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        time.sleep(4)
        I, R, C = "http://127.0.0.1:18081", "http://127.0.0.1:18082", "http://127.0.0.1:18083"
        name = "e2e-%d.csv" % int(time.time())
        raw = {"ssn": "900-12-3456", "phone": "(732) 555-0142", "email": "e2e.person@example.com"}
        csv = ("borrower,note\nTest Person,SSN %s phone %s email %s\nTotals,assets 1482000000\n" % (raw["ssn"], raw["phone"], raw["email"])).encode()

        print("1. Screening")
        c, j = http("POST", I + "/intake", casey, files={"file": (name, csv)})
        check("a user's upload is accepted and held for review", c == 200 and j.get("status") == "pending_review", str(j)[:150])
        item = j.get("item_id", "")
        check("the personal values were found (SSN, phone, email)", {"US_SSN", "PHONE", "EMAIL"} <= set(j.get("entities_tokenized", {})), str(j)[:150])
        check("an auditor cannot upload", http("POST", I + "/intake", avery, files={"file": (name, csv)})[0] == 403)
        check("no token means no access", http("POST", I + "/intake", {}, files={"file": (name, csv)})[0] == 401)

        print("2. Review")
        check("an ordinary user cannot open the review queue", http("GET", R + "/api/items", casey)[0] == 403)
        c, j = http("GET", R + "/api/items/" + item, riley)
        text = j.get("tokenized_text", "")
        check("the reviewer sees tokens, not the original values", c == 200 and not any(v in text for v in raw.values()), text[:120])
        check("money figures are left alone", "1482000000" in text)
        check("a person cannot review their own upload", http("POST", R + "/api/items/%s/decision" % item, casey, body={"decision": "approve_tokenized"})[0] == 403)
        check("the held item is not in the catalog yet", item not in [e["id"] for e in http("GET", C + "/catalog", jordan)[1].get("entries", [])])

        print("3. Approve and catalog")
        c, j = http("POST", R + "/api/items/%s/decision" % item, riley,
                    body={"decision": "approve_tokenized", "permissions": {"apps": [], "roles": ["user", "banker", "reviewer"]}})
        check("the reviewer approves it", c == 200 and j.get("status") == "approved", str(j)[:150])
        c, j = http("GET", C + "/catalog/" + item, jordan)
        check("it is in the catalog with where it came from",
              c == 200 and j.get("provenance", {}).get("approved_by") == "riley" and j.get("provenance", {}).get("submitted_by") == "casey", str(j)[:150])
        check("the catalog text has no original values", not any(v in j.get("tokenized_text", "") for v in raw.values()))
        check("a role the entry does not list cannot read it", http("GET", C + "/catalog/" + item, avery)[0] == 404)

        print("4. Reveal")
        tok = re.search(r"\[EMAIL:[0-9a-f]+\]", text)
        tok = tok.group(0) if tok else "[EMAIL:none]"
        check("a user without the reveal right is refused", http("POST", R + "/api/reveal", casey, body={"token": tok, "reason": "x"})[0] == 403)
        check("a reveal without a reason is refused", http("POST", R + "/api/reveal", riley, body={"token": tok, "reason": ""})[0] == 400)
        c, j = http("POST", R + "/api/reveal", riley, body={"token": tok, "reason": "data gateway live check"})
        check("the reviewer reveals the original value", c == 200 and j.get("value") == raw["email"], str(c))

        print("5. An app reads the catalog")
        code = ("import httpx;r=httpx.get('http://approved-catalog.iis-data.svc:8080/catalog',timeout=20);"
                "print(r.status_code, len(r.json().get('entries',[])) if r.status_code==200 else r.text[:80])")
        out = oc("-n", "iis-app-amboy", "exec", "deploy/amboy-deid-gateway", "--", "python3", "-c", code, check=False)
        check("Amboy, recognised by its namespace, can read the catalog", out.startswith("200 "), out)

        print("6. A flagged prompt is held for review")
        code = ("import httpx,json;r=httpx.post('http://user-gateway.iis-gateway.svc:8080/v1/chat/completions',timeout=30,"
                "json={'messages':[{'role':'user','content':'Client SSN is 900-12-3456, please summarise the file'}]});"
                "print(r.status_code, json.dumps(r.json().get('error',{})))")
        out = oc("-n", "iis-app-amboy", "exec", "deploy/amboy-deid-gateway", "--", "python3", "-c", code, check=False)
        m = re.match(r"(\d+) (\{.*\})", out.strip())
        err = json.loads(m.group(2)) if m else {}
        check("the gateway holds the prompt instead of sending it", bool(m) and m.group(1) == "409" and err.get("code") == "held_for_review", out[:200])
        held = err.get("review_item", "")
        c, j = http("GET", R + "/api/items/" + held, riley) if held else (0, {})
        check("the reviewer sees it as a held request, masked", c == 200 and j.get("scope") == "flagged_requests" and "900-12-3456" not in j.get("tokenized_text", ""), str(j)[:150])
        check("it says which app sent it", j.get("submitted_by") == "app:amboy", str(j.get("submitted_by")))
        if held:
            http("POST", R + "/api/items/%s/decision" % held, riley, body={"decision": "reject", "reason": "data gateway live check"})

        print("7. Evidence")
        rows = oc("-n", "iis-evidence", "exec", "evidence-db-0", "--", "psql", "-U", "evidence", "-d", "evidence", "-tA", "-c",
                  "select decision, count(*) from audit_records where destination in ('intake-agent','review-queue','approved-catalog') "
                  "and timestamp > now() - interval '10 minutes' group by 1 order by 1", check=False)
        for want in ("intake:held_for_review", "review:approve_tokenized", "reveal:revealed", "catalog:read", "hold:held_for_review"):
            check("a record was written: " + want, want in rows, rows.replace("\n", " ")[:200])

        print("8. Router and evidence screens")
        code = ("import httpx,json;"
                "r=httpx.post('http://router.iis-gateway.svc:8080/route',timeout=20,json={'app':'amboy','feature':'ai_insights','capability':'chat','data_class':'tokenized'});"
                "print(r.status_code, json.dumps(r.json()))")
        rt = oc("-n", "iis-app-amboy", "exec", "deploy/amboy-deid-gateway", "--", "python3", "-c", code, check=False)
        check("the router sends tokenized data to a model destination", rt.startswith("200 ") and '"allowed": true' in rt and "external-frontier" in rt, rt[:200])
        code = code.replace("'feature':'ai_insights'", "'feature':'sensitive_document_intake'")
        rt = oc("-n", "iis-app-amboy", "exec", "deploy/amboy-deid-gateway", "--", "python3", "-c", code, check=False)
        check("the router refuses a feature that declares no model call", rt.startswith("403 ") and "call_not_declared" in rt, rt[:200])
        forwards.append(subprocess.Popen([OC, "-n", "iis-evidence", "port-forward", "svc/evidence-api", "18090:8080"],
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        time.sleep(3)
        E = "http://127.0.0.1:18090"
        c, j = http("GET", E + "/api/summary?days=1", avery)
        check("the auditor sees the summary", c == 200 and j.get("total", 0) > 0, str(j)[:150])
        check("the auditor sees the records", http("GET", E + "/api/records?days=1", avery)[0] == 200)
        check("HR sees usage counts", http("GET", E + "/api/usage?days=1", sam)[0] == 200)
        check("HR cannot see audit records", http("GET", E + "/api/records?days=1", sam)[0] == 403)
        check("HR cannot see the audit summary", http("GET", E + "/api/summary?days=1", sam)[0] == 403)
        check("an ordinary user sees neither", http("GET", E + "/api/usage?days=1", casey)[0] == 403)
        check("a reviewer cannot read the audit records", http("GET", E + "/api/records?days=1", riley)[0] == 403)
        check("no token means no access", http("GET", E + "/api/summary?days=1", {})[0] == 401)

        print("9. A person's role and the data class apply at the user gateway")
        def gw_call(headers):
            code = ("import httpx,json;r=httpx.post('http://user-gateway.iis-gateway.svc:8080/v1/chat/completions',timeout=30,"
                    "headers=%r,json={'messages':[{'role':'user','content':'hello'}]});"
                    "print(r.status_code, json.dumps(r.json().get('error',{})))" % headers)
            return oc("-n", "iis-app-amboy", "exec", "deploy/amboy-deid-gateway", "--", "python3", "-c", code, check=False)
        base = {"x-iis-feature": "ai_insights", "x-iis-data-class": "tokenized"}
        out = gw_call({**base, "x-iis-user-token": sam["Authorization"].split(" ", 1)[1]})
        check("a person whose role cannot use models (HR) is refused", out.startswith("403 ") and "role_cannot_use_models" in out, out[:200])
        out = gw_call({**base, "x-iis-user-token": "not-a-real-token"})
        check("a token that does not verify is refused", out.startswith("401 ") and "user_token_invalid" in out, out[:200])
        out = gw_call({**base, "x-iis-data-class": "restricted"})
        check("data of a class the app has not declared (restricted) is refused", out.startswith("403 ") and "call_not_declared" in out, out[:200])
        time.sleep(1)
        rows = oc("-n", "iis-evidence", "exec", "evidence-db-0", "--", "psql", "-U", "evidence", "-d", "evidence", "-tA", "-c",
                  "select caller, role, decision from audit_records where decision like 'block:%' and timestamp > now() - interval '5 minutes'", check=False)
        check("the refusal of HR is recorded under the person's name and role", any(l.startswith("sam|") and "hr" in l.split("|")[1].split(",") and l.endswith("|block:role_cannot_use_models") for l in rows.splitlines()), rows.replace("\n", " ")[:300])
        check("the refusal of the restricted class is recorded", "block:call_not_declared" in rows, rows.replace("\n", " ")[:200])
        print("10. NeMo Guardrails is part of the guardrail plane")
        code = ("import json,httpx;"
                "h=httpx.get('http://localhost:8080/healthz').json();"
                "r=httpx.post('http://localhost:8080/check',json={'direction':'inbound','text':'Please email jane.doe@example.com the file'}).json();"
                "print(json.dumps({'nemo':h.get('nemo'),'decision':r.get('decision'),'detail':[x.get('detail') for x in r.get('results',[])]}))")
        time.sleep(15)  # a fresh guardrails pod warms NeMo up in the background
        out = oc("-n", "iis-gateway", "exec", "deploy/guardrails", "--", "python3", "-c", code, check=False)
        try:
            gj = json.loads(out.splitlines()[-1])
        except Exception:
            gj = {}
        nemo = gj.get("nemo") or {}
        check("the guardrails service is connected to NeMo Guardrails", bool(nemo.get("configured")), out[:200])
        check("NeMo answered the calls (no failures)", nemo.get("failures", 1) == 0, str(nemo))
        check("personal data in a prompt is flagged, with NeMo named in the result", gj.get("decision") == "flag_for_review" and "nemo:" in json.dumps(gj.get("detail")), out[:200])
        print("11. A model call goes through, and the local model answers inside the cluster")
        code = ("import httpx,json;r=httpx.post('http://user-gateway.iis-gateway.svc:8080/v1/chat/completions',timeout=120,"
                "headers=%r,json={'messages':[{'role':'user','content':'Reply with the single word: ready'}],'max_tokens':16});"
                "j=r.json();print(r.status_code, json.dumps({'text':((j.get('choices') or [{}])[0].get('message') or {}).get('content',''),"
                "'tokens':(j.get('usage') or {}).get('total_tokens',0),'error':j.get('error',{})}))"
                % {**base, "x-iis-user-token": casey["Authorization"].split(" ", 1)[1]})
        out = oc("-n", "iis-app-amboy", "exec", "deploy/amboy-deid-gateway", "--", "python3", "-c", code, check=False)
        m = re.match(r"(\d+) (\{.*\})", out.strip())
        reply = json.loads(m.group(2)) if m else {}
        check("a permitted call (a user, tokenized data, a declared feature) is answered by the model",
              bool(m) and m.group(1) == "200" and bool(reply.get("text")) and reply.get("tokens", 0) > 0, out[:200])
        penv = oc("-n", "iis-gateway", "get", "deploy/user-gateway", "-o",
                  "jsonpath={.spec.template.spec.containers[0].env[?(@.name=='IIS_PROVIDER_URL')].value}", check=False)
        print("      model route: %s" % ("through Models-as-a-Service (MaaS)" if "/maas" in penv or "maas." in penv else "direct to the provider (%s)" % penv[:60]))
        time.sleep(1)
        rows = oc("-n", "iis-evidence", "exec", "evidence-db-0", "--", "psql", "-U", "evidence", "-d", "evidence", "-tA", "-c",
                  "select caller, role, destination, decision, tokens from audit_records "
                  "where decision = 'allow' and destination <> '' and timestamp > now() - interval '5 minutes' order by timestamp desc limit 5", check=False)
        check("the call is recorded under the person's name, with its destination and tokens",
              any(l.startswith("casey|") and l.split("|")[2] and int(l.split("|")[4] or 0) > 0 for l in rows.splitlines()), rows.replace("\n", " ")[:300])
        lk = oc("-n", "iis-gateway", "get", "secret", "iis-maas-key-local", "-o", "name", check=False)
        if lk:
            code = ("import httpx,json,os;r=httpx.post(os.environ['IIS_LOCAL_URL'].rstrip('/')+'/chat/completions',verify=False,timeout=300,"
                    "headers={'Authorization':'Bearer '+os.environ['IIS_LOCAL_KEY']},json={'model':os.environ['IIS_LOCAL_MODEL'],"
                    "'messages':[{'role':'user','content':'Reply with the single word: ready'}],'max_tokens':8});"
                    "j=r.json();print(r.status_code, (j.get('usage') or {}).get('total_tokens',0))")
            out = oc("-n", "iis-gateway", "exec", "deploy/user-gateway", "--", "python3", "-c", code, check=False)
            check("the on-cluster model answers through MaaS, with the gateway's own key", out.startswith("200 ") and not out.endswith(" 0"), out[:200])
        else:
            print("  SKIP  the on-cluster model is not set up (playbooks/34-cpu-model-node.yml, 38-local-model.yml)")
        print("12. Streamed answers arrive in pieces, checked as they go")
        code = ("import httpx,json,time;t0=time.time();n=0;first=None;txt='';done=False\n"
                "with httpx.stream('POST','http://user-gateway.iis-gateway.svc:8080/v1/chat/completions',timeout=120,headers=%r,"
                "json={'messages':[{'role':'user','content':'Write three short sentences about banking.'}],'max_tokens':200,'stream':True}) as r:\n"
                " code=r.status_code\n"
                " for line in r.iter_lines():\n"
                "  if line.startswith('data:') and line[5:].strip()=='[DONE]': done=True\n"
                "  elif line.startswith('data:') and line[5:].strip():\n"
                "   try: j=json.loads(line[5:])\n"
                "   except ValueError: continue\n"
                "   for c in j.get('choices') or []:\n"
                "    d=(c.get('delta') or {}).get('content') or ''\n"
                "    if d:\n"
                "     n+=1; txt+=d; first=first if first is not None else round(time.time()-t0,1)\n"
                "print(code, json.dumps({'pieces':n,'chars':len(txt),'first_s':first,'total_s':round(time.time()-t0,1),'done':done}))"
                % {**base, "x-iis-user-token": casey["Authorization"].split(" ", 1)[1]})
        out = oc("-n", "iis-app-amboy", "exec", "deploy/amboy-deid-gateway", "--", "python3", "-c", code, check=False)
        m = re.match(r"(\d+) (\{.*\})", out.strip().splitlines()[-1] if out.strip() else "")
        sj = json.loads(m.group(2)) if m else {}
        check("a streamed call is answered with text and ends properly", bool(m) and m.group(1) == "200" and sj.get("chars", 0) > 0 and sj.get("done"), out[:200])
        check("the answer arrives in more than one piece", sj.get("pieces", 0) > 1, str(sj))
        print("      first text after %ss, finished after %ss, %s pieces" % (sj.get("first_s"), sj.get("total_s"), sj.get("pieces")))
    finally:
        for p in forwards:
            p.send_signal(signal.SIGTERM)
        http("DELETE", kc + "/admin/realms/%s/clients/%s" % (REALM, cid), admin)
    print("\n%s: %d of %d checks passed" % ("DATA GATEWAY GREEN" if all(results) else "DATA GATEWAY NOT GREEN", sum(results), len(results)))
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
