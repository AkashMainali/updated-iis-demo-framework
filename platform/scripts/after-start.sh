#!/usr/bin/env bash
# Use this when the cluster's instances are already running but the cluster is not usable (apps do not load, `oc logs`
# fails with "tls: internal error"). It runs the same recovery that power.yml runs on start: approve the node
# certificate requests that are legitimate, then wait until the cluster has settled. Safe to run on a healthy cluster.
#   cd platform; export AWS_PROFILE=akash AWS_REGION=us-east-2; bash scripts/after-start.sh
set -euo pipefail
cd "$(dirname "$0")/.."
exec ansible-playbook playbooks/power.yml -e power_state=running
