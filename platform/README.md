# Platform: single-node OpenShift AI on AWS (Ansible)

This folder is the architecture. It is shared by every demo and does not change when a demo is added. Demos live in `../demos/`; start from the [repository README](../README.md) if you only want to add a demo.

Builds the demo platform for the IIS AI Demo Framework, following the white paper *The Inference Control
Plane*: one OpenShift node on AWS with Red Hat OpenShift AI, the shared **user gateway** and **data gateway**,
sign-in, an evidence store, and the policy (access, guardrails, routing, data handling, audit) as plain files.
Demos (Amboy, the Flagstar Banker Workbench, the pitch video follow-on and later ones) are added on top
with one folder each and connect only through the gateways. Everything is deployed and torn down by Ansible.
The first build is the paper's entry stage: no GPU, every request served by an external model but governed.
A GPU and in-bank models are a later capacity step. 

## What it builds

| Step | Playbook | What happens | Typical time |
|---|---|---|---|
| 0 | `00-preflight.yml` | Checks AWS access, the Route 53 zone, your pull secret, GPU quota | 1 min |
| 1 | `10-cluster.yml` | Downloads the installer, creates a single-node OpenShift cluster on AWS, creates a cluster admin user | 45-60 min |
| 2 | `20-gpu.yml` | Only if `gpu_enabled: true`: installs Node Feature Discovery and the NVIDIA GPU Operator, waits for the GPU | 10-20 min |
| 3 | `30-openshift-ai.yml` | Installs the OpenShift AI operator and a DataScienceCluster | 10-15 min |
| 4 | `40-policy.yml` | Checks the policy files and app manifests, then applies the policy as ConfigMaps in the gateway, data and evidence namespaces | 1 min |
| 5 | `45-platform.yml` | Creates the platform namespaces, the identity and evidence databases (Postgres), the evidence table (built from `audit.yml`), and sign-in (Red Hat build of Keycloak with the roles from `access.yml` and demo users) | 5-10 min |
| 6 | `50-services.yml` | Deploys the shared gateway services (user gateway, guardrails, router, data intake agent, review queue, approved catalog, evidence API and dashboards) that have an image set in `service_images`; others are listed and skipped | 2 min |
| 7 | `60-apps.yml` | Onboards every enabled demo in `../demos/` (see below) | 1 min per app |

`site.yml` runs all of them. Every playbook can be re-run safely.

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
| `data-gateway.yml` | Data gateway | The stages data passes through: sources, screening for personal data, review (uploads and flagged requests), approved catalog |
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
3. **Red Hat pull secret** from https://console.redhat.com/openshift/install/pull-secret saved as
   `secrets/pull-secret.json`. OpenShift AI also needs an OpenShift AI Self-Managed subscription on
   your Red Hat account.
4. **GPU quota (only for a GPU build).** The default node is an `m6i.8xlarge` (32 vCPU, 128 GiB, no GPU),
   so no GPU quota is needed. To add a local model, use a `g5.8xlarge` with `gpu_enabled: true`, and check
   Service Quotas for "Running On-Demand G and VT instances": request at least 32 vCPUs. Increases can
   take a day or more, so ask early.
5. **Tools:** Python 3.9+, `ssh-keygen`, and optionally the AWS CLI (enables the quota checks).

Run every Ansible command from this folder, `platform/` (it holds `ansible.cfg`, which tells Ansible where the roles are).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
ansible-galaxy collection install -r requirements.yml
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

## Why these sizes

OpenShift AI on single-node OpenShift needs at least 32 CPUs and 128 GiB of RAM (Red Hat OpenShift AI
3.5 requirements). The default `m6i.8xlarge` meets that with no GPU, matching the white paper's entry stage.
For a local model, set `sno_instance_type: g5.8xlarge` (the smallest GPU instance that fits) and
`gpu_enabled: true`. Preflight stops if the two disagree. The white paper notes that adding workers to a
single node adds capacity, not high availability, so production availability means a new cluster; keeping the
policy as files makes that a redeploy. `ocp_version` is `stable-4.22`, the newest OpenShift that OpenShift AI 3.5 supports (4.19.9+, 4.20, 4.21,
4.22). OpenShift 5.0 is released but not yet on that list.

## Cost control

The node is the main cost (more so with a GPU). Do not leave it running by accident.

```bash
ansible-playbook playbooks/power.yml -e power_state=stopped     # stops compute billing, keeps the disk
ansible-playbook playbooks/power.yml -e power_state=running
ansible-playbook playbooks/destroy.yml -e confirm_destroy=iis-demo   # deletes everything
```

Resources are tagged with `aws_tags` (Project, Owner) so you can filter them in Cost Explorer. Set an
AWS Budget alert before the first run. Do not stop a cluster in its first day; read Red Hat's graceful
shutdown guidance first.

## Reusing the operator role

`roles/olm_operator` installs any operator from OperatorHub (namespace, OperatorGroup, subscription,
wait for ready, optional operand from the operator's own example). Later components such as the Red Hat
build of Keycloak, cert-manager or Kueue are one `include_role` each. See `roles/gpu_stack` for the pattern.

## What has and has not been tested

Tested offline: playbook syntax (including the installer host playbooks), image selection and SSH range logic, yamllint, ansible-lint, rendering of `install-config.yaml`, the admin
password hash (verified with bcrypt), the policy check (including failing when a restricted class is routed
to an external destination, and when a file holds a secret), and the expressions that pick operator examples, check the default
storage class, find the DNS zone and read GPU capacity.

**Not yet run against a live AWS account or cluster.** Expect to adjust on the first run. These are the
assumptions most likely to need a tweak:

- The installer host steps: the RHEL image name patterns, python3.11 being available on the chosen image, and the
  Red Hat offline-token exchange for the pull secret.

- The OpenShift AI channel name (`rhoai_channel: fast-3.x`). The role lists the real channels and stops
  with a clear message if it is wrong.
- The operator creating its default DSCInitialization automatically, and the DataScienceCluster using the
  `v2` API with the component names in `rhoai_components`.
- Sign-in (Red Hat build of Keycloak): the operator package name `rhbk-operator`, its channel, and the
  `Keycloak` resource fields. The admin API calls use the route with the default self-signed certificate
  (`identity_validate_certs: false`).
- The shared gateway services are **not deployed until images are chosen** (`service_images` in
  `inventory/group_vars/all/platform.yml`). Until then they are listed as not deployed; the databases, sign-in,
  policy, app registration and evidence table are built. Each service reads the policy at `/etc/iis-policy`, the app
  registry at `/etc/iis-apps`, and the OIDC issuer from an environment variable.
- A single node has to hold OpenShift, OpenShift AI, Keycloak, two databases and the services. Watch the
  node's memory after the first full run and size up if it is tight.
- Which DataScienceCluster components your demos need (kserve, model serving storage). OpenShift AI model
  serving and pipelines also need S3-compatible storage, which this project does not create yet.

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
