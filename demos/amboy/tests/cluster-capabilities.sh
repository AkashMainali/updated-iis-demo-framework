#!/usr/bin/env bash
# Read-only. Prints what this cluster can run for the AWS-demo parts: KServe, Data Science Pipelines,
# OpenShift Pipelines (Tekton), Grafana, storage and spare capacity. Changes nothing.
# Run with oc on PATH and KUBECONFIG set:  bash demos/amboy/tests/cluster-capabilities.sh
set -u
h() { printf '\n== %s ==\n' "$1"; }
h "Installed operators (name, version, phase)"
oc get csv -A --no-headers -o custom-columns=NS:.metadata.namespace,NAME:.metadata.name,PHASE:.status.phase 2>&1 | sort -u -k2 | head -40
h "DataScienceCluster components"
oc get datasciencecluster -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{range .spec.components.*}{end}{end}' 2>&1 | head -3
oc get datasciencecluster -o json 2>/dev/null | python3 -c '
import json,sys
d=json.load(sys.stdin)["items"][0]
for k,v in d["spec"]["components"].items(): print(f"  {k}: {v.get(\"managementState\")}")
print("  phase:", d.get("status",{}).get("phase"))' 2>&1
h "APIs present (1 = yes)"
for c in inferenceservices.serving.kserve.io datasciencepipelinesapplications.datasciencepipelinesapplications.opendatahub.io pipelines.tekton.dev grafanas.grafana.integreatly.org grafanadashboards.grafana.integreatly.org servicemonitors.monitoring.coreos.com; do
  printf '  %-90s %s\n' "$c" "$(oc get crd "$c" >/dev/null 2>&1 && echo 1 || echo 0)"; done
h "Operators the catalogue offers (names)"
oc get packagemanifests -n openshift-marketplace --no-headers 2>/dev/null | awk '{print $1}' | grep -i -E "pipelines|grafana|vault|openshift-gitops|rhbk|rhsso|keycloak|kueue|serverless|servicemesh" | sort -u
h "Storage classes"
oc get storageclass --no-headers 2>&1
h "Nodes: allocatable CPU and memory, and what is requested"
oc get nodes -o custom-columns=NAME:.metadata.name,CPU:.status.allocatable.cpu,MEM:.status.allocatable.memory --no-headers 2>&1
oc adm top nodes 2>&1 | head -6
h "User workload monitoring"
oc -n openshift-user-workload-monitoring get pods --no-headers 2>&1 | head -4
h "Amboy namespace pods"
oc -n iis-app-amboy get pods --no-headers 2>&1 | awk '{print $1, $2, $3}'
h "Vault in the Amboy namespace"
oc -n iis-app-amboy get deploy amboy-vault -o jsonpath='{.spec.template.spec.containers[0].image}{" "}{.spec.template.spec.containers[0].args}{"\n"}' 2>&1
h "Done"
