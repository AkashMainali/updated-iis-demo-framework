"""What both dashboards share: the sign-in settings, the static files and the fonts."""
import os

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

import common

UI = os.path.join(os.path.dirname(__file__), "ui")


def make(title, page):
    app = FastAPI(title=title)

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.get("/")
    def screen():
        return FileResponse(os.path.join(UI, page))

    @app.get("/config.json")
    def config():
        return {"issuer": common.OIDC_ISSUER, "client_id": os.environ.get("IIS_UI_CLIENT_ID", "")}

    return app


def mount_static(app):
    app.mount("/fonts", StaticFiles(directory=os.path.join(UI, "fonts"), check_dir=False), name="fonts")
    app.mount("/static", StaticFiles(directory=UI, check_dir=False), name="static")
