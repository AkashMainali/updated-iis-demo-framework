# Add a demo to the platform

Every demo runs on the same platform and follows the same rules (the white paper's five capabilities, policy as files, data sensitivity as a hard limit). You do not wire any of that up. You write the app and say in its manifest what it may do; the platform enforces the rest.

## Where things live

```
demos/my-demo/
├── demo.yml      what the demo may do (the manifest)
└── app/          the app: app.py, iis_client.py, Dockerfile
platform/         the architecture; you do not edit it to add a demo
```

Run every `./iis` command from the repository root.

## The five steps

| Step | Command | Needs a cluster |
|---|---|---|
| 1. Create it | `./iis new my-demo "My demo"` | no |
| 2. Say what it may do | edit `demos/my-demo/demo.yml` | no |
| 3. Check it | `./iis check` | no |
| 4. Build the app, try it on your machine | edit `demos/my-demo/app/app.py`, then `./iis dev my-demo` | no |
| 5. Put it on the cluster | `./iis up my-demo` | yes |

`./iis status my-demo` shows pods, URL and recent logs. `./iis remove my-demo` takes it off.

## Rules the app lives by

1. Every model call goes through the platform gateway (`iis_client.chat(prompt, feature=..., data_class=...)` in the starter). The app never holds a model key and never names a model.
2. The feature and data class in the call must match the manifest. Anything else is refused, with a message saying what to add.
3. Data classes can only go where `platform/policy/routing.yml` allows. If a feature needs a capability that no enabled destination offers for that class, `./iis check` lists what is missing and the feature stays off.
4. No secrets in `env`. No direct internet from the app's namespace: it can reach only its own namespace, DNS, the gateways (`iis-gateway`, `iis-data`) and sign-in (`iis-identity`). A model or file that must be downloaded at start-up has to be baked into the image (set `HF_HUB_OFFLINE=1`).

## Trying it locally (step 4)

`./iis dev my-demo` starts a stand-in gateway and your app. The stand-in reads the same manifest and policy files and applies the same refusals, returns a canned answer and prints an evidence-style line per call. It needs Python 3 and PyYAML.

## Putting it on the cluster (step 5)

`./iis up my-demo` runs the check, builds the image on the cluster (shared `iis-build` namespace), onboards the app (namespace, network rules, sign-in client, registry entry) and runs the live conformance checks. Run from `platform/`, `ansible-playbook playbooks/app-add.yml -e app=my-demo` repeats the onboarding and conformance step alone.

## Demos with several services (Amboy)

A demo that needs a database, object store, vault and several workloads adds two things:

- a `deploy:` block in `demo.yml`:

```yaml
image: ""
deploy:
  builds:                       # each is built on the cluster into iis-build
    - {name: amboy, context: upstream/amboy-baremetal, dockerfile: build/Dockerfile}
    - {name: amboy-web, context: upstream/amboy-baremetal/web}
  secret:
    name: amboy-creds
    entries: {pg: random, s3-user: amboy, s3-pass: random, vault-root: random}   # made once, kept on re-runs
  configmaps:                   # made from files in the demo folder
    - {name: amboy-schema-sql, key: 01-schema.sql, file: upstream/.../01-schema.sql}
  overlay: deploy               # folder of Kubernetes files applied with kustomize
  route: {service: amboy-web, port: 8080, timeout: 300s}
  wait_for: [statefulset/amboy-postgres, deployment/amboy-web]
```

- a `deploy/` folder next to `demo.yml` (numbered files: service accounts, Postgres, object store, Vault, the app services, web).

Lessons from Amboy:

| Problem | Fix |
|---|---|
| `minio/minio` images are gone from Docker Hub and Quay | use `docker.io/pgsty/silo:latest` (same S3 API) |
| Postgres image needs a fixed user ID, OpenShift assigns a random one | run it under its own service account with the `nonroot-v2` SCC |
| Vault dev mode crashes writing its token file | set `HOME=/tmp` |
| Models try to download from huggingface.co and the namespace has no internet | bake them into the image, set `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1` |
| Upstream files point at another namespace | use `replace:` on a ConfigMap entry to rewrite the host names |

Amboy sends its model calls to `http://user-gateway.iis-gateway.svc:8080`; the gateway holds the provider key and writes the evidence record.

## Status of this workflow (12 Dec 2026)

Run on a live cluster: `new`, `check`, `up` (build, onboard, deploy) and `status`. Amboy is deployed with every pod running. Still to confirm end to end: a model call through the gateway with an evidence record, and the five-user walkthrough. The gateway call format (headers `X-IIS-App`, `X-IIS-Feature`, `X-IIS-Data-Class`, `X-IIS-Capability`) is this project's own contract and is implemented by the user gateway.
