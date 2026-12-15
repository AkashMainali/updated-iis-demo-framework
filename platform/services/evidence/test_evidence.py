"""Offline tests: run with  pytest -q  in this folder. Reads the real policy files; uses a throwaway SQLite database."""
import json
import os
import time

import pytest

HERE = os.path.dirname(__file__)
os.environ.update(IIS_POLICY_PATH=os.path.join(HERE, "..", "..", "policy"), IIS_EVIDENCE_DB_URL="sqlite:///:memory:",
                  IIS_TRUST_CALLER_HEADERS="true", IIS_UI_CLIENT_ID="audit-dashboard")

from fastapi.testclient import TestClient  # noqa: E402

import api  # noqa: E402
import audit  # noqa: E402
import common  # noqa: E402
import hr  # noqa: E402
import queries  # noqa: E402

A, AU, H = TestClient(api.app), TestClient(audit.app), TestClient(hr.app)


def who(name, *roles):
    return {"x-test-user": name, "x-test-roles": ",".join(roles)}


def stamp(hours_ago):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - hours_ago * 3600))


@pytest.fixture(scope="module", autouse=True)
def records():
    common.db.run("CREATE TABLE audit_records (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT, caller TEXT, role TEXT, data_class TEXT, "
                  "rails_fired TEXT, decision TEXT, destination TEXT, tokens INTEGER, latency_ms INTEGER)")
    rows = [(1, "amboy", "app", "tokenized", [], "allow", "external-frontier", 200, 900),
            (2, "amboy", "app", "tokenized", [], "allow", "external-frontier", 100, 1100),
            (3, "amboy", "app", "tokenized", ["pii"], "block:held_for_review", "none", 0, 40),
            (5, "amboy", "app", "tokenized", [{"check": "prompt_injection", "direction": "inbound", "action": "block", "detail": ["ignore SSN 900-12-3456"]}], "block:guardrail_blocked", "none", 0, 35),
            (30, "casey", "user", "restricted", ["screening"], "intake:held_for_review", "intake-agent", 3, 0),
            (50 * 24, "amboy", "app", "tokenized", [], "allow", "external-frontier", 999, 500)]  # older than a week
    for h, caller, role, klass, rails, decision, dest, tokens, lat in rows:
        common.db.run("INSERT INTO audit_records (timestamp, caller, role, data_class, rails_fired, decision, destination, tokens, latency_ms) "
                      "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)", (stamp(h), caller, role, klass, json.dumps(rails), decision, dest, tokens, lat))


def test_the_auditor_sees_who_asked_and_what_was_decided():
    j = A.get("/api/summary?days=7", headers=who("avery", "auditor")).json()
    assert j["total"] == 5  # the old record is outside the week
    assert j["outcomes"] == {"allowed": 2, "held": 2, "refused": 1} or j["outcomes"]["allowed"] == 2
    assert j["outcomes"]["held"] == 2 and j["outcomes"]["refused"] == 1
    assert {r["rail"] for r in j["rails"]} == {"pii", "prompt_injection", "screening"}
    recs = A.get("/api/records?days=7&caller=casey", headers=who("avery", "auditor")).json()["records"]
    assert [r["decision"] for r in recs] == ["intake:held_for_review"] and recs[0]["outcome"] == "held"


def test_nobody_else_can_open_the_audit_data():
    for name, role in (("casey", "user"), ("riley", "reviewer"), ("sam", "hr"), ("jordan", "banker")):
        assert A.get("/api/records", headers=who(name, role)).status_code == 403
        assert A.get("/api/summary", headers=who(name, role)).status_code == 403
    assert A.get("/api/records").status_code == 401


def test_hr_sees_counts_only():
    j = H.get("/api/usage?days=7", headers=who("sam", "hr")).json()
    # 5 seeded records, plus one record written when the auditor's test opened the list (tokens 0)
    assert j["requests"] >= 5 and j["tokens"] == 303 and j["active_callers"] >= 2
    amboy = next(c for c in j["callers"] if c["caller"] == "amboy")
    assert amboy["requests"] == 4 and amboy["tokens"] == 300 and amboy["avg_latency_ms"] > 0
    text = json.dumps(j)
    for hidden in ("rails", "held_for_review", "guardrail_blocked", "prompt_injection", "decision"):
        assert hidden not in text
    assert H.get("/api/records", headers=who("sam", "hr")).status_code == 404  # the HR screen has no audit route at all
    assert H.get("/api/usage", headers=who("casey", "user")).status_code == 403


def test_the_usage_data_is_open_to_the_auditor_but_the_api_serves_both():
    assert A.get("/api/usage", headers=who("avery", "auditor")).status_code == 200
    assert A.get("/api/usage", headers=who("sam", "hr")).status_code == 200


def test_opening_the_records_is_itself_recorded():
    n = len(common.records_since(stamp(1)))
    AU.get("/api/records", headers=who("avery", "auditor"))
    rows = common.records_since(stamp(1))
    assert len(rows) == n + 1 and rows[0]["decision"] == "audit:viewed_records" and rows[0]["caller"] == "avery"


def test_screens_and_sign_in_settings_are_served():
    assert "Audit" in AU.get("/").text and "Usage" in H.get("/").text
    assert AU.get("/config.json").json()["client_id"] == "audit-dashboard"
    assert AU.get("/static/shared.js").status_code == 200 and AU.get("/fonts/inter-latin-wght-normal.woff2").status_code == 200


def test_outcomes_are_named_in_plain_words():
    assert [queries.outcome(d) for d in ("allow", "block:guardrail_blocked", "block:held_for_review", "error:429", "reveal:revealed")] == \
        ["allowed", "refused", "held", "error", "activity"]


def test_a_guardrail_hit_is_shown_by_name_and_never_with_its_detail():
    # the gateways record each hit as an object whose detail can quote the text that tripped it
    j = AU.get("/api/records?days=7", headers=who("avery", "auditor")).json()
    hit = next(r for r in j["records"] if r["decision"] == "block:guardrail_blocked")
    assert hit["rails_fired"] == ["prompt_injection"]
    assert "900-12-3456" not in AU.get("/api/records?days=7", headers=who("avery", "auditor")).text
    assert AU.get("/api/summary?days=7", headers=who("avery", "auditor")).status_code == 200
