"""Offline tests: run with  pytest -q  in this folder. Reads the real policy files; uses a throwaway SQLite database."""
import json
import os
import tempfile

import pytest
import yaml

HERE = os.path.dirname(__file__)
APPS = tempfile.mkdtemp()
with open(os.path.join(APPS, "demo.yml"), "w") as fh:
    yaml.safe_dump({"app": {"name": "demo", "reads_from": "approved_catalog", "data_classes": ["public", "tokenized"]}}, fh)
with open(os.path.join(APPS, "other.yml"), "w") as fh:
    yaml.safe_dump({"app": {"name": "other", "reads_from": "approved_catalog", "data_classes": ["public"]}}, fh)
with open(os.path.join(APPS, "raw.yml"), "w") as fh:
    yaml.safe_dump({"app": {"name": "raw", "reads_from": "raw_sources", "data_classes": ["tokenized"]}}, fh)
os.environ.update(IIS_POLICY_PATH=os.path.join(HERE, "..", "..", "policy"), IIS_APPS_PATH=APPS,
                  IIS_DATA_DB_URL="sqlite:///:memory:", IIS_TRUST_CALLER_HEADERS="true", IIS_TOKEN_KEY="test-key")

from fastapi.testclient import TestClient  # noqa: E402

import catalog  # noqa: E402
import common  # noqa: E402
import intake  # noqa: E402
import review  # noqa: E402
import screening  # noqa: E402

common.ensure_schema()
I, R, C = TestClient(intake.app), TestClient(review.app), TestClient(catalog.app)


def who(name, *roles):
    return {"x-test-user": name, "x-test-roles": ",".join(roles)}


CSV = (b"borrower,note\n"
       b"Jane Roe,SSN 900-12-3456 phone (732) 555-0142 email jane.roe@example.com\n"
       b"Acme,card 4111 1111 1111 1111 at 12 Main Street\n"
       b"Totals,assets 1482000000 and ratio 12.5%\n")


def upload(name="jordan", role="user", filename="loans.csv", data=CSV):
    return I.post("/intake", headers=who(name, role), files={"file": (filename, data)}, data={"data_class": "restricted"})


def test_screening_replaces_every_kind_of_value_and_keeps_money_figures():
    r = upload()
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "pending_review" and body["flagged"]
    assert {"US_SSN", "PHONE", "EMAIL", "CREDIT_CARD", "ADDRESS"} <= set(body["entities_tokenized"])
    text = R.get("/api/items/" + body["item_id"], headers=who("riley", "reviewer")).json()["tokenized_text"]
    for raw in ("900-12-3456", "555-0142", "jane.roe@example.com", "4111 1111 1111 1111", "12 Main Street"):
        assert raw not in text
    assert "1482000000" in text and "12.5%" in text


def test_same_value_gets_the_same_token_and_tokens_are_not_tokenized_again():
    a, _ = screening.screen("call (732) 555-0142")
    b, _ = screening.screen("again (732) 555-0142")
    assert a.split("call ")[1] == b.split("again ")[1]
    c, counts = screening.screen(a)
    assert c == a and counts == {}


def test_a_number_that_fails_the_card_check_is_not_a_card():
    _, counts = screening.screen("reference 1234 5678 9012 3456")
    assert "CREDIT_CARD" not in counts


def test_upload_rights_and_accepted_sources():
    assert I.post("/intake", headers=who("audrey", "auditor"), files={"file": ("a.csv", b"x")}).status_code == 403
    assert I.post("/intake", files={"file": ("a.csv", b"x")}).status_code == 401
    assert I.post("/intake", headers=who("jordan", "user"), files={"file": ("a.exe", b"x")}).status_code == 415


def test_only_a_reviewer_reviews_and_nobody_reviews_their_own_upload():
    item = upload("sam", "reviewer").json()["item_id"]
    assert R.get("/api/items", headers=who("jordan", "user")).status_code == 403
    own = R.post("/api/items/%s/decision" % item, headers=who("sam", "reviewer"), json={"decision": "approve_tokenized"})
    assert own.status_code == 403
    bad = R.post("/api/items/%s/decision" % item, headers=who("riley", "reviewer"), json={"decision": "publish"})
    assert bad.status_code == 400


def test_approved_items_reach_the_catalog_with_provenance_and_rejected_ones_do_not():
    ok = upload("jordan", "user").json()["item_id"]
    no = upload("jordan", "user", "other.csv").json()["item_id"]
    held = upload("jordan", "user", "held.csv").json()["item_id"]
    assert R.post("/api/items/%s/decision" % ok, headers=who("riley", "reviewer"),
                  json={"decision": "approve_tokenized", "permissions": {"apps": ["demo"], "roles": ["user"]}}).json()["status"] == "approved"
    assert R.post("/api/items/%s/decision" % no, headers=who("riley", "reviewer"),
                  json={"decision": "reject", "reason": "not needed"}).json()["status"] == "rejected"
    assert R.post("/api/items/%s/decision" % ok, headers=who("avery", "reviewer"),
                  json={"decision": "reject"}).status_code == 409  # already decided
    ids = [e["id"] for e in C.get("/catalog", headers={"x-iis-app": "demo"}).json()["entries"]]
    assert ok in ids and no not in ids and held not in ids
    e = C.get("/catalog/" + ok, headers={"x-iis-app": "demo"}).json()
    assert e["provenance"]["approved_by"] == "riley" and e["provenance"]["submitted_by"] == "jordan"
    assert "900-12-3456" not in e["tokenized_text"] and e["data_class"] == "tokenized"


