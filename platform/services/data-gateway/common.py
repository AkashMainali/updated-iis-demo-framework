"""Shared code for the three data-gateway services (intake-agent, review-queue, approved-catalog).

  policy      /etc/iis-policy (data-gateway.yml, access.yml, data-classes.yml) is read, never copied into code
  database    one Postgres (data-db in iis-data); SQLite in tests. The SQL is the plain subset both understand.
  sign-in     a Keycloak bearer token (checked against the realm's keys) gives the user and role; an app is
              recognised by the namespace of the calling pod, as the user gateway does
  evidence    one record per action, same fields as policy/audit.yml, written to the evidence database
"""
import json
import os
import sqlite3
import time
import uuid

import httpx
import yaml
from fastapi import HTTPException, Request

POLICY_PATH = os.environ.get("IIS_POLICY_PATH", "/etc/iis-policy")
APPS_PATH = os.environ.get("IIS_APPS_PATH", "/etc/iis-apps")
OIDC_ISSUER = os.environ.get("IIS_OIDC_ISSUER", "")
OIDC_JWKS_URL = os.environ.get("IIS_OIDC_JWKS_URL", "")
TRUST_HEADERS = os.environ.get("IIS_TRUST_CALLER_HEADERS", "false").lower() == "true"  # tests only
KUBE_API = os.environ.get("IIS_KUBE_API", "https://kubernetes.default.svc")
SA_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"
SERVICE = os.environ.get("IIS_SERVICE_NAME", "data-gateway")


# ---------------------------------------------------------------- policy
def _read_yaml(path):
    with open(path) as fh:
        return yaml.safe_load(fh) or {}


def load_policy():
    pol = {}
    if os.path.isdir(POLICY_PATH):
        for name in sorted(os.listdir(POLICY_PATH)):
            if name.endswith((".yml", ".yaml")):
                pol.update(_read_yaml(os.path.join(POLICY_PATH, name)))
    return pol


def load_apps():
    apps = {}
    if os.path.isdir(APPS_PATH):
        for name in sorted(os.listdir(APPS_PATH)):
            if name.endswith(".yml"):
                a = _read_yaml(os.path.join(APPS_PATH, name)).get("app")
                if a:
                    apps[a["name"]] = a
    return apps


def role_rights(pol, roles):
    """What the person's roles allow, taken from access_roles in policy/access.yml."""
    rights = {}
    for r in pol.get("access_roles", []):
        if r["name"] in roles:
            for k, v in r.items():
                if k.startswith("can_") and v:
                    rights[k] = True
    return rights


# -------------------------------------------------------------- database
class DB:
    """A thin wrapper so the services use one SQL dialect on Postgres and in tests (SQLite)."""

    def __init__(self):
        self.url = os.environ.get("IIS_DATA_DB_URL", "")  # sqlite:///path for tests
        self.host = os.environ.get("IIS_DATA_DB_HOST", "")
        self._mem = None

    def connect(self):
        if self.url.startswith("sqlite:"):
            if self._mem is None:
                self._mem = sqlite3.connect(self.url[len("sqlite:///"):] or ":memory:", check_same_thread=False)
                self._mem.row_factory = sqlite3.Row
            return self._mem
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(host=self.host, dbname=os.environ.get("IIS_DATA_DB_NAME", "data"),
                               user=os.environ.get("IIS_DATA_DB_USER", "data"),
                               password=os.environ.get("IIS_DATA_DB_PASSWORD", ""), row_factory=dict_row,
                               connect_timeout=5)

    def _sql(self, sql):
        return sql.replace("%s", "?") if self.url.startswith("sqlite:") else sql

    def run(self, sql, params=()):
        conn = self.connect()
        try:
            cur = conn.execute(self._sql(sql), params)
            rows = [dict(r) for r in cur.fetchall()] if cur.description else []
            conn.commit()
            return rows
        finally:
            if not self.url.startswith("sqlite:"):
                conn.close()


