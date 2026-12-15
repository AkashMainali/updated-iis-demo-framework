"""review-queue: the review stage. A reviewer sees only tokenized text and decides.

  GET  /api/items                 items waiting (or all, with ?status=)
  GET  /api/items/{id}            one item's tokenized text
  POST /api/items/{id}/decision   approve_tokenized | reject | add_rule  (needs can_review_data)
  POST /api/reveal                read one masked value back (needs can_reveal_masked_values), a reason is required,
                                  and every reveal is recorded
  GET  /                          the reviewer screen
"""
import json
import os
import re
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import common
import screening

app = FastAPI(title="review-queue")
common.SERVICE = "review-queue"
UI = os.path.join(os.path.dirname(__file__), "ui", "review.html")
# Fonts ship inside the image, so the screen looks the same with no internet access.
app.mount("/fonts", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "ui", "fonts"), check_dir=False), name="fonts")


@app.on_event("startup")
def startup():
    common.ensure_schema()


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/")
def screen():
    return FileResponse(UI)


@app.get("/config.json")
def config():
    return {"issuer": common.OIDC_ISSUER, "client_id": os.environ.get("IIS_UI_CLIENT_ID", "review-queue")}


def _row(r, full=False):
    out = {k: r[k] for k in ("id", "scope", "source", "filename", "submitted_by", "data_class", "status", "created_at",
                              "decided_by", "decided_at", "decision", "decision_reason")}
    out["entities"] = json.loads(r["entities"])
    if full:
        out["tokenized_text"] = r["tokenized_text"]
    return out


@app.get("/api/items")
def items(request: Request, status: str = "pending_review"):
    common.person(request, need="can_review_data")
    rows = common.db.run("SELECT * FROM items WHERE status=%s ORDER BY created_at", (status,))
    return {"items": [_row(r) for r in rows]}


@app.get("/api/items/{item_id}")
def item(item_id: str, request: Request):
    common.person(request, need="can_review_data")
    rows = common.db.run("SELECT * FROM items WHERE id=%s", (item_id,))
    if not rows:
        raise HTTPException(404, "no such item")
    return _row(rows[0], full=True)


class Decision(BaseModel):
    decision: str
    reason: str = ""
    rule_pattern: str = ""
    rule_entity: str = "ACCOUNT"
    permissions: dict = {}


@app.post("/api/items/{item_id}/decision")
def decide(item_id: str, d: Decision, request: Request):
    t0 = time.time()
    who = common.person(request, need="can_review_data")
    stage = next((s for s in common.load_policy().get("data_gateway_stages", []) if s["name"] == "review"), {})
    if d.decision not in stage.get("decisions", []):
        raise HTTPException(400, "decision must be one of: %s" % ", ".join(stage.get("decisions", [])))
    rows = common.db.run("SELECT * FROM items WHERE id=%s", (item_id,))
    if not rows:
        raise HTTPException(404, "no such item")
    it = rows[0]
    if it["status"] != "pending_review":
        raise HTTPException(409, "this item was already decided (%s)" % it["status"])
    if it["submitted_by"] == who.name:
        raise HTTPException(403, "a person cannot review their own upload")
    if d.decision == "add_rule":
        if not d.rule_pattern:
            raise HTTPException(400, "add_rule needs rule_pattern")
        try:
            re.compile(d.rule_pattern)
        except re.error as exc:
            raise HTTPException(400, "rule_pattern is not a valid pattern: %s" % exc)
        common.db.run("INSERT INTO screening_rules (id, pattern, entity_type, added_by, created_at) VALUES (%s,%s,%s,%s,%s)",
                      (common.new_id(), d.rule_pattern, d.rule_entity, who.name, common.now()))
        # Screen the item again with the new rule; it stays in the queue for a decision.
        redo, _ = screening.screen(it["tokenized_text"])
        common.db.run("UPDATE items SET tokenized_text=%s WHERE id=%s", (redo, item_id))
        common.evidence(who.name, who.role, it["data_class"], "review:add_rule", 0, ["screening"], t0)
        return {"item_id": item_id, "status": "pending_review", "rule_added": True}
    status = "approved" if d.decision == "approve_tokenized" else "rejected"
    common.db.run("UPDATE items SET status=%s, decided_at=%s, decided_by=%s, decision=%s, decision_reason=%s WHERE id=%s",
                  (status, common.now(), who.name, d.decision, d.reason, item_id))
    if status == "approved" and it["scope"] == "uploads":
        # Approved uploads is catalogued as tokenized data, with where it came from and who may read it.
        prov = {"source": it["source"], "filename": it["filename"], "submitted_by": it["submitted_by"],
                "screening_version": it["screening_version"], "approved_by": who.name,
                "entities_tokenized": json.loads(it["entities"])}
        perms = d.permissions or {"apps": [], "roles": ["user", "banker", "reviewer"]}
        common.db.run(
            "INSERT INTO catalog_entries (item_id, title, tokenized_text, data_class, provenance, permissions, approved_by, "
            "approved_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (item_id) DO NOTHING",
            (item_id, it["filename"] or it["id"], it["tokenized_text"], "tokenized", json.dumps(prov), json.dumps(perms),
             who.name, common.now()))
    common.evidence(who.name, who.role, it["data_class"], "review:" + d.decision, 0, [], t0)
    return {"item_id": item_id, "status": status}


class Reveal(BaseModel):
    token: str
    reason: str


@app.post("/api/reveal")
def reveal(r: Reveal, request: Request):
    t0 = time.time()
    who = common.person(request, need="can_reveal_masked_values")
    if not r.reason.strip():
        raise HTTPException(400, "a reason is required and is recorded")
    rows = common.db.run("SELECT ciphertext FROM token_vault WHERE token=%s", (r.token,))
    if not rows:
        common.evidence(who.name, who.role, "restricted", "reveal:not_found", t0=t0)
        raise HTTPException(404, "no value on file for that token")
    try:
        value = screening.unseal(rows[0]["ciphertext"])
    except Exception:
        common.evidence(who.name, who.role, "restricted", "reveal:cannot_decrypt", t0=t0)
        raise HTTPException(500, "the stored value cannot be decrypted with the current key")
    common.evidence(who.name, who.role, "restricted", "reveal:revealed", 1, ["reveal_gate"], t0)
    return {"token": r.token, "value": value}
