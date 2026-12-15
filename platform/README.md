# Platform: OpenShift 5.0 and OpenShift AI on AWS (Ansible)

This folder is the architecture. It is shared by every demo and does not change when a demo is added. Demos live in `../demos/`; start from the [repository README](../README.md) if you only want to add a demo.

Builds the demo platform for the IIS AI Demo Framework, following the white paper *The Inference Control
Plane*: an OpenShift 5.0 cluster on AWS (OpenShift AI 3.x; `ai-demo-stack-aws`'s own stack is available as a profile, see [Matching ai-demo-stack-aws](#matching-ai-demo-stack-aws)) with Red Hat OpenShift AI, the shared **user gateway** and **data gateway**,
sign-in, an evidence store, and the policy (access, guardrails, routing, data handling, audit) as plain files.
Demos (Amboy, the Flagstar Banker Workbench, the pitch video follow-on and later ones) are added on top
with one folder each and connect only through the gateways. Everything is deployed and torn down by Ansible.
The first build serves every request from an external model but governed; the GPU pool scales from zero for a
local model later.

**This platform mirrors [ai-demo-stack-aws](https://github.com/sankat447/ai-demo-stack-aws)** (see
[Matching ai-demo-stack-aws](#matching-ai-demo-stack-aws)).

## What it builds

| Step | Playbook | What happens | Typical time |
|---|---|---|---|
| 0 | `00-preflight.yml` | Checks AWS access, the Route 53 zone, your pull secret, GPU quota | 1 min |
| 1 | `10-cluster.yml` | Downloads the installer, creates OpenShift 5.0 on AWS (3 control-plane nodes, 2 workers), creates a cluster admin user, adds the autoscaling compute and GPU pools | 50-70 min |
| 2 | `20-gpu.yml` | Only if `gpu_enabled: true`: installs Node Feature Discovery and the NVIDIA GPU Operator, waits for the GPU | 10-20 min |
| 3 | `30-openshift-ai.yml` | Profile `ocp5` (default): installs EFS CSI and cert-manager, then OpenShift AI 3.x and the DataScienceCluster (KServe Standard mode). Profile `upstream`: the ai-demo-stack-aws operators (Serverless, Service Mesh, Kiali, Tempo, Authorino, Pipelines), OpenShift AI 2.x, Knative Serving and the mesh member roll | 20-30 min |
| 4 | `40-policy.yml` | Checks the policy files and app manifests, then applies the policy as ConfigMaps in the gateway, data and evidence namespaces | 1 min |
| 5 | `45-platform.yml` | Creates the platform namespaces, the identity and evidence databases (Postgres), the evidence table (built from `audit.yml`), and sign-in (Keycloak, community operator, with the roles from `access.yml` and demo users) | 5-10 min |
| 6 | `50-services.yml` | Deploys the shared gateway services (user gateway, guardrails, router, data intake agent, review queue, approved catalog, evidence API and dashboards) that have an image set in `service_images`; others are listed and skipped | 2 min |
| 7 | `60-apps.yml` | Onboards every enabled demo in `../demos/` (see below) | 1 min per app |

The model path is a second, opt-in set of playbooks (run after step 5; details in "Models: MaaS, NeMo and the local model" below):

| Playbook | What happens | Typical time |
|---|---|---|
| `35-maas.yml` | Red Hat Connectivity Link (Kuadrant, Authorino, Limitador), the MaaS database, and turns on Models-as-a-Service in OpenShift AI | 10-15 min |
| `36-maas-gateway.yml` | The MaaS gateway (`maas-default-gateway`) with its certificate | 2-5 min |
| `37-maas-models.yml` | Claude as an external model in MaaS, the user gateway's identity, its access, limit and key | 2-3 min |
| `34-cpu-model-node.yml` | One extra worker node, tainted, that only the on-cluster model runs on | 3-10 min |
| `38-local-model.yml` | The on-cluster Granite model on CPU, added to MaaS (`-e local_model_state=absent` removes it) | 10-15 min the first time |
| `39-gpu-model.yml` | Placeholder: the same model on a GPU. Not used unless you run it | 10-25 min |

`site.yml` runs steps 0 to 7. Every playbook can be re-run safely.

Extras: `41-policy-check.yml` (checks policy and apps, no cluster needed), `app-add.yml -e app=<name>` and
`app-remove.yml -e app=<name>` (one demo), `status.yml` (what is running), `power.yml` (stop/start the instance
to save money), `destroy.yml` (delete everything).

## Every demo follows the white paper

Any number of demos can be added, and none can opt out of the paper's rules, because the rules live in the platform
and not in the demos. `policy/app-contract.yml` holds them; the platform enforces them in three places:

| White paper capability | Rule for every app | Enforced by |
|---|---|---|
| Access boundary | Users sign in through the identity provider; the app names the roles it accepts; no keys or secrets | Manifest check; namespace allows no other egress; live check for secrets |
| Guardrail plane | Every model call goes through the user gateway, where guardrails run, independent of the model | Network rules: the app can reach only DNS and the gateways |
| Routing layer | The app declares each model call (capability and data class); every one must be servable under `routing.yml`, and restricted data never goes external | Manifest check against the routing rules |
| Capacity pool | The app never calls a model directly | Network rules |
| Evidence plane | Every request is recorded; an app cannot turn this off | Registration with the gateways; evidence table |
| Data handling | The app reads only the approved catalog; a private store must use a class that never leaves the bank | Manifest check |

An app is checked offline before it is added, checked again on the cluster right after it is added, and
`playbooks/70-conformance.yml` re-checks all of them at any time (it also runs at the end of `site.yml`).
Adding the tenth demo is the same as adding the first: `./iis new`, `./iis check`, `./iis up`.

## Adding a demo

See `../docs/ADD_A_DEMO.md`. In short: `./iis new <name>` creates `../demos/<name>/`, `./iis check` checks it, `./iis dev <name>` runs it
locally, `./iis up <name>` puts it on the cluster. The demo kit in `demo-kit/` (starter app, stand-in gateway, manifest
template and field reference) is part of the platform.

## The policy files (the white paper's policy contract)

Guardrails, access rules, routing and the audit record are declarative files in `policy/`,
reviewed like code and applied the same way on one node or many:

| File | Capability | What it holds |
|---|---|---|
| `data-classes.yml` | Routing | Data classes and whether each may leave (`external_allowed`) |
| `routing.yml` | Routing, capacity pool | Destinations (external frontier, local detectors, local model, speech, video), the capabilities each offers, and which data classes may use which |
| `guardrails.yml` | Guardrail plane | Inbound and outbound checks and the action for each |
| `access.yml` | Access boundary | Roles (user, banker, reviewer, auditor, HR), who may review and reveal masked values, the banker's private space, and that apps hold no provider keys |
| `data-gateway.yml` | Data gateway | The stages data passes through: sources, screening for personal data, review (uploads and held prompts), approved catalog |
| `audit.yml` | Evidence plane | Fields every request record must carry |

`ansible-playbook playbooks/41-policy-check.yml` fails if a class that may not leave is routed to an
external destination, if a rule names a missing destination, if PII is not checked both ways, or if a policy
file looks like it holds a secret. Run it before every change. `components.yml` lists each component's
support status (supported, preview or community), which still has to be filled in for the target version.

## Easiest path: build from a RHEL installer host in AWS

`playbooks/bastion-install.yml` launches a small RHEL 9 instance in your AWS account, registers it with your
Red Hat account, copies the repository to it, and runs the whole build there. Your laptop only needs to start
it (the cluster takes about an hour, and the build keeps going if you close the laptop).

```bash
ansible-playbook playbooks/bastion-install.yml
```

It asks for:

| Input | Notes |
|---|---|
| Red Hat username and password | Used only to register the RHEL host. The password is typed hidden, never written to disk, and kept out of logs. |
| AWS region and profile | The profile is optional. Your default AWS credentials are used if it is empty. |
| Base domain | A public Route 53 hosted zone in the same AWS account |
| Red Hat offline token | Optional. Only needed if `secrets/pull-secret.json` does not exist (see below). |

Any answer can be given up front instead: `-e rhel_username=you -e aws_profile=work`, or the environment variables
`RHEL_USERNAME`, `RHEL_PASSWORD`, `AWS_REGION`, `AWS_PROFILE`, `BASE_DOMAIN`, `RH_OFFLINE_TOKEN`.

What it creates in AWS: a key pair, a security group allowing SSH from your public IP only, an IAM role and
instance profile (so no AWS keys are copied to the host), and a `t3.large` RHEL 9 instance in your default VPC.
When it finishes it saves the cluster's kubeconfig and admin password into `secrets/`.

Things to know:

- **The pull secret.** OpenShift needs a pull secret, and a username and password cannot fetch one. Either save it
  from https://console.redhat.com/openshift/install/pull-secret as `secrets/pull-secret.json` (30 seconds), or
  give the offline token from https://console.redhat.com/openshift/token and the playbook downloads it.
- **Which subscription.** RHEL registration uses automatic attach, so the Red Hat Developer Subscription for
  Individuals in your account covers the RHEL host. OpenShift AI needs its own entitlement, and the Developer
  subscription is not an OpenShift AI subscription. Check that your Partner subscription (or another) covers
  OpenShift AI before relying on it. The pull secret comes from the same Red Hat account.
- **RHEL image.** The playbook uses Red Hat's Cloud Access image if your account has Cloud Access enabled. If not it
  falls back to the on-demand RHEL image, which AWS bills by the hour, and skips registration.
- **Not yet verified: credentials.** The installer rejects short-lived credentials in Mint mode, and an instance profile is short-lived. This path
  may stop at `create cluster` with the same "not valid for Mint credentials mode" error until it is given a long-lived key (see
  "Long-lived AWS credentials" below). Building from your own machine with a key is the tested route.
- **Role permissions.** The installer host role has AdministratorAccess so the installer can create networks and
  roles. Narrow it with `bastion_iam_policy_arn` if the account is not a throwaway.
- **Teardown.** `ansible-playbook playbooks/bastion-teardown.yml -e confirm_destroy=iis-demo` destroys the cluster
  from the installer host, then removes the host, role, security group and key pair.

To build from your own machine instead, follow the steps below.

## Before you start

1. **AWS credentials** on your machine (`AWS_PROFILE` or the usual environment variables) for an
   identity that can create VPC, EC2, IAM, Route 53, load balancer and S3 resources. Export
   `AWS_REGION`, or set `aws_region` in `inventory/group_vars/all/vars.yml`.
2. **A public Route 53 hosted zone** in that account for `base_domain` (for example `demo.example.com`).
   The cluster will be `api.<cluster_name>.<base_domain>` and `*.apps.<cluster_name>.<base_domain>`.
3. **Long-lived AWS credentials for the install.** The installer runs in Mint credentials mode, which creates IAM users for the
   cluster's own components, and it refuses short-lived credentials (IAM Identity Center / SSO, assumed roles, instance
   profiles). Create an IAM user (for example `openshift-installer`, no console access) with `AdministratorAccess`, create an
   access key for it (use case: Command Line Interface), save it with `aws configure --profile iis-installer`, and run
   everything with `AWS_PROFILE=iis-installer`. Keep the key until the cluster is destroyed, then delete the user.
   Use SSO as usual for everything else. Preflight stops with a clear message if the profile is short-lived.
4. **Red Hat pull secret** from https://console.redhat.com/openshift/install/pull-secret saved as
   `secrets/pull-secret.json`. OpenShift AI also needs an OpenShift AI Self-Managed subscription on
   your Red Hat account.
5. **GPU quota (only when `gpu_enabled: true`, the default).** The GPU pool uses `g4dn.xlarge` (4 vCPU) and scales
   from zero. Check Service Quotas for "Running On-Demand G and VT instances": request at least 4 vCPUs. Increases can
   take a day or more, so ask early. Set `gpu_enabled: false` to skip the GPU pool and operators.
6. **Tools.** Run the bootstrap script once. It works on **macOS** (Homebrew) and **RHEL, Fedora, Rocky and Alma** (dnf), needs no
   virtual environment, and is safe to run again:

```bash
./bootstrap.sh            # installs ansible-core 2.16+, the AWS CLI, the Python packages and the Ansible collections
./bootstrap.sh --check    # only checks, changes nothing
```

   It puts the Python packages (boto3, kubernetes, PyYAML, jmespath, bcrypt, cryptography) into the same Python that runs
   `ansible-playbook`, which is what the playbooks use. On RHEL the host must be registered (`subscription-manager register`)
   so `dnf` can reach the AppStream repository. `00-preflight.yml` checks all of this again and tells you what is missing.

Run every Ansible command from this folder, `platform/` (it holds `ansible.cfg`, which tells Ansible where the roles are).

```bash
mkdir -p secrets && cp ~/Downloads/pull-secret.txt secrets/pull-secret.json
$EDITOR inventory/group_vars/all/vars.yml        # set base_domain (and region if not exported)
```

## Run it

```bash
ansible-playbook playbooks/41-policy-check.yml   # offline check of the policy files
ansible-playbook playbooks/00-preflight.yml      # fix anything it reports first
ansible-playbook playbooks/site.yml              # or run 10, 20, 30, 40 one at a time
ansible-playbook playbooks/status.yml
```

When it finishes, open the console URL it prints, sign in as `ocpadmin` (password in
`secrets/<cluster_name>-admin-password.txt`) and open Red Hat OpenShift AI from the application
launcher (grid icon).

## Topology and sizes

`topology` in `inventory/group_vars/all/vars.yml` picks the layout:

| topology | Nodes | Use |
|---|---|---|
| `compact` (default) | 3 in total: three `m5.2xlarge` control-plane nodes that also run the workloads. No workers, no autoscaling pools, GPU off. | The 3-node cluster: smallest build that still fits OpenShift AI. |
| `standard` | three `m5.xlarge` control-plane nodes, two `m5.xlarge` workers, a `c5.2xlarge` compute pool that autoscales from 1 to 4 nodes in each of two zones, and an optional `g4dn.xlarge` GPU pool (set `gpu_enabled: true`). | The same shape as `ai-demo-stack-aws`; needs about 36 vCPUs to install and 84 at peak. |

Compact needs 24 vCPUs of the Standard quota, plus 8 for the optional CPU-model node (`cpu_model_node_enabled`, `34-cpu-model-node.yml`). `ocp_version` is `stable-5.0` (the latest 5.0.z; set a release such as `5.0.1` to pin), and the OpenShift AI and GPU Operator channels are chosen from the cluster's catalog.
Compact has less headroom: all control-plane components and OpenShift AI share three nodes, so use `standard` if the demos need more capacity. Nothing else changes between the two.

## Cost control

The nodes are the main cost: the upstream stack measures about $37 a day with everything running and about $7 a day with the workers drained. Do not leave it running by accident.

```bash
ansible-playbook playbooks/power.yml -e power_state=stopped     # stops compute billing, keeps the disk
ansible-playbook playbooks/power.yml -e power_state=running     # starts it and waits until it is usable (10 to 30 minutes)
ansible-playbook playbooks/destroy.yml -e confirm_destroy=iis-demo   # deletes everything
```

Starting is more than powering on. A restarted OpenShift cluster asks for new node certificates and nothing on this
cluster approves them, so `power.yml` runs the role `ocp_node_certs` after the instances are up: it approves only requests
from the node bootstrapper or from a node that exists, then waits until every node is Ready and every cluster component is
available. It does nothing on a healthy cluster, so running it twice is safe. Stopping a cluster younger than 25 hours is
refused (`-e power_force=true` overrides). The full procedure and the problems it prevents are in
[docs/OPERATIONS.md](../docs/OPERATIONS.md).

Resources are tagged with `aws_tags` (Project, Owner) so you can filter them in Cost Explorer. Set an
AWS Budget alert before the first run.

## Reusing the operator role

`roles/olm_operator` installs any operator from OperatorHub (namespace, OperatorGroup, subscription,
wait for ready, optional operand from the operator's own example). Later components such as the Red Hat
build of Keycloak, cert-manager or Kueue are one `include_role` each. See `roles/ocp_stack` for the platform operators.

## What has and has not been tested

Tested offline: playbook syntax (including the installer host playbooks), image selection and SSH range logic, yamllint, ansible-lint, rendering of `install-config.yaml`, the admin
password hash (verified with bcrypt), the policy check (including failing when a restricted class is routed
to an external destination, and when a file holds a secret), and the expressions that pick operator examples, check the default
storage class, find the DNS zone and read GPU capacity.

**Live status (15 December 2026).** The cluster, OpenShift AI, sign-in, the shared services, the data gateway, NeMo
Guardrails, Models-as-a-Service and the on-cluster model have all run on a live AWS account. `scripts/data-gateway-e2e.py`
passes 46 of 46 checks. The items below were assumptions on the first run; those marked **confirmed** have since been run live.
What is still open is under "Known gaps".

**Known gaps (state these when presenting):**

- External models in MaaS (Claude through the gateway) are Technology Preview in OpenShift AI 3.5. Red Hat has not confirmed support for Connectivity Link 1.5 on OpenShift 5.0.
- The MaaS gateway uses a self-signed certificate, so the user gateway does not verify it (`IIS_PROVIDER_VERIFY_TLS=false`).
- MaaS applies one platform-wide token limit to the gateway's key. Per-person and per-app quotas are still enforced in the user gateway.
- Policy is delivered through git and Argo CD (`32-gitops.yml`; `40-policy.yml` commits the files). The git server is an in-cluster Gitea, a stand-in for the customer's own git. The router still needs a restart after a policy change.
- CPU serving is for development and small scale (Red Hat's wording). A 2B model on a dedicated 8 vCPU node answers in seconds for short prompts and is slow for long ones.
- No enabled app declares a restricted or internal model call, so the router sending protected data to the on-cluster model is proven by policy and by a direct call through MaaS, not by an app.
- The installer host, the pull-secret exchange and most of the list below were assumptions before the first run:

- The installer host steps: the RHEL image name patterns, python3.11 being available on the chosen image, and the
  Red Hat offline-token exchange for the pull secret.

- The OpenShift AI channel name (`rhoai_channel`, empty by default so it is chosen from the catalog). The role lists the real channels and stops
  with a clear message if it is wrong.
- The operator creating its default DSCInitialization automatically, and the DataScienceCluster in
  `stack/datasciencecluster.yaml` (the `v1` API, as in the upstream stack).
- The new MachineSets: they copy the provider settings of the installer's worker MachineSet in the same zone.
  The upstream stack ships MachineAutoscalers but no ClusterAutoscaler, so autoscaling would not work; one is added here.
- Operator ordering: the operands (Knative Serving, the mesh member roll) are retried until the operators are ready.
- Sign-in (Keycloak): the operator package name `keycloak-operator` (community-operators; `rhbk-operator` is not in the 5.0 Red Hat catalog), its channel, and the
  `Keycloak` resource fields. The admin API calls use the route with the default self-signed certificate
  (`identity_validate_certs: false`).
- A shared service is deployed when it has an image in `service_images` (`inventory/group_vars/all/platform.yml`);
  the others are listed as not deployed. Today every shared service has an image: the user gateway, guardrails, router, the three data services
  (`intake-agent`, `review-queue`, `approved-catalog`) and the evidence services (`evidence-api`, `audit-dashboard`, `hr-dashboard`).
  The user gateway needs the router: with the router down it refuses calls with `router_unavailable`.
  The audit screen (`https://audit.<apps domain>`) is for the auditor role and the usage screen (`https://hr.<apps domain>`) for HR, which sees counts only.
  Each service reads the policy at `/etc/iis-policy`, the app registry at `/etc/iis-apps`, and the OIDC issuer from an
  environment variable.
- Which DataScienceCluster components your demos need (kserve, model serving storage). OpenShift AI model
  serving and pipelines also need S3-compatible storage, which this project does not create yet.

## Data gateway (`iis-data`)

Three services built from one image (`services/data-gateway`), with their own database `data-db`. They follow
`policy/data-gateway.yml`: sources, screening, review, catalog.

| Service | What it does |
|---|---|
| `intake-agent` | `POST /intake` takes an upload (pdf, xlsx, csv, text), finds personal data (Presidio plus IIS patterns plus any rule a reviewer added), replaces each value with a stable token, and holds the result for review. The original is never kept. `POST /screen` does the same for a piece of text and says what it found. |
| `review-queue` | The reviewer screen at `https://review.<apps domain>` (sign in as a reviewer such as riley). A reviewer sees only tokenized text and can approve it, reject it, or add a rule. A person cannot review their own upload. Revealing a masked value needs the reveal right and a reason, and is recorded. |
| `approved-catalog` | Apps read only from here. Each entry keeps its provenance (source, who submitted, who approved, screening version) and its permissions (apps and roles). An app is recognised by its namespace and must declare `reads_from: approved_catalog` and the entry's data class. |

Check it end to end on a live cluster (uses real demo users, makes and removes a short-lived sign-in client):
`python3 scripts/data-gateway-e2e.py`. Offline tests: `cd services/data-gateway && python3 -m pytest -q`.

Keep `secrets/data-token.key`. It turns masked values into tokens and encrypts what they stood for, so a lost or
replaced key leaves existing tokens unreadable (the same lesson as Amboy's Vault). Names in running text are only
caught by Amboy's trained model, which this service does not call yet, so every upload goes to a reviewer.

## Models: MaaS, NeMo and the local model

Every model call goes user gateway, router, guardrails, then a destination. The destinations are listed in `policy/routing.yml`.

| Piece | What it is | Commercial product |
|---|---|---|
| Guardrails | The guardrails service runs the IIS rules and Presidio, and NeMo Guardrails (`iis-nemo`, from the TrustyAI operator) as a second engine. A flagged prompt is held for review, never sent. | Red Hat OpenShift AI (TrustyAI, NeMo Guardrails) |
| Models-as-a-Service | One governed entry point to models: catalog, access policy, token limits, API keys. Claude is an external model in it; the on-cluster model is another entry. | Red Hat OpenShift AI 3.5, Red Hat Connectivity Link 1.5 (Kuadrant, Authorino, Limitador) |
| On-cluster model | IBM Granite served by OpenShift AI (`LLMInferenceService`) on CPU, on its own node. Internal and restricted data may only reach this destination, so those prompts never leave the cluster. | Red Hat OpenShift AI, Red Hat AI Inference (vLLM), IBM Granite |
| Evidence | Every call is recorded under the person's name, role, destination and tokens. | IIS platform service |

`inference_route` in `inventory/group_vars/all/platform.yml` picks how the gateway reaches Claude: `maas` (default) or `direct`.
Switching back is that one setting plus `50-services.yml`.

Run order on a new cluster: `35-maas.yml`, `36-maas-gateway.yml`, `37-maas-models.yml` (reads the Anthropic key from
`secrets/anthropic-api-key.txt`), then `40-policy.yml` and `50-services.yml`. For the on-cluster model add `34-cpu-model-node.yml`
and `38-local-model.yml`, set `local-model` to `enabled: true` in `policy/routing.yml`, and run `40-policy.yml` and restart the router.

Why a separate node. On the compact topology the three nodes are also the control plane. A first attempt to run the model on them
took one control-plane node out (`NotReady`, etcd degraded for several minutes, no data lost). The model now runs on one extra
`m5.2xlarge` (about $0.38 an hour) that carries a taint, so only the model is scheduled there, and its memory is capped so a
runaway model is killed instead of the node. `38-local-model.yml` refuses to start if any node is not `Ready`.

Things learned the hard way, all handled in the code:

| Problem | Cause | Where |
|---|---|---|
| Connectivity Link install waits forever | The channel is `stable-1.5`, there is no `stable` | `roles/maas` default `rhcl_channel` |
| MaaS controller idle, tenant not ready | It needs the gateway `openshift-ingress/maas-default-gateway` first | `36-maas-gateway.yml` |
| Call through MaaS returns 500 `authType 'apikey' credentials not found` | The payload processor only loads provider secrets labelled `inference.llm-d.ai/ipp-managed: "true"` (found in the upstream source, not in the guide) | `roles/maas/tasks/models.yml` |
| The local model never becomes Ready (`RefsInvalid`) | Its route points at `openshift-ingress/openshift-ai-inference`, which does not exist here | `router.gateway.refs` in `roles/maas/tasks/local_model.yml` |
| No `-cpu` serving configuration in OpenShift AI 3.5.6 | Red Hat ships only the plain template and a CPU image used by the tokenizer helper | the role uses the plain template and swaps in `vllm-cpu-rhel9` |
| Wait loop crashes on a failed poll | `until` read `.resources` of an error result | every wait uses `default([])` |

## Troubleshooting

- **Cluster step failed part-way:** run `destroy.yml`, fix the cause (usually quota or DNS), run again.
- **Installer logs:** `.work/<cluster_name>/.openshift_install.log`.
- **GPU never becomes ready:** `oc get pods -n nvidia-gpu-operator` (use `.work/bin/<version>/oc` with the
  kubeconfig at `.work/<cluster_name>/auth/kubeconfig`).
- Never share `secrets/` or `.work/` (cluster state, passwords, keys).

## Sources

- Red Hat: Installing OpenShift on a single node (AWS requires the installer-provisioned install with
  `controlPlane.replicas: 1` and `compute.replicas: 0`).
- Red Hat OpenShift AI Self-Managed 3.5: Installing and deploying OpenShift AI.
- NVIDIA: Installing the NVIDIA GPU Operator on OpenShift (26.3).

## Matching ai-demo-stack-aws

The OpenShift stack follows https://github.com/sankat447/ai-demo-stack-aws (commit `2202a1a`), with one deliberate difference.

**Versions.** Red Hat supports OpenShift AI 2.25 (the last 2.x) on OpenShift 4.16 to 4.20, not 4.21. OpenShift AI 3.5 supports OpenShift 4.19.9 to 4.22 and 5.0, and the NVIDIA GPU Operator 26.7 lists 5.0. Two profiles are therefore provided, set with `stack_profile` in `inventory/group_vars/all/vars.yml`:

| Profile | OpenShift | OpenShift AI | Stack |
|---|---|---|---|
| `ocp5` (default) | `stable-5.0` | 3.x (`stable-3.x`), DataScienceCluster v2 | cert-manager, KServe Standard mode, no Serverless or Service Mesh 2 (`stack-ocp5/`) |
| `upstream` | 4.20.z | 2.25 | exactly the upstream manifests (`stack/`); preflight rejects 4.21 and 5.x for this profile |

The table below describes the `upstream` profile.

| Area | How it is matched |
|---|---|
| OpenShift (see versions below), 3 masters + 2 workers (`m5.xlarge`), `credentialsMode: Mint`, OVN-Kubernetes | `roles/ocp_cluster`, `inventory/group_vars/all/vars.yml` |
| Autoscaling `c5.2xlarge` compute pool (1 to 4), `g4dn.xlarge` GPU pool (0 to 1) | `roles/ocp_machinesets` |
| Operators and channels: RHOAI `stable`, Serverless, Service Mesh, Kiali, Tempo, Authorino, Pipelines (`latest`), NFD, NVIDIA GPU Operator `v26.3`, AWS EFS CSI | `stack/*.yaml` (copied unchanged), applied by `roles/ocp_stack` |
| DataScienceCluster (KServe Serverless, ModelMesh removed, Ray, CodeFlare, training operator, TrustyAI, pipelines) | `stack/datasciencecluster.yaml` |
| Knative Serving, mesh member roll (OpenShift AI creates the control plane) | `stack/knative-serving.yaml`, `stack/servicemesh-smcp.yaml` |

**Not ported yet:** the AWS services that upstream builds with Terraform (Aurora PostgreSQL with pgvector, the EFS file
system and its StorageClass, the S3 data lake, ECR repositories, the Lambda start and stop automation, Route 53 modules),
and the 28 applications it deploys with ArgoCD (Portkey, Vault, Keycloak, MLflow, MinIO, n8n, Open WebUI, Grafana and others).
The EFS CSI operator is installed, but no EFS file system exists until the Terraform module is ported.
Read upstream's `docs/LESSONS_LEARNED.md` before changing the cluster: it records several failures this stack will meet too.
