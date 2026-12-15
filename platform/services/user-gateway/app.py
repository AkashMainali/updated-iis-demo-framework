"""user-gateway: the access boundary and routing layer.

An OpenAI-compatible API in front of the model providers. For each call it
  1. works out which app is calling (the pod's namespace, looked up from the caller's IP; headers only for tests),
  2. asks the router (IIS_ROUTER_URL) whether the call is allowed and where it goes, from the app's manifest and routing.yml;
     if the router cannot be reached the call is refused, never let through,
  3. holds the provider key itself and forwards the call to that destination,
  4. enforces the manifest quotas, and
  5. writes one evidence record per call (fields from audit.yml) to the evidence database.
Apps never hold a provider key and never name a model: the gateway sets the model for the destination.
Guardrails are a separate service (IIS_GUARDRAILS_URL). Each prompt is checked before it leaves and each answer before
it is returned. If the guardrails service cannot be reached the call is refused, never let through. A streamed answer is
sent as it arrives, in windows: the answer so far is checked every IIS_STREAM_WINDOW characters and text is released only
after a check that also covered IIS_STREAM_LOOKAHEAD more characters; a violation ends the stream with an error and a last
check runs at the end. A flagged prompt is not sent anywhere: its masked text is placed in the review queue (intake-agent /hold)
and the caller gets held_for_review with the queue item's id. If it cannot be queued the call is refused as review_unavailable.
"""
import json
import os
import time
from collections import defaultdict, deque

import httpx
import yaml
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

ROUTER_URL = os.environ.get("IIS_ROUTER_URL", "http://router.iis-gateway.svc:8080")  # the routing layer decides the destination
# destination name -> {base_url, key (env var name), model}
PROVIDER_URL = os.environ.get("IIS_PROVIDER_URL", "https://api.anthropic.com/v1")
PROVIDER_KEY = os.environ.get("IIS_PROVIDER_KEY", "")
# Off only for the demo's self-signed MaaS gateway certificate. A real certificate authority makes this unnecessary.
PROVIDER_VERIFY_TLS = os.environ.get("IIS_PROVIDER_VERIFY_TLS", "true").lower() != "false"
# The model that runs inside OpenShift AI (reached through MaaS). Its prompts never leave the cluster.
LOCAL_URL = os.environ.get("IIS_LOCAL_URL", "")
LOCAL_KEY = os.environ.get("IIS_LOCAL_KEY", "")
LOCAL_MODEL = os.environ.get("IIS_LOCAL_MODEL", "granite-local")
LOCAL_DESTINATION = os.environ.get("IIS_LOCAL_DESTINATION", "local-model")
LOCAL_VERIFY_TLS = os.environ.get("IIS_LOCAL_VERIFY_TLS", "true").lower() != "false"
PROVIDER_MODEL = os.environ.get("IIS_PROVIDER_MODEL", "claude-haiku-5-5")
# Sampling settings the provider may refuse for the chosen model (Anthropic rejects temperature on newer models).
DROP_PARAMS = [p.strip() for p in os.environ.get("IIS_PROVIDER_DROP_PARAMS", "temperature,top_p,top_k").split(",") if p.strip()]
PROVIDER_DESTINATION = os.environ.get("IIS_PROVIDER_DESTINATION", "external-frontier")
# Streaming: check the answer every STREAM_WINDOW characters; send text only once STREAM_LOOKAHEAD further characters were checked too.
STREAM_WINDOW = int(os.environ.get("IIS_STREAM_WINDOW", "300"))
STREAM_LOOKAHEAD = int(os.environ.get("IIS_STREAM_LOOKAHEAD", "150"))
TRUST_HEADERS = os.environ.get("IIS_TRUST_CALLER_HEADERS", "false").lower() == "true"  # tests only
INTAKE_URL = os.environ.get("IIS_INTAKE_URL", "")  # the data gateway's intake-agent; empty means nothing can be held (local tests only)
GUARDRAILS_URL = os.environ.get("IIS_GUARDRAILS_URL", "")  # empty means no guardrails (local tests only)
POLICY_PATH = os.environ.get("IIS_POLICY_PATH", "/etc/iis-policy")
OIDC_ISSUER = os.environ.get("IIS_OIDC_ISSUER", "")
OIDC_JWKS_URL = os.environ.get("IIS_OIDC_JWKS_URL", "")
KUBE_API = os.environ.get("IIS_KUBE_API", "https://kubernetes.default.svc")
SA_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"

