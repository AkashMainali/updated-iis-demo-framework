# Demos

One folder per demo, each with `demo.yml` (the manifest) and `app/` (the source). Create a new one with
`./iis new <name>` from the repository root. See [../docs/ADD_A_DEMO.md](../docs/ADD_A_DEMO.md).

| Demo | State |
|---|---|
| `amboy` | Enabled. The real Amboy app (NPI-safe report comparison) with its source in `amboy/upstream/`. Registered with the gateways; not deployed by `./iis up` yet, see `amboy/README.md`. |
| `flagstar-pitchbook` | Enabled. Flagstar Banker Workbench; the "My playbook" feature is switched off until an in-bank model exists. |
| `pitch-video` | Switched off. Follow-on that depends on `flagstar-pitchbook`. |

`flagstar-pitchbook` and `pitch-video` have no app source yet; they register with the gateways only (`image` is empty).
