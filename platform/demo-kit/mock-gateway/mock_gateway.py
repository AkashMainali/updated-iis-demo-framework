"""A stand-in for the user gateway, for working on a demo on your own machine with no cluster.

It reads the same files the real platform uses (demos/*/demo.yml and platform/policy/*.yml) and applies the same rules to each
call: the app and feature must be in the manifest, the capability and data class must be declared for that
feature, and some enabled destination that may see that data class must offer the capability. It answers with a
canned reply and prints a line for each call, like the evidence record the real gateway would write.

  python3 mock_gateway.py --policy-dir platform/policy --demos-dir demos --port 8099
Needs PyYAML (pip install pyyaml).
"""
import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

import yaml


def load(policy_dir, demos_dir):
    pol = {}
    for name in ("data-classes", "routing", "access"):
        with open(os.path.join(policy_dir, name + ".yml")) as fh:
            pol.update(yaml.safe_load(fh))
    apps = {}
    for folder in sorted(os.listdir(demos_dir)):
        path = os.path.join(demos_dir, folder, "demo.yml")
        if not folder.startswith("_") and os.path.isfile(path):
            with open(path) as fh:
                a = yaml.safe_load(fh)["app"]
            apps[a["name"]] = a
    return pol, apps


def decide(pol, apps, app, feature, capability, klass):
    """Return (None, destination) when allowed, or (code, message) when refused."""
    a = apps.get(app)
    if not a:
        return "unknown_app", "App '%s' has no manifest in demos/. Create one with: ./iis new %s" % (app, app)
    if not a.get("enabled"):
        return "app_disabled", "App '%s' has enabled: false in its manifest." % app
    f = next((x for x in a.get("features", []) if x["name"] == feature), None)
    if not f:
        return "feature_not_declared", "Feature '%s' is not in demos/%s/demo.yml. Add it under features." % (feature, app)
    if not f.get("enabled"):
        return "feature_disabled", "Feature '%s' has enabled: false in demos/%s/demo.yml." % (feature, app)
    call = next((c for c in f.get("model_calls", []) if c["capability"] == capability and klass in c["data_classes"]), None)
    if not call:
        return "call_not_declared", (
            "Feature '%s' does not declare a %s call for %s data. Add it to model_calls in demos/%s/demo.yml."
            % (feature, capability, klass, app))
    rules = {r["data_class"]: r["destinations"] for r in pol["routing_rules"]}
    for d in pol["routing_destinations"]:
        if d["enabled"] and d["name"] in rules.get(klass, []) and capability in d["capabilities"]:
            return None, d["name"]
    return "no_destination", (
        "No enabled destination may serve %s for %s data (policy/routing.yml). That data may need a local model."
        % (capability, klass))


def make_handler(pol, apps):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, status, obj):
            data = json.dumps(obj).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            h = self.headers
            app, feature = h.get("X-IIS-App", ""), h.get("X-IIS-Feature", "")
            cap, klass = h.get("X-IIS-Capability", "chat"), h.get("X-IIS-Data-Class", "")
            code, info = decide(pol, apps, app, feature, cap, klass)
            record = {"app": app, "feature": feature, "capability": cap, "data_class": klass,
                      "decision": "allow" if code is None else "block:" + code, "destination": info if code is None else None}
            print("EVIDENCE " + json.dumps(record), flush=True)
            if code:
                return self._json(403, {"error": {"code": code, "message": info}})
            prompt = (body.get("messages") or [{}])[-1].get("content", "")
            self._json(200, {"choices": [{"message": {"role": "assistant",
                "content": "[mock answer via %s] You asked: %s" % (info, prompt)}}]})

    return H


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--policy-dir", required=True)
    ap.add_argument("--demos-dir", required=True)
    ap.add_argument("--port", type=int, default=8099)
    args = ap.parse_args()
    pol, apps = load(args.policy_dir, args.demos_dir)
    print("Mock gateway on port %d, apps: %s" % (args.port, ", ".join(apps)), flush=True)
    HTTPServer(("127.0.0.1", args.port), make_handler(pol, apps)).serve_forever()
