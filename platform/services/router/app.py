"""router: the routing layer. It decides where a model call may go, by rule.

  POST /route   {app, feature, capability, data_class}  ->  the destination, or the reason the call is refused
  GET  /rules   the destinations and the rule for each data class, as the policy files define them

The rules are read from /etc/iis-policy (routing.yml, data-classes.yml) and the app manifests from /etc/iis-apps. Nothing
is copied into code, so moving a class of traffic to another destination is a change to routing.yml and nothing else.
The router never sees a prompt or an answer: only which app, which feature, which capability and which data class.
"""
import os

import yaml
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel

POLICY_PATH = os.environ.get("IIS_POLICY_PATH", "/etc/iis-policy")
APPS_PATH = os.environ.get("IIS_APPS_PATH", "/etc/iis-apps")

app = FastAPI(title="router")


def _read_yaml(path):
    with open(path) as fh:
        return yaml.safe_load(fh) or {}


def load_policy():
    pol = {}
    for name in sorted(os.listdir(POLICY_PATH)):
        if name.endswith((".yml", ".yaml")):
            pol.update(_read_yaml(os.path.join(POLICY_PATH, name)))
    return pol


def load_apps():
    apps = {}
    if os.path.isdir(APPS_PATH):
        for name in sorted(os.listdir(APPS_PATH)):
            if name.endswith(".yml"):
                a = _read_yaml(os.path.join(APPS_PATH, name)).get("app")
                if a:
                    apps[a["name"]] = a
    return apps


def pick_feature(a, wanted):
    """The feature for a call. Without a name, an app with exactly one model-calling feature gets that one."""
    feats = [f for f in a.get("features", []) if f.get("model_calls")]
    if wanted:
        return next((f for f in a.get("features", []) if f["name"] == wanted), None)
    return feats[0] if len(feats) == 1 else None


def decide(pol, a, feature, capability, klass):
    """Return (None, (destination, data_class)) when allowed, or (code, message) when refused."""
    if not a:
        return "unknown_app", "The caller is not a registered app."
    if not a.get("enabled"):
        return "app_disabled", "The app is disabled in its manifest."
    if not feature:
        return "feature_not_declared", "Say which feature is calling (X-IIS-Feature), or declare exactly one model-calling feature."
    if not feature.get("enabled"):
        return "feature_disabled", "The feature is disabled in the manifest."
    calls = [c for c in feature.get("model_calls", []) if c["capability"] == capability]
    if klass:
        calls = [c for c in calls if klass in c["data_classes"]]
    if not calls:
        return "call_not_declared", "The feature does not declare a %s call for this data class." % capability
    order = [c["name"] for c in pol.get("data_classes", [])]
    if not klass:  # no data class given: use the most sensitive class the call is allowed to carry
        klass = max(calls[0]["data_classes"], key=lambda c: order.index(c) if c in order else 0)
    rules = {r["data_class"]: r["destinations"] for r in pol.get("routing_rules", [])}
    for d in pol.get("routing_destinations", []):
        if d["enabled"] and d["name"] in rules.get(klass, []) and capability in d["capabilities"]:
            return None, (d["name"], klass)
    return "no_destination", "No enabled destination may serve %s for %s data (policy/routing.yml)." % (capability, klass)


class Route(BaseModel):
    app: str
    feature: str = ""
    capability: str = "chat"
    data_class: str = ""


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.post("/route")
def route(r: Route):
    pol = load_policy()
    a = load_apps().get(r.app)
    feature = pick_feature(a, r.feature) if a else None
    code, info = decide(pol, a, feature, r.capability, r.data_class)
    if code:
        return JSONResponse({"allowed": False, "code": code, "message": info}, status_code=403)
    destination, klass = info
    return {"allowed": True, "destination": destination, "data_class": klass, "feature": feature["name"],
            "quotas": a.get("quotas", {})}


@app.get("/rules")
def rules():
    pol = load_policy()
    return {"strategy": pol.get("routing_strategy"), "default": pol.get("routing_default_destination"),
            "destinations": [{k: d[k] for k in ("name", "location", "enabled", "capabilities")} for d in pol.get("routing_destinations", [])],
            "rules": pol.get("routing_rules", [])}
