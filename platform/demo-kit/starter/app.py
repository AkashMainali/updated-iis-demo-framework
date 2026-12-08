"""A starting point for a demo app. Standard library only, so it builds in seconds.

Replace the form and the prompt with your demo. Keep two things:
  1. Every model call goes through iis_client.chat(), naming the feature and the data class.
  2. Only call features and data classes that your manifest (demos/<name>/demo.yml) declares.
"""
import html
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

import iis_client

PORT = int(os.environ.get("PORT", "8080"))
TITLE = os.environ.get("IIS_APP_TITLE", iis_client.APP_NAME)

PAGE = """<!doctype html><meta charset="utf-8"><title>{title}</title>
<style>body{{font:16px system-ui;max-width:42rem;margin:3rem auto;padding:0 1rem}}
textarea{{width:100%;height:7rem}}.err{{color:#a03030}}.ok{{white-space:pre-wrap;background:#f4f4f0;padding:1rem}}</style>
<h1>{title}</h1>
<form method="post" action="/ask"><p><textarea name="q" placeholder="Ask something">{q}</textarea></p>
<button>Ask</button></form>{result}"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, body, status=200):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        if self.path == "/healthz":
            return self._send("ok")
        self._send(PAGE.format(title=html.escape(TITLE), q="", result=""))

    def do_POST(self):  # noqa: N802
        size = int(self.headers.get("Content-Length", 0))
        q = parse_qs(self.rfile.read(size).decode()).get("q", [""])[0]
        # The signed-in user's token reaches the app from the platform's sign-in layer.
        token = self.headers.get("X-Forwarded-Access-Token")
        try:
            # YOUR DEMO: change the feature, the data class and the prompt. They must match demos/<name>/demo.yml.
            answer = iis_client.chat(q, feature="example_feature", data_class="tokenized", user_token=token)
            result = '<h2>Answer</h2><div class="ok">%s</div>' % html.escape(answer)
        except iis_client.GatewayRefused as err:
            result = '<h2>Refused by the gateway</h2><p class="err">%s</p>' % html.escape(str(err))
        self._send(PAGE.format(title=html.escape(TITLE), q=html.escape(q), result=result))


if __name__ == "__main__":
    print("Serving on port %d, gateway %s" % (PORT, iis_client.GATEWAY_URL), flush=True)
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
