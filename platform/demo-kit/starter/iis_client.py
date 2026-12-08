"""Tiny client for the platform's user gateway. Standard library only.

Every model call an app makes goes through here, and every call says which feature it belongs to and which
data class it sends. The gateway checks that against the app's manifest (demos/<name>/demo.yml) and the policy, so a
call the manifest does not declare is refused. The app never holds a model key and never names a model.

Settings come from the environment (the platform sets them in the cluster; ./iis dev sets them locally):
  IIS_GATEWAY_URL   where the user gateway is (default: the local mock gateway)
  IIS_APP_NAME      this app's name, the same as in its manifest
"""
import json
import os
import urllib.error
import urllib.request

GATEWAY_URL = os.environ.get("IIS_GATEWAY_URL", "http://localhost:8099").rstrip("/")
APP_NAME = os.environ.get("IIS_APP_NAME", "example-app")


class GatewayRefused(Exception):
    """The gateway said no. The message says which rule and what to change."""

    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code = status, code


def chat(prompt, feature, data_class, capability="chat", user_token=None, system=None):
    """Ask the model for an answer, through the gateway. Returns the answer text.

    feature     a feature name from the manifest
    data_class  the data class of what you are sending: public, tokenized, ... (see policy/data-classes.yml)
    capability  chat (default), vision, embeddings, speech, video ...
    user_token  the signed-in user's token, passed through so the gateway knows who is asking
    """
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    headers = {
        "Content-Type": "application/json",
        "X-IIS-App": APP_NAME,
        "X-IIS-Feature": feature,
        "X-IIS-Data-Class": data_class,
        "X-IIS-Capability": capability,
    }
    if user_token:
        headers["Authorization"] = "Bearer " + user_token
    req = urllib.request.Request(
        GATEWAY_URL + "/v1/chat/completions",
        data=json.dumps({"model": "default", "messages": messages}).encode(),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = json.load(resp)
    except urllib.error.HTTPError as err:
        try:
            info = json.load(err)["error"]
        except Exception:  # not a gateway answer
            info = {"code": "gateway_error", "message": "The gateway returned HTTP %d." % err.code}
        raise GatewayRefused(err.code, info.get("code", "refused"), info.get("message", "Refused.")) from None
    return body["choices"][0]["message"]["content"]
