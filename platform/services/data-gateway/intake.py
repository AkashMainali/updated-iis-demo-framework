"""intake-agent: the screening stage of the data gateway.

  POST /intake   a user uploads a file. Personal data is replaced by tokens, the tokenized text is held for a reviewer
                 (policy: screening.flag_to_review). The original is never stored.
  POST /screen   screens a piece of text (a user request, for example) and says what was found. Nothing is stored
                 except the tokens, so a later step can hold a flagged request for review.
"""
import json
import time

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel

import common
import screening

app = FastAPI(title="intake-agent")
common.SERVICE = "intake-agent"


@app.on_event("startup")
def startup():
    common.ensure_schema()


@app.get("/healthz")
def healthz():
    return {"ok": True}


def stages():
    pol = common.load_policy()
    by = {s["name"]: s for s in pol.get("data_gateway_stages", [])}
    return by.get("sources", {}).get("accepts", []), by.get("screening", {})


@app.post("/intake")
async def intake(request: Request, file: UploadFile = File(...), source: str = Form(""), data_class: str = Form("restricted")):
    t0 = time.time()
    who = common.person(request, need="can_upload_data")
    accepts, stage = stages()
    kind = screening.source_kind(file.filename, source, accepts)
    if not kind:
        common.evidence(who.name, who.role, data_class, "block:source_not_accepted", t0=t0)
        raise HTTPException(415, "this source is not accepted; the data gateway takes: %s" % ", ".join(accepts))
    classes = [c["name"] for c in common.load_policy().get("data_classes", [])]
    if data_class not in classes:
        raise HTTPException(400, "unknown data class; use one of: %s" % ", ".join(classes))
    raw = await file.read()
    text = screening.extract_text(file.filename, raw)
    tokenized, counts = screening.screen(text)
    item = common.new_id()
    # Held for a reviewer whatever was found: the patterns cannot see every name, so a person decides.
    status = "pending_review"
    common.db.run(
        "INSERT INTO items (id, scope, source, filename, submitted_by, submitted_role, data_class, status, entities, "
        "tokenized_text, screening_version, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (item, "uploads", kind, file.filename, who.name, who.role, data_class, status, __import__("json").dumps(counts),
         tokenized, screening.SCREENING_VERSION, common.now()))
    common.evidence(who.name, who.role, data_class, "intake:held_for_review", sum(counts.values()), ["screening"], t0)
    return {"item_id": item, "status": status, "entities_tokenized": counts, "flagged": bool(counts),
            "message": "Screened and held for a reviewer. The original was not kept."}


class ScreenRequest(BaseModel):
    text: str
    scope: str = "flagged_requests"
    data_class: str = "restricted"


@app.post("/screen")
async def screen_text(req: ScreenRequest, request: Request):
    t0 = time.time()
    app_ = await common.calling_app(request)
    who = None if app_ else common.person(request)
    caller = app_["name"] if app_ else who.name
    tokenized, counts = screening.screen(req.text)
    common.evidence(caller, "app" if app_ else who.role, req.data_class, "screen:" + ("flagged" if counts else "clean"),
                    sum(counts.values()), ["screening"], t0)
    return {"flagged": bool(counts), "entities": counts, "tokenized_text": tokenized}


class HoldRequest(BaseModel):
    text: str
    app: str = ""
    feature: str = ""
    data_class: str = "restricted"
    rails_fired: list = []


@app.post("/hold")
async def hold(req: HoldRequest, request: Request):
    """The user-gateway sends a prompt that a guardrail flagged. Personal values are replaced by tokens and the prompt
    waits in the review queue (scope flagged_requests). Only the user-gateway may call this; the prompt is never sent on."""
    t0 = time.time()
    if not await common.from_user_gateway(request):
        raise HTTPException(403, "only the user-gateway can hold a request")
    if len(req.text) > 50000:
        raise HTTPException(413, "the request is too long to hold")
    tokenized, counts = screening.screen(req.text)
    item = common.new_id()
    label = "Prompt from %s" % (req.app or "an app") + (" (%s)" % req.feature if req.feature else "")
    common.db.run(
        "INSERT INTO items (id, scope, source, filename, submitted_by, submitted_role, data_class, status, entities, "
        "tokenized_text, screening_version, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (item, "flagged_requests", "chat", label, "app:" + (req.app or "unknown"), "app", req.data_class, "pending_review",
         json.dumps(counts), tokenized, screening.SCREENING_VERSION, common.now()))
    common.evidence("app:" + (req.app or "unknown"), "app", req.data_class, "hold:held_for_review", sum(counts.values()),
                    list(req.rails_fired) or ["screening"], t0)
    return {"item_id": item, "status": "pending_review", "entities_tokenized": counts}
