# Amboy walkthrough: five people, one platform

About 6 minutes. Open the app in a private window. Passwords are in `platform/secrets/demo-users.txt` (never shared in chat or slides).

URL: `https://amboy.apps.iis-demo.iisdemolab.click`
Starting the cluster first? See `docs/OPERATIONS.md`: `power.yml -e power_state=running` also approves the node certificates and waits until the cluster is usable.
Before the first run, open the Keycloak address once and accept its certificate warning.

| Person | Keycloak role | What Amboy lets them do |
|---|---|---|
| casey | user | Upload, compare, chat. Sees tokens, never real NPI. |
| riley | reviewer | Everything casey can, plus **Reveal** of a sealed value. |
| avery | auditor | Governance page (audit trail). |
| jordan | banker | Signs in to Keycloak, refused by Amboy. |
| sam | hr | Signs in to Keycloak, refused by Amboy. |

## 1. casey: the everyday user (about 2 min)
1. Sign in as `casey`. The top bar shows `npi-user` only.
2. Open the Amboy 2024 to 2025 comparison. Ask a question in the chat.
3. Point out: the answer quotes figures from the reports, and every figure is checked against the data before it is shown.
4. Point out: customer details appear as tokens, not real values.
5. Try **Reveal** on a token. It is refused. (To confirm on first run.)

## 2. riley: the reviewer (about 1 min)
1. Sign out, sign in as `riley`. The top bar shows `npi-user` and `npi-reveal`.
2. Reveal the same token. It works, and the reveal is recorded.

## 3. avery: the auditor (about 1 min)
1. Sign out, sign in as `avery`. The top bar shows `npi-audit` and a **Governance** link.
2. Open Governance. Show the trail: ingest, retrieve, reveal, model call.
3. Point out: casey's refused reveal and riley's allowed one are both in the trail. (To confirm on first run.)

## 4. jordan and sam: valid account, wrong role (about 1 min)
1. Sign out, sign in as `jordan`. Keycloak accepts the login; Amboy shows that this account's role is not accepted here.
2. Same for `sam`.
3. Point out: signing in proves who you are, not what you may do. The app decides by role.

## 5. What the platform did (about 1 min)
Every model call went through the user gateway: app check, quota, provider key held by the platform, and an evidence record written. Show a record with `oc exec` into the evidence database, or the evidence dashboard once it exists.

## Reset between runs
`bash demos/amboy/demo-reset.sh`, then `bash demos/amboy/tests/e2e.sh` to confirm it is green.

## Known gaps to avoid on stage
- Browser warns about the certificate until a real one is in place.
- Vault keeps its data on a volume and unseals itself after a restart, so tokens survive. The unseal key sits on the same volume (demo only).
- Streaming answers arrive all at once.