SCHEMA = [
    # Every upload or flagged request is held here until a reviewer decides. Only tokenized text is kept.
    """CREATE TABLE IF NOT EXISTS items (
         id TEXT PRIMARY KEY, scope TEXT NOT NULL, source TEXT NOT NULL, filename TEXT, submitted_by TEXT NOT NULL,
         submitted_role TEXT NOT NULL, data_class TEXT NOT NULL, status TEXT NOT NULL, entities TEXT NOT NULL,
         tokenized_text TEXT NOT NULL, screening_version TEXT NOT NULL, created_at TEXT NOT NULL,
         decided_at TEXT, decided_by TEXT, decision TEXT, decision_reason TEXT)""",
    # What a masked value stood for, encrypted. Only a reviewer can read it back, and every read is recorded.
    """CREATE TABLE IF NOT EXISTS token_vault (
         token TEXT PRIMARY KEY, entity_type TEXT NOT NULL, ciphertext TEXT NOT NULL, created_at TEXT NOT NULL)""",
    # The verified catalog: approved, tokenized content with where it came from and who may read it.
    """CREATE TABLE IF NOT EXISTS catalog_entries (
         item_id TEXT PRIMARY KEY, title TEXT NOT NULL, tokenized_text TEXT NOT NULL, data_class TEXT NOT NULL,
         provenance TEXT NOT NULL, permissions TEXT NOT NULL, approved_by TEXT NOT NULL, approved_at TEXT NOT NULL)""",
    # Patterns a reviewer added ("add_rule") so the same kind of value is caught next time.
    """CREATE TABLE IF NOT EXISTS screening_rules (
         id TEXT PRIMARY KEY, pattern TEXT NOT NULL, entity_type TEXT NOT NULL, added_by TEXT NOT NULL,
         created_at TEXT NOT NULL)""",
]

db = DB()


def ensure_schema():
    for stmt in SCHEMA:
        db.run(stmt)


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def new_id():
    return uuid.uuid4().hex[:16]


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


def person(request: Request, need=None):
    """The signed-in user. Raises 401 without a valid token and 403 when the role lacks the right in `need`."""
    h = request.headers
    pol = load_policy()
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
    if need and not p.rights.get(need):
        raise HTTPException(403, "your role does not allow this (needs %s)" % need)
    return p


_pods = {}


async def caller_namespace(request: Request):
    ip = request.client.host if request.client else ""
    hit = _pods.get(ip)
    if hit and hit[1] > time.time():
        return hit[0]
    try:
        with open(SA_DIR + "/token") as fh:
            token = fh.read().strip()
        async with httpx.AsyncClient(verify=SA_DIR + "/ca.crt", timeout=5) as c:
            r = await c.get(KUBE_API + "/api/v1/pods", params={"fieldSelector": "status.podIP=" + ip},
                            headers={"Authorization": "Bearer " + token})
        items = r.json().get("items", [])
        ns = items[0]["metadata"]["namespace"] if items else ""
    except Exception:
        ns = ""
    _pods[ip] = (ns, time.time() + 60)
    return ns


async def calling_app(request: Request):
    """The registered app that is calling, or None. Recognised by the caller's namespace (iis-app-<name>)."""
    ns = await caller_namespace(request)
    name = ns[len("iis-app-"):] if ns.startswith("iis-app-") else (
        request.headers.get("x-iis-app", "") if TRUST_HEADERS else "")
    return load_apps().get(name)


async def from_user_gateway(request: Request):
    """True when the call comes from the platform's user-gateway (its pod lives in iis-gateway)."""
    if TRUST_HEADERS and request.headers.get("x-iis-platform") == "user-gateway":  # tests only
        return True
    return await caller_namespace(request) == "iis-gateway"


# -------------------------------------------------------------- evidence
def evidence(caller, role, data_class, decision, tokens=0, rails=None, t0=None):
    """One record per action, with the fields of policy/audit.yml."""
    rec = {"timestamp": now(), "caller": caller, "role": role, "data_class": data_class,
           "rails_fired": rails or [], "decision": decision, "destination": SERVICE, "tokens": tokens,
           "latency_ms": int((time.time() - t0) * 1000) if t0 else 0}
    print("EVIDENCE " + json.dumps(rec), flush=True)
    host = os.environ.get("IIS_EVIDENCE_DB_HOST")
    if not host:
        return
    try:
        import psycopg
        with psycopg.connect(host=host, dbname="evidence", user=os.environ.get("IIS_EVIDENCE_DB_USER", "evidence"),
                             password=os.environ.get("IIS_EVIDENCE_DB_PASSWORD", ""), connect_timeout=3) as conn:
            cols = list(rec)
            vals = [json.dumps(rec[c]) if c == "rails_fired" else rec[c] for c in cols]
            conn.execute("INSERT INTO audit_records (%s) VALUES (%s)" % (", ".join(cols), ", ".join(["%s"] * len(cols))), vals)
    except Exception as exc:
        print("EVIDENCE_WRITE_FAILED %s" % exc, flush=True)
