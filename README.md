# IIS AI Demo Framework

Every demo runs on one shared platform and follows the same rules from the white paper *The Inference Control Plane*:
every model call goes through the gateway, data sensitivity is a hard limit, and every request is recorded. You write
the demo; the platform enforces the rest.

## The two folders

```
updated-iis-demo-framework/
├── demos/        One folder per demo. This is the only place you work when adding a demo.
│   ├── amboy/
│   ├── flagstar-pitchbook/
│   └── pitch-video/
├── platform/     The architecture: cluster, gateways, sign-in, policy, evidence. Shared by all demos.
├── docs/         Guides, starting with ADD_A_DEMO.md
└── iis           The one command you use (see below)
```

| You want to | Go to |
|---|---|
| Add or change a demo | `demos/` and [docs/ADD_A_DEMO.md](docs/ADD_A_DEMO.md) |
| Understand or change what every demo must obey | `platform/policy/` |
| Build the cluster and the shared services | [platform/README.md](platform/README.md) |

Teams that only build demos never need to open `platform/`.

## Add a demo in five steps

```bash
./iis new my-demo "My demo"   # 1. creates demos/my-demo/ with a manifest and a working starter app
$EDITOR demos/my-demo/demo.yml  # 2. say what it may do
./iis check                   # 3. checks every demo against the policy and the app contract (no cluster)
./iis dev my-demo             # 4. runs it on your laptop against a stand-in gateway (no cluster)
./iis up my-demo              # 5. builds it on the cluster, onboards it, runs conformance
```

`./iis status my-demo` shows pods, URL and logs. `./iis remove my-demo` takes it off the cluster.

## What is inside a demo

```
demos/my-demo/
├── demo.yml      The manifest: who signs in, which data it handles, which model calls it makes
└── app/          The app itself: app.py, iis_client.py (gateway client) and a Dockerfile
```

A folder name starting with an underscore (for example `demos/_ideas/`) is ignored by the platform.

## Status

Running on a live AWS cluster (OpenShift 5.0.4, OpenShift AI 3.5.6, three compact nodes plus one worker for the local model).
`platform/scripts/data-gateway-e2e.py` passes 46 of 46 live checks: screening, review, catalog, reveal, evidence, the user
gateway's role and data-class rules, NeMo Guardrails, and a model call through Models-as-a-Service. What is not built yet and
what is only partly proven is listed in "What has and has not been tested" in [platform/README.md](platform/README.md).
