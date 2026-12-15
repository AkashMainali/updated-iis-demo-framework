"""Shared code for the evidence plane (evidence-api, audit-dashboard, hr-dashboard).

  policy     /etc/iis-policy (access.yml, audit.yml) says who may see what; nothing about roles is written in code
  database   the evidence database (audit_records, one row per request); SQLite in tests
  sign-in    a Keycloak bearer token, checked against the realm's keys, gives the person and the role
  these services only read the table, apart from one record when an auditor opens the list of records
"""
import json
import os
import sqlite3
import time

import yaml
from fastapi import HTTPException, Request

POLICY_PATH = os.environ.get("IIS_POLICY_PATH", "/etc/iis-policy")
OIDC_ISSUER = os.environ.get("IIS_OIDC_ISSUER", "")
OIDC_JWKS_URL = os.environ.get("IIS_OIDC_JWKS_URL", "")
TRUST_HEADERS = os.environ.get("IIS_TRUST_CALLER_HEADERS", "false").lower() == "true"  # tests only
SERVICE = os.environ.get("IIS_SERVICE_NAME", "evidence-api")
COLUMNS = ["id", "timestamp", "caller", "role", "data_class", "rails_fired", "decision", "destination", "tokens", "latency_ms"]
MAX_ROWS = 50000  # one query never reads more than this many records


def load_policy():
    pol = {}
    if os.path.isdir(POLICY_PATH):
        for name in sorted(os.listdir(POLICY_PATH)):
            if name.endswith((".yml", ".yaml")):
                with open(os.path.join(POLICY_PATH, name)) as fh:
                    pol.update(yaml.safe_load(fh) or {})
    return pol


def role_rights(pol, roles):
    rights = {}
    for r in pol.get("access_roles", []):
        if r["name"] in roles:
            for k, v in r.items():
                if k.startswith("can_") and v:
                    rights[k] = True
    return rights


# -------------------------------------------------------------- database
class DB:
    def __init__(self):
        self.url = os.environ.get("IIS_EVIDENCE_DB_URL", "")  # sqlite:///path for tests

    def _lite(self):
        return self.url.startswith("sqlite:")

    def connect(self):
        if self._lite():
            if not hasattr(self, "_mem"):
                self._mem = sqlite3.connect(self.url[len("sqlite:///"):] or ":memory:", check_same_thread=False)
                self._mem.row_factory = sqlite3.Row
            return self._mem
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(host=os.environ.get("IIS_EVIDENCE_DB_HOST", ""), dbname="evidence",
                               user=os.environ.get("IIS_EVIDENCE_DB_USER", "evidence"),
                               password=os.environ.get("IIS_EVIDENCE_DB_PASSWORD", ""), row_factory=dict_row, connect_timeout=5)

    def run(self, sql, params=()):
        conn = self.connect()
        try:
            cur = conn.execute(sql.replace("%s", "?") if self._lite() else sql, params)
            rows = [dict(r) for r in cur.fetchall()] if cur.description else []
            conn.commit()
            return rows
        finally:
            if not self._lite():
                conn.close()


db = DB()


def rail_names(fired):
    """The gateways record each guardrail hit as an object (check, direction, action, detail). The evidence screens show
    only the name of the check: the detail can quote the text that tripped it, and no screen may show content."""
    names = []
    for x in fired or []:
        n = (x.get("check") or x.get("name") or "unknown") if isinstance(x, dict) else str(x)
        if n not in names:
            names.append(n)
    return names


def records_since(since_iso, caller="", decision="", limit=MAX_ROWS):
    """Newest first. `since_iso` is an ISO time; the other filters are optional and exact."""
    sql, args = "SELECT %s FROM audit_records WHERE timestamp >= %%s" % ", ".join(COLUMNS), [since_iso]
    if caller:
        sql, args = sql + " AND caller = %s", args + [caller]
    if decision:
        sql, args = sql + " AND decision = %s", args + [decision]
    rows = db.run(sql + " ORDER BY id DESC LIMIT %d" % min(limit, MAX_ROWS), tuple(args))
    for r in rows:
        ts = r["timestamp"]
        r["timestamp"] = ts.isoformat() if hasattr(ts, "isoformat") else str(ts)
        if isinstance(r["rails_fired"], str):
            try:
                r["rails_fired"] = json.loads(r["rails_fired"])
            except ValueError:
                r["rails_fired"] = []
        r["rails_fired"] = rail_names(r["rails_fired"])
    return rows


def since(days):
    days = max(1, min(int(days), 90))
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - days * 86400))


# --------------------------------------------------------------- sign-in
_jwks = None


def _verify(token):
    import jwt
    global _jwks
    if _jwks is None:
        _jwks = jwt.PyJWKClient(OIDC_JWKS_URL, cache_keys=True)
    key = _jwks.get_signing_key_from_jwt(token).key
    return jwt.decode(token, key, algorithms=["RS256"], issuer=OIDC_ISSUER or None,
                      options={"verify_aud": False, "verify_iss": bool(OIDC_ISSUER)})


class Person:
    def __init__(self, name, roles, rights):
        self.name, self.roles, self.rights = name, roles, rights

    @property
    def role(self):
        return ",".join(sorted(self.roles)) or "none"


def person(request: Request, need_any=()):
    """The signed-in person. 401 without a valid token, 403 when no right in `need_any` is held."""
    h, pol = request.headers, load_policy()
    if TRUST_HEADERS and h.get("x-test-user"):  # tests only
        roles = [r for r in h.get("x-test-roles", "").split(",") if r]
        p = Person(h["x-test-user"], roles, role_rights(pol, roles))
    else:
        auth = h.get("authorization", "")
        if not auth.lower().startswith("bearer "):
            raise HTTPException(401, "sign in first (missing bearer token)")
        try:
            claims = _verify(auth.split(" ", 1)[1])
        except Exception as exc:
            raise HTTPException(401, "invalid token: %s" % type(exc).__name__)
        roles = (claims.get("realm_access") or {}).get("roles", [])
        p = Person(claims.get("preferred_username") or claims.get("sub", "unknown"), roles, role_rights(pol, roles))
    if need_any and not any(p.rights.get(n) for n in need_any):
        raise HTTPException(403, "your role does not allow this (needs %s)" % " or ".join(need_any))
    return p


def evidence(who, decision, data_class="internal", tokens=0):
    """One record when somebody looks at the records, so the watchers are watched too."""
    rec = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "caller": who.name, "role": who.role,
           "data_class": data_class, "rails_fired": json.dumps([]), "decision": decision, "destination": SERVICE,
           "tokens": tokens, "latency_ms": 0}
    try:
        cols = list(rec)
        db.run("INSERT INTO audit_records (%s) VALUES (%s)" % (", ".join(cols), ", ".join(["%s"] * len(cols))), [rec[c] for c in cols])
    except Exception as exc:  # the answer is already being given; say that the record was not stored
        print("EVIDENCE_WRITE_FAILED %s" % exc, flush=True)
