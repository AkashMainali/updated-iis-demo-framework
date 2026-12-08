# Amboy

NPI-safe investment and credit report comparison. A bank executive uploads two reports and gets a year-over-year
comparison, deterministic risk flags and an executive summary, with no personal data reaching the model, the vector
store or the logs.

The real application is in `upstream/` (copied from the company-demos repository, see `UPSTREAM.md`). `demo.yml` is
what this framework's platform needs to know about it.

## How Amboy meets the platform's rules

| White paper capability | How Amboy meets it |
|---|---|
| Access boundary | Sign-in through the platform's identity provider; roles `user` and `reviewer`; no model key in the app |
| Guardrail plane | The model call goes to the user gateway, where guardrails run |
| Routing layer | Only de-identified ("tokenized") text is sent; the one model call is declared in `demo.yml` |
| Data sensitivity | De-identification, token vault and comparison run inside Amboy before anything leaves |
| Evidence plane | The gateway records each call; Amboy keeps its own NPI-free audit table |

## What was checked

- `./iis check` passes with this manifest.
- Upstream's own offline gate passes on this copy (`make verify` in `upstream/amboy-baremetal`): no personal data in
  110 de-identified records, tokens well formed and deterministic, the model prompt carries tokens and numbers only,
  metrics and grounding checks pass.

## Not done yet: running Amboy on the framework's cluster

Amboy is several services, not one image, and it expects services the framework does not provide. Until these are
decided, `image` is empty and `./iis up amboy` registers the demo with the gateways but does not deploy it.

| Gap | What upstream uses | Decision needed |
|---|---|---|
| Several services in one demo | 6 workloads, deployed by an ArgoCD overlay | Deploy through the upstream overlay, or add multi-service support to `./iis up` |
| Model endpoint | Portkey at `AMBOY_PORTKEY_BASE_URL` | Set to the user gateway in `demo.yml`. The gateway must accept Amboy's calls without the `X-IIS-*` headers (identify the caller by namespace), or Amboy gets a small header patch |
| Token vault | HashiCorp Vault transit | Run Vault next to Amboy, or replace with another key service |
| Database | Aurora PostgreSQL with pgvector | The framework's Postgres has no pgvector and holds only identity and evidence |
| Object storage | S3 or MinIO | S3-compatible storage is not created by the framework yet |
| Secrets | Passwords in `amboy-creds` | The contract allows secrets only as Kubernetes Secrets, never as `env` values |
| PII model and training | KServe, Data Science Pipelines, Tekton | Needs OpenShift AI and storage; `model_training` is switched off |

One platform change was made for this: a demo's namespace may now carry traffic between its own pods, because a demo
made of several services needs it. Egress to anything outside the namespace is unchanged.
