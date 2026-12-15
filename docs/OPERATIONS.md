# Operating the demo cluster

Everything here runs from the `platform/` folder on your Mac.

```bash
cd platform
export AWS_PROFILE=akash AWS_REGION=us-east-2
```

## Start the cluster

```bash
ansible-playbook playbooks/power.yml -e power_state=running
ansible-playbook playbooks/status.yml
```

`power.yml` starts the three instances and then waits until the cluster is usable. That wait is part of the job, not an
extra: see "Why starting takes more than powering on". Expect 10 to 30 minutes. It is safe to run again at any time.

Then open `https://amboy.apps.iis-demo.iisdemolab.click` in a private window. The certificate is self-signed, so the
browser warns for both the Amboy address and `keycloak.apps.iis-demo.iisdemolab.click`; accept both once.
Vault keeps its data on a volume and unseals itself, so the demo data survives a restart and nothing needs resetting.

## Stop the cluster

```bash
ansible-playbook playbooks/power.yml -e power_state=stopped
```

This stops compute billing. The disks still cost a little. A cluster younger than 25 hours is not stopped (pass
`-e power_force=true` to override): its certificates rotate for the first time about a day after install.

## Why starting takes more than powering on

A stopped cluster comes back with its nodes asking for new certificates:

1. Each node's kubelet asks the node bootstrapper for a client certificate (`kube-apiserver-client-kubelet`).
2. Once that is approved, it asks for a serving certificate (`kubelet-serving`).

On this cluster nothing approves those requests, so they sit in `Pending`. Until they are approved, the API server cannot
talk to the nodes: `oc logs` and `oc exec` fail with `tls: internal error`, the router pods never become healthy, the load
balancer marks every node `OutOfService`, and every app address drops the connection. The cluster looks healthy
(`oc get nodes` says `Ready`, pods say `Running`) while being unreachable.

The role `ocp_node_certs` (called by `power.yml` on start) fixes this on every start:

- It waits for the API to answer.
- It approves a pending request only if its signer is `kube-apiserver-client-kubelet` or `kubelet-serving` and it comes from
  the node bootstrapper or from `system:node:<name>` where `<name>` is a node that exists. Anything else is listed and left
  alone for you to judge, and the run then fails at the end (after the wait) so that you notice.
- It repeats until two things hold for three clean rounds in a row: nothing is pending, and every node is `Ready` and every
  cluster component is `Available=True, Progressing=False, Degraded=False`. The second request kind only appears after the
  first is approved, and the API server then rolls out a new revision, so one clean look is not enough.
- If the cluster has not settled after about 35 minutes it stops with the list of what is not ready.
- On a cluster that is already healthy it finds nothing to do and returns in seconds, so it is idempotent.

Does it happen every time? Not necessarily, because it depends on how long the nodes were off and where their certificates
were in their rotation. The role handles both cases, so you do not need to know which one you are in.

## If something is wrong anyway

Run `bash scripts/after-start.sh`: it repeats the recovery above on a cluster whose instances are already running.

| What you see | Meaning | What to do |
|---|---|---|
| Apps do not load, `curl` prints `000`, the connection closes during the TLS handshake | The load balancer has no healthy node | `aws elb describe-instance-health --load-balancer-name <name>`, then the recovery above |
| `oc logs` or `oc exec` fails with `tls: internal error` | Node serving certificate not approved yet | `bash scripts/after-start.sh` |
| `oc logs` fails with `x509: certificate signed by unknown authority` | Certificates approved, API server still rolling out trust | Wait a few minutes |
| `oc get csr` shows requests not from the bootstrapper or a node | Not ours to approve | Look at who asked before approving |
| `oc get co` lists components that are not available right after a start | The cluster is still settling | Wait; the role waits for this |
| `oc debug node/...` hangs | Same cause as `tls: internal error` | Same fix |
| `power.yml` fails at "Find the cluster instances" | Wrong AWS profile or region | `export AWS_PROFILE=akash AWS_REGION=us-east-2` |

To look by hand: `oc get csr`, `oc get co`, `oc get nodes`.

## Pipelines, dashboard and the training pipeline (Amboy)

`app-add.yml -e app=amboy` also builds the namespace `iis-app-amboy-ci`: OpenShift Pipelines, the Data Science Pipelines
server `amboy-dsp`, its object store, Grafana and the upload of the `amboy-npi-tagger` pipeline. See `demos/amboy/README.md`
for what is where. A first run takes about 5 to 8 minutes; a run on an existing install about 1 minute.

Things learned the hard way, all handled in the code now:

