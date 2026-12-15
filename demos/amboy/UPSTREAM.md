# Where the Amboy code comes from

Copied from the `amboy-baremetal/` and `amboy-aws/` folders of the company-demos Amboy work, kept side by
side so the scripts' `../amboy-baremetal` paths still work. This folder is a standalone copy and is not connected to
any repository.

- `upstream/amboy-baremetal/`: the app (UI, privacy gateway, metrics engine, agent, PII model, pipelines) and its tests.
- `upstream/amboy-aws/`: the AWS overlay and deploy scripts for the ai-demo-stack-aws platform.
- `demo.yml`: what this framework's platform needs to know about Amboy (roles, data classes, model calls, quotas).

Treat the upstream folders as read-only, except for the patches listed below.

## Local patches to the copy in `upstream/`

| File | Change | Why |
|---|---|---|
| `app/compare_agent/grounding.py` | A figure written with a unit suffix (`$14.28M`, `1.05 billion`) now counts as grounded when it matches a tool-output figure to the precision written. Bare numbers still have to match exactly. | The model sometimes abbreviates real figures, and the guard flagged them as invented. |
| `web/src/store/auth.ts`, `web/src/pages/SignIn.tsx`, `web/src/App.tsx`, `web/Dockerfile` | Real sign-in through Keycloak (authorization code with PKCE) when `VITE_OIDC_ISSUER` is set at build time. Realm roles map to the UI's roles (`user`→`npi-user`, `reviewer`→`npi-reveal`, `auditor`→`npi-audit`); other roles are signed in but refused. Without the build argument the demo role picker remains. | The upstream UI had a role picker only; its Keycloak sign-in was not implemented. |
| `app/compare_agent/training.py` | The namespace of the model service comes from `AMBOY_ISVC_NAMESPACE` when set (two places). | The training pipeline runs in `iis-app-amboy-ci`, not next to the model. |
| `app/pipeline/npi_tagger_pipeline.py` | When `AMBOY_TRAIN_ENV_SECRET` is set, every task takes its `AMBOY_*` settings from that secret. | The task pods run in the pipelines namespace and must be told where the database, object store and model are. |
| `app/pipeline/compile.py` | Default address of the pipeline server is in `iis-app-amboy-ci`. | Same reason. |

Re-apply these patches if `upstream/` is refreshed from company-demos.

- `web/src/components/Markdown.tsx`: after stripping `[chunk:..]` markers, also remove the empty `( , , )` left when the model groups several markers in one bracket.
- `web/src/components/Markdown.tsx`: also tidy stray commas left behind (`,,,.`).
- `web/src/components/InsightCharts.tsx`, `web/src/components/DocCompareCharts.tsx`: Movers charts keep metric names in their own column so negative bars and value labels no longer overlap; A/B bars show units the same way as the tiles (`$1046.5M`, not `1046.5$M`).
- `web/src/components/Layout.tsx`: the header shows one role label (tooltip lists the roles) instead of every raw role name.
- `web/src/pages/Governance.tsx`: plain column names and a colour-coded result.
- `web/src/pages/SignIn.tsx`: removed the stale "realm isn't provisioned" sentence from the demo role picker.
- `web/src/main.tsx`, `web/src/styles/index.css`, `web/tailwind.config.js`, `web/package.json`: Inter, Source Serif 4 and JetBrains Mono ship inside the app (npm `@fontsource*` packages) so the UI looks the same with no internet.