app = FastAPI(title="user-gateway")
_pods = {}  # ip -> (namespace, expiry)
_minute = defaultdict(deque)  # app -> request times
_day = defaultdict(lambda: [0, 0])  # app -> [day number, tokens]


_jwks = None


def verify_person(token):
    """The person an app is acting for: (name, realm roles) from a sign-in token, or an exception when it does not verify."""
    import jwt
    global _jwks
    if _jwks is None:
        _jwks = jwt.PyJWKClient(OIDC_JWKS_URL, cache_keys=True)
    key = _jwks.get_signing_key_from_jwt(token).key
    claims = jwt.decode(token, key, algorithms=["RS256"], issuer=OIDC_ISSUER or None,
                        options={"verify_aud": False, "verify_iss": bool(OIDC_ISSUER)})
    return claims.get("preferred_username") or claims.get("sub", "unknown"), (claims.get("realm_access") or {}).get("roles", [])


def roles_may_use_models(roles):
    """True when any of the person's roles has can_use_models in policy/access.yml."""
    try:
        with open(os.path.join(POLICY_PATH, "access.yml")) as fh:
            known = (yaml.safe_load(fh) or {}).get("access_roles", [])
    except OSError:
        return False  # no policy to read means no permission, never the other way
    return any(r.get("can_use_models") for r in known if r["name"] in roles)


async def ask_router(name, feature, capability, klass):
    """Ask the router where this call may go. Returns its answer, or None when it could not be asked (the call is refused)."""
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.post(ROUTER_URL.rstrip("/") + "/route",
                             json={"app": name, "feature": feature, "capability": capability, "data_class": klass})
        if r.status_code in (200, 403):
            return r.json()
    except (httpx.HTTPError, ValueError):
        pass
    return None


async def caller_namespace(request: Request):
    ip = request.client.host if request.client else ""
    hit = _pods.get(ip)
    if hit and hit[1] > time.time():
        return hit[0]
    try:
        with open(SA_DIR + "/token") as fh:
            token = fh.read().strip()
        async with httpx.AsyncClient(verify=SA_DIR + "/ca.crt", timeout=5) as c:
            r = await c.get(KUBE_API + "/api/v1/pods", params={"fieldSelector": "status.podIP=" + ip},
                            headers={"Authorization": "Bearer " + token})
        items = r.json().get("items", [])
        ns = items[0]["metadata"]["namespace"] if items else ""
    except Exception:
        ns = ""
    _pods[ip] = (ns, time.time() + 60)
    return ns


def evidence(rec):
    print("EVIDENCE " + json.dumps(rec), flush=True)
    host = os.environ.get("IIS_EVIDENCE_DB_HOST")
    if not host:
        return
    try:
        import psycopg
        with psycopg.connect(host=host, dbname="evidence", user=os.environ.get("IIS_EVIDENCE_DB_USER", "evidence"),
                             password=os.environ.get("IIS_EVIDENCE_DB_PASSWORD", ""), connect_timeout=3) as conn:
            cols = list(rec)
            vals = [json.dumps(rec[c]) if c == "rails_fired" else rec[c] for c in cols]
            conn.execute("INSERT INTO audit_records (%s) VALUES (%s)" % (", ".join(cols), ", ".join(["%s"] * len(cols))), vals)
    except Exception as exc:  # the call is already answered; say that the record was not stored
        print("EVIDENCE_WRITE_FAILED %s" % exc, flush=True)