def test_the_catalog_checks_the_app_and_the_person():
    ok = upload("jordan", "user", "perm.csv").json()["item_id"]
    R.post("/api/items/%s/decision" % ok, headers=who("riley", "reviewer"),
           json={"decision": "approve_tokenized", "permissions": {"apps": ["demo"], "roles": ["banker"]}})
    assert ok not in [e["id"] for e in C.get("/catalog", headers={"x-iis-app": "other"}).json()["entries"]]  # not its class or app
    assert C.get("/catalog/" + ok, headers={"x-iis-app": "other"}).status_code == 404
    assert C.get("/catalog", headers={"x-iis-app": "raw"}).status_code == 403  # does not read from the catalog
    assert ok in [e["id"] for e in C.get("/catalog", headers=who("bea", "banker")).json()["entries"]]
    assert ok not in [e["id"] for e in C.get("/catalog", headers=who("jordan", "user")).json()["entries"]]
    assert C.get("/catalog").status_code == 401


def test_reveal_needs_the_role_and_a_reason_and_returns_the_real_value(capsys):
    item = upload("jordan", "user", "reveal.csv").json()["item_id"]
    text = R.get("/api/items/" + item, headers=who("riley", "reviewer")).json()["tokenized_text"]
    token = [t for t in text.replace(",", " ").split() if t.startswith("[EMAIL:")][0].rstrip("]") + "]"
    token = token[token.index("[EMAIL:"):]
    assert R.post("/api/reveal", headers=who("jordan", "user"), json={"token": token, "reason": "x"}).status_code == 403
    assert R.post("/api/reveal", headers=who("riley", "reviewer"), json={"token": token, "reason": " "}).status_code == 400
    assert R.post("/api/reveal", headers=who("riley", "reviewer"), json={"token": "[EMAIL:000000000000]", "reason": "x"}).status_code == 404
    got = R.post("/api/reveal", headers=who("riley", "reviewer"), json={"token": token, "reason": "loan review"})
    assert got.json()["value"] == "jane.roe@example.com"
    log = capsys.readouterr().out
    assert "reveal:revealed" in log and "jane.roe@example.com" not in log  # recorded, and never the value


def test_a_reviewer_can_add_a_rule_and_the_next_upload_is_screened_by_it():
    assert "ACCOUNT" not in screening.screen("loan ACCT-123456")[1]
    item = upload("jordan", "user", "rule.csv").json()["item_id"]
    r = R.post("/api/items/%s/decision" % item, headers=who("riley", "reviewer"),
               json={"decision": "add_rule", "rule_pattern": r"ACCT-\d{6}", "rule_entity": "ACCOUNT"})
    assert r.status_code == 200 and r.json()["rule_added"]
    assert screening.screen("loan ACCT-123456")[1] == {"ACCOUNT": 1}
    bad = R.post("/api/items/%s/decision" % item, headers=who("riley", "reviewer"), json={"decision": "add_rule", "rule_pattern": "("})
    assert bad.status_code == 400


def test_screen_endpoint_flags_a_request_without_keeping_it():
    r = I.post("/screen", headers=who("jordan", "user"), json={"text": "Call Jane at (732) 555-0142 about the loan"}).json()
    assert r["flagged"] and "555-0142" not in r["tokenized_text"] and r["entities"] == {"PHONE": 1}
    assert I.post("/screen", headers={"x-iis-app": "demo"}, json={"text": "clean text"}).json()["flagged"] is False


def test_the_screening_step_refuses_to_run_without_its_key(monkeypatch):
    monkeypatch.delenv("IIS_TOKEN_KEY")
    with pytest.raises(RuntimeError):
        screening.screen("call (732) 555-0142")


def test_a_held_prompt_reaches_the_reviewer_but_not_the_catalog():
    gw = {"x-iis-platform": "user-gateway"}
    body = {"text": "Client SSN is 900-12-3456, balance 1482000000", "app": "demo", "feature": "chat", "rails_fired": ["pii_in_prompt"]}
    assert I.post("/hold", json=body, headers=who("casey", "user")).status_code == 403  # people and other apps cannot hold
    r = I.post("/hold", json=body, headers=gw)
    assert r.status_code == 200 and r.json()["entities_tokenized"].get("US_SSN") == 1
    item = r.json()["item_id"]
    q = R.get("/api/items", headers=who("riley", "reviewer")).json()["items"]
    row = next(i for i in q if i["id"] == item)
    assert row["scope"] == "flagged_requests" and row["submitted_by"] == "app:demo" and row["filename"] == "Prompt from demo (chat)"
    text = R.get("/api/items/" + item, headers=who("riley", "reviewer")).json()["tokenized_text"]
    assert "900-12-3456" not in text and "1482000000" in text
    d = R.post("/api/items/%s/decision" % item, headers=who("riley", "reviewer"), json={"decision": "approve_tokenized"})
    assert d.status_code == 200 and d.json()["status"] == "approved"
    assert C.get("/catalog/" + item, headers=who("jordan", "user")).status_code == 404  # a prompt is not catalog content