| Problem | Cause | Where it is handled |
|---|---|---|
| Upload job fails with 403 `subresource=api` | The pipeline server's proxy checks the caller's rights on `datasciencepipelinesapplications/api`, with the verb that matches the HTTP method | `demos/amboy/ci/rbac.yaml` |
| Pipeline tasks cannot find the database, store or model | Task pods run in `iis-app-amboy-ci`, not in the app namespace | secret `amboy-train-env`, generated by `app-add`, read by every task (`AMBOY_TRAIN_ENV_SECRET`) |
| Task cannot patch the model service | The runner account had no rights in the app namespace | Role `amboy-model-scaler` in `ci/rbac.yaml` |
| The training run's `register` step cannot reach the object store (`minio.iis-ai-data.svc`) | The pipeline code is baked into the Amboy image, and the upload job compiles the copy inside it. An image built before the code change uploads the old pipeline. | After any change to `demos/amboy/upstream/.../app/`: `app-build.yml -e app=amboy`, restart the app services (run the `amboy-redeploy` pipeline), delete the job `amboy-pipeline-upload`, run `app-add.yml`, then start a new run. |
| A manifest field named `copy` or `keys` fails in Ansible | They name dict methods | the fields are `copy_from` and `map` |
| Setup jobs wait for a server that is still starting | The upload job retries until the pipeline server is up | `backoffLimit: 30`; `app-add` waits for the jobs |
| Reveal fails with `cipher: message authentication failed` in the `amboy-deid-gateway` log | The sealed values were made under an earlier Vault key. Token ids and ciphertexts come from the transit key `amboy-npi-tokenize`, so values created before Vault's storage was replaced cannot be decrypted by the new key. | In Amboy, ingest the reports again (step 1). New values get new tokens and the old chunks are replaced. Do not delete Vault's volume while the database still holds tokens; delete both together (`destroy.yml`). |

To see why the upload job cannot reach the pipeline server: `bash scripts/dsp-diagnose.sh` (read only).
To upload a changed pipeline: rebuild the image first (`app-build.yml -e app=amboy`), then `oc -n iis-app-amboy-ci delete job amboy-pipeline-upload`, then run `app-add.yml` again.
The Grafana password is in secret `grafana-creds` (key `admin-password`); to rotate it, delete the secret, run `app-add.yml`
and restart `amboy-grafana`.

## Data gateway (intake-agent, review-queue, approved-catalog)

On an existing cluster run `45-platform.yml` first (it creates `data-db` and its secret), then `50-services.yml`; `site.yml` does them in this order. If the services stay in `CreateContainerConfigError`, the secret `iis-data-db` is missing: run `45-platform.yml`.

