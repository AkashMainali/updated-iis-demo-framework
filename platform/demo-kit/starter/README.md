# Your demo

- `app.py`: the app. Change the form and the prompt; keep the call through `iis_client.chat()`.
- `iis_client.py`: how the app talks to the gateway. Leave it as it is.
- `Dockerfile`: how it is built on the cluster. Leave it unless you need more packages.

The manifest next to this folder (`../demo.yml`) says what the app is allowed to do. Run `./iis dev <name>` to try it
locally against a stand-in gateway that applies the same rules, then `./iis up <name>` to put it on the cluster.
