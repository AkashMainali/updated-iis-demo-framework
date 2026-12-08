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
| 1. Create it | `./iis new my-demo "My demo"` (from the repository root) | no |
| 2. Say what it may do | edit `demos/my-demo/demo.yml` | no |
| 3. Check it | `./iis check` | no |
| 4. Build the app, try it on your machine | edit `demos/my-demo/app/app.py`, then `./iis dev my-demo` | no |
| 5. Put it on the cluster | `./iis up my-demo` | yes |

`./iis status my-demo` shows pods, URL and recent logs. `./iis remove my-demo` takes it off.

## What step 1 gives you

- `demos/my-demo/demo.yml`: the manifest. Name, who may sign in (`roles`), which data classes it may handle, its features, and for each feature every model call it makes (capability and data classes).
- `demos/my-demo/app/`: a small working app (`app.py`), the gateway client (`iis_client.py`) and a `Dockerfile`.

## Rules the app lives by

1. Every model call goes through `iis_client.chat(prompt, feature=..., data_class=...)`. The app never holds a model key and never names a model.
2. The feature and data class in the call must match the manifest. Anything else is refused, with a message saying what to add.
3. Data classes can only go where `platform/policy/routing.yml` allows. If a feature needs a capability that no enabled destination offers for that class (for example, private banker data needs an in-bank model), `./iis check` lists exactly what is missing and the feature stays switched off until it is available.
4. No secrets in `env`. No direct internet from the app's namespace: it can reach only the gateways and sign-in.

## Trying it locally (step 4)

`./iis dev my-demo` starts a stand-in gateway and your app. The stand-in reads the same manifest and policy files and applies the same refusals, returns a canned answer and prints an evidence-style line per call. It checks that your app asks for the right things; it does not run a model. It needs Python 3 and PyYAML.

## Putting it on the cluster (step 5)

`./iis up my-demo` runs the check, builds the image on the cluster from `demos/my-demo/app/` (shared `iis-build` namespace), onboards the app (namespace, quotas, network rules, sign-in client, registry entry) and runs the live conformance checks.

## Status of this workflow

Written and tested offline only: scaffold, policy check, stand-in gateway and starter app. The cluster steps (`up`, `status`, `remove`) have not been run against a cluster. The gateway call format (headers `X-IIS-App`, `X-IIS-Feature`, `X-IIS-Data-Class`, `X-IIS-Capability`) is this project's own contract, so the real gateway services must implement it. The starter has no sign-in flow; it forwards a user token when the platform supplies one.
