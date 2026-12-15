"""approved-catalog: the last stage. Apps read only from here, never from raw sources.

  GET /catalog          entries the caller may read (data class and permissions are checked)
  GET /catalog/{id}     one entry with its provenance
An app is recognised by its namespace and must declare reads_from: approved_catalog and the entry's data class.
A signed-in person needs a role the entry lists.
"""
import json
import time

from fastapi import FastAPI, HTTPException, Request

import common

app = FastAPI(title="approved-catalog")
common.SERVICE = "approved-catalog"


@app.on_event("startup")
def startup():
    common.ensure_schema()


@app.get("/healthz")
def healthz():
    return {"ok": True}


async def _allowed(request):
    """Returns (caller name, caller role, can_read(entry))."""
    app_ = await common.calling_app(request)
    if app_:
        if app_.get("reads_from") != "approved_catalog":
            raise HTTPException(403, "this app does not declare reads_from: approved_catalog")

        def can(e):
            perms = json.loads(e["permissions"])
            return e["data_class"] in app_.get("data_classes", []) and (not perms.get("apps") or app_["name"] in perms["apps"])
        return app_["name"], "app", can
    who = common.person(request)
    if not who.roles:
        raise HTTPException(403, "no role")

    def can(e):
        return bool(set(json.loads(e["permissions"]).get("roles", [])) & set(who.roles))
    return who.name, who.role, can


def _out(e, full):
    o = {"id": e["item_id"], "title": e["title"], "data_class": e["data_class"], "approved_by": e["approved_by"],
         "approved_at": e["approved_at"], "provenance": json.loads(e["provenance"]),
         "permissions": json.loads(e["permissions"])}
    if full:
        o["tokenized_text"] = e["tokenized_text"]
    return o


@app.get("/catalog")
async def listing(request: Request):
    t0 = time.time()
    name, role, can = await _allowed(request)
    rows = [e for e in common.db.run("SELECT * FROM catalog_entries ORDER BY approved_at") if can(e)]
    common.evidence(name, role, "tokenized", "catalog:list", len(rows), [], t0)
    return {"entries": [_out(e, False) for e in rows]}


@app.get("/catalog/{entry_id}")
async def entry(entry_id: str, request: Request):
    t0 = time.time()
    name, role, can = await _allowed(request)
    rows = common.db.run("SELECT * FROM catalog_entries WHERE item_id=%s", (entry_id,))
    if not rows or not can(rows[0]):
        common.evidence(name, role, "tokenized", "block:catalog_not_allowed", 0, [], t0)
        raise HTTPException(404, "no such entry, or you may not read it")
    common.evidence(name, role, "tokenized", "catalog:read", 1, [], t0)
    return _out(rows[0], True)