def message_text(messages):
    out = []
    for m in messages or []:
        c = m.get("content")
        if isinstance(c, str):
            out.append(c)
        elif isinstance(c, list):
            out.extend(p.get("text", "") for p in c if isinstance(p, dict))
        for tc in m.get("tool_calls", []) or []:
            out.append(json.dumps((tc.get("function") or {}).get("arguments", "")))
    return "\n".join(out)


def answer_text(data):
    return "\n".join((ch.get("message") or {}).get("content") or "" for ch in (data.get("choices") or []))


async def rails(direction, text, context=""):
    """Ask the guardrails service. Returns its answer, or None when it could not be asked (the caller must refuse)."""
    if not GUARDRAILS_URL:
        return {"decision": "allow", "rails_fired": []}
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.post(GUARDRAILS_URL.rstrip("/") + "/check", json={"direction": direction, "text": text, "context": context})
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError):
        return None


def over_quota(name, a):
    q = a.get("quotas", {})
    now = time.time()
    w = _minute[name]
    while w and w[0] < now - 60:
        w.popleft()
    if q.get("requests_per_minute") and len(w) >= q["requests_per_minute"]:
        return "requests_per_minute"
    d = _day[name]
    if d[0] != int(now // 86400):
        d[0], d[1] = int(now // 86400), 0
    if q.get("tokens_per_day") and d[1] >= q["tokens_per_day"]:
        return "tokens_per_day"
    w.append(now)
    return None


def refuse(code, message, status, rec, **extra):
    rec.update(decision="block:" + code, destination="none", tokens=0)
    evidence(rec)
    return JSONResponse({"error": {"code": code, "message": message, **extra}}, status_code=status)


async def hold_for_review(text, app_name, feature, klass, rails_fired):
    """Put a flagged prompt in the review queue. Returns the item id, or None when it could not be queued."""
    if not INTAKE_URL:
        return None
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.post(INTAKE_URL.rstrip("/") + "/hold", json={"text": text, "app": app_name, "feature": feature,
                                                                       "data_class": klass, "rails_fired": rails_fired})
        r.raise_for_status()
        return r.json().get("item_id")
    except (httpx.HTTPError, ValueError):
        return None


@app.get("/healthz")
def healthz():
    return {"ok": True}


def settings_for(destination):
    """How to call a destination the router chose: its URL, key, model, TLS check, timeout and the settings to drop. None when it is not connected."""
    if destination == PROVIDER_DESTINATION and PROVIDER_KEY:
        return {"url": PROVIDER_URL, "key": PROVIDER_KEY, "model": PROVIDER_MODEL, "verify": PROVIDER_VERIFY_TLS,
                "drop": DROP_PARAMS, "timeout": 120, "max_tokens": 2048}
    if destination == LOCAL_DESTINATION and LOCAL_URL and LOCAL_KEY:
        # A CPU model is slow: a longer wait and shorter answers by default.
        return {"url": LOCAL_URL, "key": LOCAL_KEY, "model": LOCAL_MODEL, "verify": LOCAL_VERIFY_TLS,
                "drop": [], "timeout": 300, "max_tokens": 512}
    return None


@app.get("/v1/models")
def models():
    return {"object": "list", "data": [{"id": "iis-managed", "object": "model"}]}


@app.post("/v1/chat/completions")
async def chat(request: Request):
    t0 = time.time()
    body = await request.json()
    h = request.headers
    ns = await caller_namespace(request)
    name = ns[len("iis-app-"):] if ns.startswith("iis-app-") else (h.get("x-iis-app", "") if TRUST_HEADERS else "")
    rec = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "caller": name or ns or "unknown",
           "role": "app", "data_class": h.get("x-iis-data-class", "unspecified"), "rails_fired": [],
           "decision": "", "destination": "", "tokens": 0, "latency_ms": 0}
    person = h.get("x-iis-user-token", "")  # an app may pass the signed-in person's token so the person's role applies too
    if person:
        try:
            who, roles = verify_person(person)
        except Exception:
            return refuse("user_token_invalid", "The signed-in person's token could not be verified, so the call was not sent.", 401, rec)
        rec["caller"], rec["role"] = who, ",".join(sorted(roles)) or "none"
        if not roles_may_use_models(roles):
            rec["latency_ms"] = int((time.time() - t0) * 1000)
            return refuse("role_cannot_use_models", "Your role does not allow model use.", 403, rec)
    routed = await ask_router(name, h.get("x-iis-feature", ""), h.get("x-iis-capability", "chat"), h.get("x-iis-data-class", ""))
    if routed is None:
        rec["latency_ms"] = int((time.time() - t0) * 1000)
        return refuse("router_unavailable", "The router could not be reached, so the call was not sent.", 503, rec)
    if not routed.get("allowed"):
        rec["latency_ms"] = int((time.time() - t0) * 1000)
        return refuse(routed.get("code", "no_destination"), routed.get("message", "The router refused the call."), 403, rec)
    destination, klass, feature, a = routed["destination"], routed["data_class"], {"name": routed["feature"]}, {"quotas": routed.get("quotas", {})}
    rec["data_class"] = klass
    limited = over_quota(name, a)
    if limited:
        rec["latency_ms"] = int((time.time() - t0) * 1000)
        return refuse("quota_" + limited, "The app is over its %s quota." % limited, 429, rec)
    dest = settings_for(destination)
    if dest is None:
        rec["latency_ms"] = int((time.time() - t0) * 1000)
        return refuse("destination_unavailable", "Destination %s is not connected on this gateway." % destination, 503, rec)

    prompt = message_text(body.get("messages"))
    inb = await rails("inbound", prompt)
    if inb is None:
        rec["latency_ms"] = int((time.time() - t0) * 1000)
        return refuse("guardrails_unavailable", "The guardrails could not be reached, so the call was not sent.", 503, rec)
    rec["rails_fired"] = list(inb["rails_fired"])
    if inb["decision"] == "block":
        rec["latency_ms"] = int((time.time() - t0) * 1000)
        return refuse("guardrail_blocked", "The prompt was blocked by a guardrail.", 403, rec)
    if inb["decision"] == "flag_for_review":
        rec["latency_ms"] = int((time.time() - t0) * 1000)
        item = await hold_for_review(prompt, name, feature["name"] if feature else "", klass, rec["rails_fired"])
        rec["latency_ms"] = int((time.time() - t0) * 1000)
        if not item and INTAKE_URL:
            return refuse("review_unavailable", "The prompt needs a review but could not be queued, so it was not sent.", 503, rec)
        return refuse("held_for_review", "The prompt was held for review and has not been sent.", 409, rec,
                      **({"review_item": item} if item else {}))

    body["model"] = dest["model"]  # apps do not choose models
    for param in dest["drop"]:  # the gateway owns how the model is called
        body.pop(param, None)
    if not body.get("max_tokens"):
        body["max_tokens"] = dest["max_tokens"]
    rec["destination"] = destination
    headers = {"Authorization": "Bearer " + dest["key"], "Content-Type": "application/json"}
    url = dest["url"].rstrip("/") + "/chat/completions"

    def done(tokens, decision="allow"):
        rec.update(decision=decision, tokens=tokens, latency_ms=int((time.time() - t0) * 1000))
        _day[name][1] += tokens
        evidence(rec)

    if body.get("stream"):
        async def gen():
            # Words are sent as they arrive, but only after a guardrail check that covered them and STREAM_LOOKAHEAD more characters
            # (so a value split across two chunks is still seen). The whole answer so far is checked every STREAM_WINDOW characters
            # and once more at the end. A violation ends the stream with an error; text already sent was checked when it was sent.
            pending, text, state = [], [], {"tokens": 0, "total": 0, "checked": 0, "finished": False}

            def finish(decision):
                state["finished"] = True
                done(state["tokens"], decision)

            def release(upto):
                out = []
                while pending and pending[0][1] <= upto:
                    out.append(pending.pop(0)[0] + "\n")
                return out

            async def check():
                """Check the answer so far. Returns the error event to send when it must stop, else None."""
                out = await rails("outbound", "".join(text), prompt)
                if out is None:
                    finish("block:guardrails_unavailable")
                    return 'data: {"error": {"code": "guardrails_unavailable"}}\n\ndata: [DONE]\n\n'
                rec["rails_fired"] = rec["rails_fired"] + [f for f in out["rails_fired"] if f not in rec["rails_fired"]]
                if out["decision"] in ("block", "flag_for_review"):
                    finish("block:guardrail_blocked_output")
                    return ('data: {"error": {"code": "guardrail_blocked_output", "message": "The answer was blocked by a guardrail."}}'
                            "\n\ndata: [DONE]\n\n")
                state["checked"] = state["total"]
                return None

            try:
                async with httpx.AsyncClient(timeout=dest["timeout"], verify=dest["verify"]) as c:
                    async with c.stream("POST", url, json=body, headers=headers) as r:
                        if r.status_code >= 400:
                            lines = [line async for line in r.aiter_lines()]
                            print("PROVIDER_ERROR error:%d %s fields=%s" % (r.status_code, " ".join(lines)[:400], sorted(body)), flush=True)
                            finish("error:%d" % r.status_code)
                            for line in lines:
                                yield line + "\n"
                            return
                        async for line in r.aiter_lines():
                            if line.startswith("data:") and line[5:].strip() not in ("", "[DONE]"):
                                try:
                                    j = json.loads(line[5:])
                                except ValueError:
                                    j = {}
                                for ch in j.get("choices") or []:
                                    piece = (ch.get("delta") or {}).get("content") or ""
                                    text.append(piece)
                                    state["total"] += len(piece)
                                state["tokens"] = (j.get("usage") or {}).get("total_tokens", state["tokens"])
                            pending.append([line, state["total"]])
                            if state["total"] - state["checked"] >= STREAM_WINDOW:
                                stop = await check()
                                if stop:
                                    yield stop
                                    return
                                for out_line in release(state["checked"] - STREAM_LOOKAHEAD):
                                    yield out_line
                if state["total"] > state["checked"]:
                    stop = await check()
                    if stop:
                        yield stop
                        return
                finish("allow")
                for out_line in release(state["total"]):
                    yield out_line
            except httpx.HTTPError as exc:
                finish("error:" + type(exc).__name__)
                yield 'data: {"error": {"code": "provider_unreachable"}}\n\ndata: [DONE]\n\n'
            finally:
                if not state["finished"]:  # the caller went away before the answer was complete
                    finish("aborted")
        return StreamingResponse(gen(), media_type="text/event-stream")

    try:
        async with httpx.AsyncClient(timeout=dest["timeout"], verify=dest["verify"]) as c:
            r = await c.post(url, json=body, headers=headers)
    except httpx.HTTPError as exc:
        done(0, "error:" + type(exc).__name__)
        return JSONResponse({"error": {"code": "provider_unreachable", "message": "The provider could not be reached."}}, status_code=502)
    try:
        data = r.json()
    except ValueError:
        data = {"error": {"code": "bad_provider_reply"}}
    tokens = (data.get("usage") or {}).get("total_tokens", 0)
    if r.status_code >= 400:
        # Say why the provider refused (its message, and which request fields were sent, never the prompt text).
        print("PROVIDER_ERROR %d %s fields=%s" % (r.status_code, json.dumps(data)[:400], sorted(body)), flush=True)
        done(tokens, "error:%d" % r.status_code)
        return JSONResponse(data, status_code=r.status_code)
    out = await rails("outbound", answer_text(data), prompt)
    if out is None:
        done(tokens, "block:guardrails_unavailable")
        return JSONResponse({"error": {"code": "guardrails_unavailable", "message": "The answer could not be checked, so it was not returned."}}, status_code=503)
    rec["rails_fired"] = rec["rails_fired"] + out["rails_fired"]
    if out["decision"] in ("block", "flag_for_review"):
        done(tokens, "block:guardrail_blocked_output")
        return JSONResponse({"error": {"code": "guardrail_blocked_output", "message": "The answer was blocked by a guardrail."}}, status_code=403)
    done(tokens)
    return JSONResponse(data, status_code=r.status_code)
