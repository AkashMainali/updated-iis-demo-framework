#!/usr/bin/env bash
# Runs one analysis and shows the model's summary, plus the text around every figure the grounding guard flagged.
# Usage: PATH=$(dirname $OC):$PATH bash demos/amboy/tests/probe-analyze.sh
set -euo pipefail
NS=${AMBOY_NS:-iis-app-amboy}
POD="$(oc -n "$NS" get pod -l app=amboy-deid-gateway --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}')"
oc -n "$NS" exec -i "$POD" -- python - <<'PY'
import httpx, re
from app.common import config
r = httpx.post(config.COMPARE_AGENT_URL + "/analyze", json={"report_id_a": "AMB-FY2024", "report_id_b": "AMB-FY2025",
               "year_a": 2024, "year_b": 2025}, timeout=600).json()
print("mode:", r["mode"], "grounded:", r["grounding"]["grounded"], "score:", r["grounding"].get("grounding_score"))
print("\n--- SUMMARY ---\n" + r["draft_summary"])
print("\n--- CONTEXT OF FLAGGED FIGURES ---")
text = r["draft_summary"]
for n in r["grounding"]["ungrounded"]:
    for m in re.finditer(re.escape(str(n)), text):
        print(f"{n}: ...{text[max(0, m.start()-70):m.end()+30]!r}")
        break
print("\n--- METRIC ROWS (verified) ---")
for t in r["tool_outputs"]:
    for row in t.get("comparison", []):
        print({k: row[k] for k in row})
PY
