# Amboy

NPI-safe investment and credit report comparison. A bank executive uploads two reports and gets a year-over-year
comparison, deterministic risk flags and an executive summary, with no personal data reaching the model, the vector
store or the logs.

The real application is in `upstream/` (copied from the company-demos repository, see `UPSTREAM.md`). `demo.yml` is
what this framework's platform needs to know about it.

## How Amboy meets the platform's rules

| White paper capability | How Amboy meets it |
|---|---|
| Access boundary | Sign-in through the platform's identity provider; roles `user`, `reviewer` and `auditor`; no model key in the app |
| Guardrail plane | The model call goes to the user gateway, where guardrails run |
| Routing layer | Only de-identified ("tokenized") text is sent; the one model call is declared in `demo.yml` |
| Data sensitivity | De-identification, token vault and comparison run inside Amboy before anything leaves |
| Evidence plane | The gateway records each call; Amboy keeps its own NPI-free audit table |

## What was checked

- `./iis check` passes with this manifest.
- Upstream's own offline gate passes on this copy (`make verify` in `upstream/amboy-baremetal`): no personal data in
  110 de-identified records, tokens well formed and deterministic, the model prompt carries tokens and numbers only,
  metrics and grounding checks pass.

## Running Amboy on the framework's cluster (12 Dec 2026)

`./iis up amboy` builds the two images on the cluster (`amboy`, `amboy-web`), onboards the demo, and applies `deploy/`:
Postgres with pgvector, an S3-compatible store (`pgsty/silo`, because the MinIO images were withdrawn), Vault in real mode (file storage on a volume, unsealed automatically),
Presidio, the PII model, the de-identify gateway, the metrics engine, the compare agent and the web UI. All pods run.

| Upstream (amboy-aws) | Here |
|---|---|
| Portkey | The platform user gateway (`AMBOY_PORTKEY_BASE_URL`), which holds the provider key and writes evidence |
| Aurora + pgvector, S3 | In-cluster Postgres (pgvector) and an S3-compatible store |
| Vault transit | Vault in the namespace, real mode with a persistent volume; a setup container initializes and unseals it, so tokens survive a restart (the unseal key sits on the same volume: fine for a demo, not for production) |
| Sign-in | Keycloak, patched into the web app. The reveal check verifies the token's signature (`AMBOY_AUTH_DEV_MODE=0`) |
| KServe PII model, Data Science Pipeline, Tekton, Grafana | Not ported yet; the PII model runs as a plain Deployment and `model_training` is off |

A demo's namespace may carry traffic between its own pods. Egress to anything outside the namespace is only DNS and the
platform namespaces, so models are baked into the image and run offline.

## Seed, live check and reset (from the amboy-aws demo)

- `deploy/70-seed.yaml` puts the two synthetic reports (fixed random seed) in the raw bucket, so the app opens with data.
- `tests/e2e.sh` is the live gate: ingest both reports, no PII in retrieved text, `/detokenize` refused without the reveal role and allowed with it, a grounded analysis, and audit rows. Needs `oc` and `KUBECONFIG`; set `AMBOY_NS` to change the namespace.
- `demo-reset.sh` clears uploads, comparisons and rules between run-throughs and keeps the seeded reports.

Not ported yet: the KServe PII model, the Data Science Pipeline (model training), the Tekton pipelines and the Grafana dashboard.

## Pipelines and dashboard (namespace iis-app-amboy-ci)

Amboy's pipelines and its governance dashboard run in their own namespace, `iis-app-amboy-ci`, because OpenShift
Pipelines (and, next, Data Science Pipelines) need the Kubernetes API, which the locked-down `iis-app-amboy` namespace
cannot reach. The app namespace admits traffic from the namespaces labelled `iis.app/ci-for: amboy`; the pipelines run as
`amboy-pipeline`, which may only restart the app's deployments, read pods, create jobs and patch the model service in
`iis-app-amboy` (`ci/rbac.yaml`).

| What | Where | How to run |
|---|---|---|
| OpenShift Pipelines operator | `openshift-pipelines-operator` | installed by `app-add.yml` from the `ci:` block of `demo.yml` |
| `amboy-doc-process`, `amboy-comparison`, `amboy-governance` | `iis-app-amboy-ci` | console, Pipelines; or a PipelineRun (ported from `upstream/.../tekton/`) |
| `amboy-redeploy` | same | restarts the app services onto the latest images, then checks health. (The upstream build-deploy pipeline cloned a git repo and built; here images are built by `app-build.yml`.) |
| Data Science Pipelines server `amboy-dsp`, pipeline `amboy-npi-tagger` | `iis-app-amboy-ci` (OpenShift AI, Data Science Pipelines; project `iis-app-amboy-ci`) | uploaded by the job `amboy-pipeline-upload`; start a run from the OpenShift AI dashboard (Experiments, `amboy-npi-tagger`). It trains the NPI-tagger head, registers it, re-provisions the model service and checks it. Its object store is `dsp-minio`. Task pods read Amboy's database, store and model addresses from the secret `amboy-train-env`. To upload a new version after changing the pipeline code: rebuild the image (`app-build.yml -e app=amboy`; the code is baked into it), delete the job and run `app-add.yml` again. |
| Grafana, dashboard "Amboy: NPI Governance" | route `amboy-grafana` in `iis-app-amboy-ci` | sign in as `admin`; password in secret `grafana-creds` (key `admin-password`) |

`amboy-governance` with `action=seed` starts a new copy of the seed job from the suspended CronJob `amboy-seed-template`.
