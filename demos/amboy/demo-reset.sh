#!/usr/bin/env bash
# =============================================================================
#  Amboy NPI-Safe demo — DEMO RESET (between demo run-throughs)
#
#  Ported from amboy-aws (sankat447/company-demos) to the IIS platform: namespace
#  iis-app-amboy, in-cluster MinIO and Postgres (SQL runs via psycopg INSIDE the
#  deid-gateway pod). There is no KServe model or Data Science Pipeline here yet,
#  so those two steps of the original are left out.
#
#  Resets to a fresh start WITHOUT tearing anything down:
#    - ACCOUNT rules + run marker cleared
#    - uploaded artifacts + indexed comparisons purged (rows, chunks, S3 objects)
#
#  Run between demos:  ./demo-reset.sh        (or -y to skip the prompt)
# =============================================================================
set -uo pipefail
NS=${AMBOY_NS:-iis-app-amboy}
GREEN='\033[0;32m'; CYAN='\033[0;36m'; RED='\033[0;31m'; BOLD='\033[1m'; RESET='\033[0m'
info(){ echo -e "  ${CYAN}-${RESET} $*"; }
ok(){   echo -e "  ${GREEN}OK${RESET} $*"; }
err(){  echo -e "  ${RED}x${RESET} $*" >&2; exit 1; }

command -v oc >/dev/null 2>&1 || err "oc not on PATH"
oc whoami >/dev/null 2>&1 || err "not authenticated (check KUBECONFIG)"

if [ "${1:-}" != "-y" ]; then
  echo -e "${BOLD}Reset the Amboy demo to a fresh start on $(oc whoami --show-server)?${RESET}"
  echo "  (clears rules, uploads and comparisons; keeps the seeded reports and the platform)"
  read -r -p "Type 'reset-amboy' to confirm: " c
  [ "$c" = "reset-amboy" ] || err "aborted"
fi

DPOD=$(oc -n "$NS" get pod -l app=amboy-deid-gateway --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}')
[ -n "$DPOD" ] || err "demo pods not found (is it deployed?)"

# 2) S3 sweep: head artifacts, ACCOUNT rules, run marker, question markers, uploads
info "clearing S3 (heads, rules, markers, uploaded artifacts)…"
oc -n "$NS" exec -i "$DPOD" -- python - <<'PY' || true
import json
from app.common import config, objstore
c = objstore.client(); B = config.S3_BUCKET_DEID
def dels(prefix, pred):
    for o in c.list_objects_v2(Bucket=B, Prefix=prefix).get("Contents", []):
        if pred(o["Key"]):
            c.delete_object(Bucket=B, Key=o["Key"])
dels("models/", lambda k: k.endswith(".pt") and not k.startswith("models/base/"))
dels("models/", lambda k: k == "models/active_run.txt")
dels("comparisons/", lambda k: True)        # per-comparison LLM question markers
dels("artifacts/", lambda k: True)           # de-identified uploaded artifacts
c.put_object(Bucket=B, Key="models/account_patterns.json", Body=json.dumps([]).encode())
print("s3 swept")
PY

# 3) Postgres sweep via psycopg in-pod
info "clearing Postgres (versions, comparisons, uploaded chunks, artifacts)…"
oc -n "$NS" exec -i "$DPOD" -- python - <<'PY' || true
from app.common import db
with db.connect() as conn:
    cur = conn.cursor()
    cur.execute("DELETE FROM amboy.model_versions WHERE name='npi-tagger'")
    cur.execute("DELETE FROM amboy.comparison_metrics")
    cur.execute("DELETE FROM amboy.comparisons")
    cur.execute("DELETE FROM amboy.chunks WHERE report_id LIKE '%::%'")
    cur.execute("DELETE FROM amboy.artifacts")
print("postgres swept")
PY

ok "Amboy demo reset — no uploads or comparisons; seeded reports kept."
echo -e "  Demo flow: Intake -> Compare & Vectorize -> AI Insights."
