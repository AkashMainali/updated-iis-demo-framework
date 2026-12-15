#!/usr/bin/env bash
# Read-only: why the pipeline upload job cannot reach the pipeline server. Run it from anywhere: bash scripts/dsp-diagnose.sh
root="$(cd "$(dirname "$0")/.." && pwd)"
OC="${OC:-$root/.work/bin/stable-5.0/oc}"
export KUBECONFIG="${KUBECONFIG:-$root/.work/iis-demo/auth/kubeconfig}"
NS=iis-app-amboy-ci
echo "== services"; $OC -n $NS get svc | grep -i "ds-pipeline\|dsp"
echo "== api server containers"; $OC -n $NS get deploy ds-pipeline-amboy-dsp -o jsonpath='{range .spec.template.spec.containers[*]}{.name}{" "}{.image}{"\n"}{end}'
echo "== upload job log (first lines)"; $OC -n $NS logs job/amboy-pipeline-upload 2>&1 | grep -v "^ " | head -25
echo "== api server log"; $OC -n $NS logs deploy/ds-pipeline-amboy-dsp -c ds-pipeline-api-server --tail=15 2>&1
echo "== proxy log"; $OC -n $NS logs deploy/ds-pipeline-amboy-dsp -c oauth-proxy --tail=10 2>&1 || true
$OC -n $NS logs deploy/ds-pipeline-amboy-dsp -c kube-rbac-proxy --tail=10 2>&1 || true
echo "== dspa status"; $OC -n $NS get dspa amboy-dsp -o jsonpath='{range .status.conditions[*]}{.type}={.status} {.message}{"\n"}{end}'
