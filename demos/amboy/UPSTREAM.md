# Where the Amboy code comes from

Copied unchanged from the `amboy-baremetal/` and `amboy-aws/` folders of the company-demos Amboy work, kept side by
side so the scripts' `../amboy-baremetal` paths still work. This folder is a standalone copy and is not connected to
any repository.

- `upstream/amboy-baremetal/`: the app (UI, privacy gateway, metrics engine, agent, PII model, pipelines) and its tests.
- `upstream/amboy-aws/`: the AWS overlay and deploy scripts for the ai-demo-stack-aws platform.
- `demo.yml`: what this framework's platform needs to know about Amboy (roles, data classes, model calls, quotas).

Treat the upstream folders as read-only so they stay identical to the originals.
