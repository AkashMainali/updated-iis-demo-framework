"""Offline tests: run with  pytest -q  in this folder. Reads the real policy files and the Amboy manifest."""
import importlib.util
import os
import tempfile

import yaml
from fastapi.testclient import TestClient

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
APPS = tempfile.mkdtemp()
with open(os.path.join(ROOT, "demos/amboy/demo.yml")) as fh:
    amboy = yaml.safe_load(fh)["app"]
for n, extra in (("amboy", {}), ("off", {"enabled": False})):
    with open(os.path.join(APPS, n + ".yml"), "w") as fh:
        yaml.safe_dump({"app": {**amboy, "name": n, **extra}}, fh)
os.environ.update(IIS_POLICY_PATH=os.path.join(ROOT, "platform/policy"), IIS_APPS_PATH=APPS)
spec = importlib.util.spec_from_file_location("router_app", os.path.join(os.path.dirname(__file__), "app.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
C = TestClient(mod.app)


def route(**body):
    return C.post("/route", json={"app": "amboy", **body})


def test_a_declared_call_gets_its_destination_and_quotas():
    r = route(capability="chat")
    assert r.status_code == 200
    j = r.json()
    assert j["destination"] == "external-frontier" and j["data_class"] == "tokenized" and j["feature"] == "ai_insights"
    assert j["quotas"]["requests_per_minute"]


def test_an_undeclared_data_class_is_refused():
    r = route(capability="chat", data_class="restricted")
    assert r.status_code == 403 and r.json()["code"] == "call_not_declared"


def test_unknown_disabled_and_unnamed_features_are_refused():
    assert route(app="nobody").json()["code"] == "unknown_app"
    assert route(app="off").json()["code"] == "app_disabled"
    assert route(feature="model_training").json()["code"] == "feature_disabled"
    assert route(feature="no_such_feature").json()["code"] == "feature_not_declared"
    assert route(capability="video").json()["code"] == "call_not_declared"


def test_moving_a_class_is_a_policy_change_only(monkeypatch):
    pol = mod.load_policy()
    for r in pol["routing_rules"]:
        if r["data_class"] == "tokenized":
            r["destinations"] = ["local-video"]  # a disabled destination
    monkeypatch.setattr(mod, "load_policy", lambda: pol)
    r = route(capability="chat")
    assert r.status_code == 403 and r.json()["code"] == "no_destination"


def test_rules_are_published_from_the_policy():
    j = C.get("/rules").json()
    assert j["strategy"] == "rules" and any(d["name"] == "external-frontier" for d in j["destinations"])