Build and deploy: `ansible-playbook playbooks/50-services.yml` (builds `services/data-gateway`, then deploys the three services, `data-db`, Presidio and the reviewer screen's sign-in client). After a code change run it again; it rebuilds and restarts the services.

| Symptom | Cause | Fix |
|---|---|---|
| Services restart in a loop right after deploy | `data-db` is not ready yet; the services create their tables at start | Wait for `data-db-0` in `iis-data`; they come up on their own |
| The reviewer screen signs in then shows an error | The sign-in client `review-queue` is missing or its redirect address is wrong | Run `50-services.yml` again; it creates and updates the client |
| Reveal fails with a decrypt error | `secrets/data-token.key` was replaced after tokens were made | Restore the key. If it is lost, upload the documents again |
| `intake-agent` finds fewer names than Amboy | Names in running text come from Amboy's trained model, which is not called here | A reviewer decides on every upload; add a rule for a repeating pattern |

**Held prompts.** When a guardrail flags a prompt (personal data, or a policy rule set to `flag_for_review`), the user-gateway does not send it to a model. It places the prompt, with personal values masked, in the review queue (`intake-agent` `/hold`) and answers the app with `409 held_for_review` and the queue item's id. The reviewer sees it as a "Held request" from `app:<name>` and approves or rejects it; approving a held request does not add anything to the catalog, and the prompt is never sent on. If the queue cannot be reached the call is refused with `503 review_unavailable`, never let through. After this change run `50-services.yml` so both the user-gateway and the data services pick it up.

| Symptom | Cause | Fix |
|---|---|---|
| An app gets `review_unavailable` | `intake-agent` is down or not reachable from `iis-gateway` | Check `oc get pods -n iis-data`; the prompt was not sent anywhere |
| A flagged prompt does not appear in the queue | The user-gateway still runs the old image (no `IIS_INTAKE_URL`) | Run `50-services.yml` again and wait for the user-gateway pod to restart |

Before a demo that uses it: `python3 scripts/data-gateway-e2e.py` from `platform/`. It prints PASS/FAIL per check and ends with `DATA GATEWAY GREEN`.

## Router and evidence screens

The user gateway asks the **router** (`router.iis-gateway`) where each call goes, then the guardrails, then the provider.
The **evidence** services read the audit records the gateways write.

| Screen | Address | Who can open it |
|---|---|---|
| Audit | `https://audit.<apps domain>` | auditor (avery) |
| Usage | `https://hr.<apps domain>` | HR (sam), counts only, no prompts or reasons |

Deploy: `ansible-playbook playbooks/service-build.yml`, then `ansible-playbook playbooks/50-services.yml`
(the second run creates the two sign-in clients and the services). Check: `python3 scripts/data-gateway-e2e.py` (section 8).

| Symptom | Cause and fix |
|---|---|
| A call returns `router_unavailable` | The router pod is not running. `oc -n iis-gateway get pods`, then run `50-services.yml` again. |
| A call returns `role_cannot_use_models` or `user_token_invalid` | The app passed a signed-in person's token (`X-IIS-User-Token`) and that person's role has no model use (HR), or the token did not verify. Correct behaviour; sign in as a user who may use models. |
| Audit or usage screen says "This screen is for ..." | Correct: the role cannot open it. Sign in as avery (audit) or sam (usage). |
| Screens show no records | Nothing has been sent in the chosen period. Choose a longer period or make a call from Amboy. |
| Sign-in loops on the screen | The sign-in client is missing. Run `50-services.yml` again. |

## Models: MaaS, the on-cluster model and NeMo

Order on a running cluster: `35-maas.yml`, `36-maas-gateway.yml`, `37-maas-models.yml`, `40-policy.yml`, then `service-build.yml -e service=user-gateway`
and `50-services.yml`. For the local model also `34-cpu-model-node.yml` then `38-local-model.yml`. Check with `python3 scripts/data-gateway-e2e.py`
(sections 10 and 11).

**Cost.** The CPU-model node costs about $0.38 an hour while it exists. Remove it when you are not demonstrating the local model:
`ansible-playbook playbooks/38-local-model.yml -e local_model_state=absent` (the autoscaler removes the node about 10 minutes later), and
set `local-model` to `enabled: false` in `policy/routing.yml`, then `40-policy.yml` and a router restart, so internal and restricted
prompts are refused instead of sent to a model that is not there. Bring it back with `34-cpu-model-node.yml` and `38-local-model.yml`.

**Watch the nodes while the model starts.** In a second terminal run `oc adm top nodes` and `oc get nodes`. The three control-plane
nodes should stay near 20% CPU and under 70% memory. If a control-plane node goes above about 85% memory or `NotReady`, scale the model
down at once: `oc -n iis-models scale deploy/granite-local-kserve --replicas=0`.

| Symptom | Cause | Fix |
|---|---|---|
| `38-local-model.yml` stops with "A node is not Ready" | A node is unhealthy; adding load would make it worse | `oc get nodes`, wait for Ready, run again |
| It stops with "there is no cpu-model node" | `34-cpu-model-node.yml` has not run, or the autoscaler removed the idle node | Run `34-cpu-model-node.yml` |
| The model pod is `Pending` | The node has no room, or the pod cannot reach the tainted node | `oc -n iis-models describe pod ...`; the events say which |
| The model is `Running 0/1` for 5 to 10 minutes | First start: model download, then a compile warm-up on CPU | Wait; follow `oc -n iis-models logs -f <pod> -c main` until `Application startup complete` |
| The service says `RefsInvalid` | Its route names a gateway that does not exist | Fixed in the role; on an old install patch `router.gateway.refs` to `openshift-ingress/maas-default-gateway` |
| A call returns `destination_unavailable` | The gateway has no key for that destination | `38-local-model.yml` (local model) or `37-maas-models.yml` (Claude), then `50-services.yml` |
| A call through MaaS returns 500 `credentials not found` | The provider secret lacks the label `inference.llm-d.ai/ipp-managed: "true"` | Run `37-maas-models.yml` again |
| Internal or restricted prompts are refused | `local-model` is disabled in policy, or the model is down | Enable it in `policy/routing.yml`, `40-policy.yml`, restart the router; check the model |
| The gateway is calling Anthropic directly | `inference_route` is `direct` | Set `maas` and run `50-services.yml` |

**Incident, 15 December 2026.** The first attempt ran a 2B model on the shared nodes with a 20 GiB memory limit. The node it landed on
went `NotReady` and etcd reported a degraded member for about ten minutes; it recovered after the model was stopped, with no data lost. What we
changed: the model has its own tainted node, its memory is capped, the playbook checks that every node is `Ready` before starting, and
the notes above tell you what to watch. Do not reboot a second control-plane node while one is down; that loses quorum.

## Before a demo

```bash
export KUBECONFIG=$PWD/.work/iis-demo/auth/kubeconfig
PATH=$PWD/.work/bin/stable-5.0:$PATH bash ../demos/amboy/tests/e2e.sh
```

The end-to-end check should finish with the live checks passing. To start from a clean state, run
`bash ../demos/amboy/demo-reset.sh` first.

## Screens and fonts

All client-facing screens use one look: Inter for text, Source Serif 4 for headings, JetBrains Mono for sealed values. The fonts ship inside the Amboy web app and the reviewer screen, so nothing is fetched from the internet during a demo.

| Change | What to run |
|---|---|
| Amboy web screens (`demos/amboy/upstream/amboy-baremetal/web`) | `ansible-playbook playbooks/app-build.yml -e app=amboy`, then the `amboy-redeploy` PipelineRun in `iis-app-amboy-ci` |
| Reviewer screen (`platform/services/data-gateway/ui`) | `ansible-playbook playbooks/50-services.yml` |

The Grafana dashboard (`demos/amboy/ci/grafana/dashboard.json`) has plain titles, hover descriptions, colour that carries meaning (a refused reveal turns the tile red) and a readable reveals table. Its queries are unchanged. To publish a change: `ansible-playbook playbooks/app-add.yml -e app=amboy`, then `oc -n iis-app-amboy-ci rollout restart deploy/amboy-grafana` (Grafana re-reads the ConfigMap on start).
