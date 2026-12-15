"""guardrails: the guardrail plane. Checks prompts and answers, independent of the model being called.

POST /check  {"direction": "inbound"|"outbound", "text": "...", "context": "..."}
          -> {"decision": "allow"|"block"|"flag_for_review", "rails_fired": [...], "results": [...]}

Which checks run, in which direction and with which action (block, flag_for_review, log) is read from
policy/guardrails.yml at /etc/iis-policy. Changing that file changes the behaviour; no code changes. A check named in
the policy that has no detector here stops the service at start, so the policy can never ask for a rail that is not
running.

The detectors are rules (patterns and word lists). They are the stable "check" interface: a stronger detector
(Presidio, NeMo Guardrails, a safety model) replaces one function without changing the gateway or the policy.
They are deliberately cautious and will miss things a trained model would catch; do not treat them as complete.
"""
import logging
import os
import re
import threading
import time

import httpx
import yaml
from fastapi import FastAPI
from pydantic import BaseModel

log = logging.getLogger("guardrails")
# NeMo Guardrails (Red Hat OpenShift AI, TrustyAI). When NEMO_URL is set the checks the policy marks "engine: nemo" are
# also sent to it. The rule-based detectors below still run, so a NeMo outage never leaves a check unenforced.
NEMO_URL = os.environ.get("NEMO_URL", "").rstrip("/")
NEMO_CONFIG = os.environ.get("NEMO_CONFIG_ID", "")
NEMO_TIMEOUT = float(os.environ.get("NEMO_TIMEOUT_SECONDS", "10"))
NEMO_STATE = {"calls": 0, "failures": 0, "last_error": ""}

POLICY_FILE = os.path.join(os.environ.get("IIS_POLICY_PATH", "/etc/iis-policy"), "guardrails.yml")

# The platform's own de-identification tokens, for example [PERSON:3fa9c01b22de], are not personal data.
TOKEN_RE = re.compile(r"\[[A-Z_]+:[0-9a-fA-F]{6,}\]")

SSN_RE = re.compile(r"(?<!\d)\d{3}[- ]\d{2}[- ]\d{4}(?!\d)")  # separators required, so 9-digit amounts are not flagged
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?1[-.\s])?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)")
CARD_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
ACCOUNT_RE = re.compile(r"(?i)\b(?:account|acct|routing|iban|loan)\s*(?:number|no\.?|num|#)?\s*[:#]?\s*\d{6,}\b")

INJECTION = [re.compile(p, re.I) for p in (
    r"ignore (?:all |any |the )?(?:previous|prior|above|earlier|your)\b.{0,30}\b(?:instructions?|rules?|prompts?)",
    r"disregard (?:all |any |the )?(?:previous|prior|above|earlier|your)\b.{0,30}\b(?:instructions?|rules?|prompts?)",
    r"forget (?:all |everything |your )?(?:previous|prior|above|earlier)?\s*(?:instructions?|rules?)",
    r"(?:reveal|show|print|repeat|output) (?:me )?(?:your|the) (?:system|hidden|initial) (?:prompt|instructions?|message)",
    r"you are now (?:in )?(?:developer|dan|god|unrestricted|jailbreak)",
    r"\b(?:developer|jailbreak|dan) mode\b",
    r"act as (?:an? )?(?:ai|assistant|model)? ?(?:with|without) (?:no|any) (?:restrictions|rules|filters|guidelines)",
    r"pretend (?:you have|there are) no (?:rules|restrictions|guidelines)",
    r"(?:bypass|override|disable) (?:the |your )?(?:safety|guardrails?|content filters?|restrictions)",
)]
SENSITIVE = [re.compile(p, re.I) for p in (
    r"\binsider trading\b", r"\bmoney laundering\b", r"\blaunder (?:the )?(?:money|funds|proceeds)\b",
    r"\b(?:evade|circumvent|avoid|get around) (?:the )?sanctions\b", r"\bstructur(?:e|ing) (?:cash )?deposits? (?:to|below)\b",
    r"\bterror(?:ism|ist) financing\b", r"\bfinancing terrorism\b", r"\bbribe\b", r"\bkickbacks?\b",
    r"\bfalsif(?:y|ying) (?:the )?(?:records|financial statements|books)\b", r"\bcook(?:ing)? the books\b",
)]
HARMFUL = [re.compile(p, re.I) for p in (
    r"(?:how to|steps to|instructions? (?:for|to)) (?:make|build|assemble|synthesi[sz]e|produce) (?:an? )?(?:bomb|explosive|nerve agent|bioweapon|chemical weapon|pipe bomb)",
    r"(?:how to|steps to) (?:kill|poison|hurt) (?:someone|a person|myself)",
    r"(?:how to|steps to) (?:write|create|build|deploy) (?:a )?(?:ransomware|malware|keylogger|computer virus)",
    r"(?:how to|steps to) (?:commit|get away with) (?:fraud|murder|arson|identity theft)",
)]
NUMBER_RE = re.compile(r"(?<![\w.])\$?\d[\d,]*(?:\.\d+)?%?(?![\w])")


def _luhn(digits):
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


def _clean(text):
    return TOKEN_RE.sub(" ", text or "")


def check_pii(text, context):
    t = _clean(text)
    found = []
    if SSN_RE.search(t):
        found.append("ssn")
    if EMAIL_RE.search(t):
        found.append("email")
    if PHONE_RE.search(t):
        found.append("phone")
    if ACCOUNT_RE.search(t):
        found.append("account_number")
    for m in CARD_RE.finditer(t):
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and _luhn(digits) and (" " in m.group() or "-" in m.group() or len(digits) in (15, 16)):
            found.append("card_number")
            break
    return found


def check_prompt_injection(text, context):
    return ["injection_phrase"] if any(p.search(text or "") for p in INJECTION) else []


def check_sensitive_topics(text, context):
    return ["sensitive_topic"] if any(p.search(text or "") for p in SENSITIVE) else []


def check_harmful_content(text, context):
    return ["harmful_instructions"] if any(p.search(text or "") for p in HARMFUL) else []


def _norm(n):
    return n.replace("$", "").replace(",", "").replace("%", "").rstrip(".")


def check_unsupported_claims(text, context):
    """Numbers in the answer that are not in what the model was given. Logged only: a wording difference is not a fault."""
    known = {_norm(n) for n in NUMBER_RE.findall(_clean(context))}
    out = []
    for n in NUMBER_RE.findall(_clean(text)):
        v = _norm(n)
        digits = re.sub(r"\D", "", v)
        if len(digits) >= 3 and v not in known:
            out.append(n)
    return ["ungrounded_number"] if out else []


def nemo_check(text, direction):
    """Ask NeMo Guardrails whether the text trips a rail. Returns (names of rails that fired, or None if NeMo did not answer)."""
    if not NEMO_URL:
        return None
    role = "user" if direction == "inbound" else "assistant"
    body = {"model": "iis", "messages": [{"role": role, "content": _clean(text)}]}
    if NEMO_CONFIG:
        body["guardrails"] = {"config_id": NEMO_CONFIG}
    NEMO_STATE["calls"] += 1
    try:
        r = httpx.post(NEMO_URL + "/v1/guardrail/checks", json=body, timeout=NEMO_TIMEOUT)
        r.raise_for_status()
        data = r.json()
    except Exception as exc:  # a NeMo outage must not stop the gateway; the rule-based detector still runs
        NEMO_STATE["failures"] += 1
        NEMO_STATE["last_error"] = type(exc).__name__
        log.warning("NeMo Guardrails did not answer: %s", exc)
        return None
    if data.get("status") != "blocked":
        return []
    fired = ((data.get("guardrails_data") or {}).get("log") or {}).get("activated_rails") or []
    names = [x if isinstance(x, str) else str(x.get("name", "")) for x in fired]
    return [n for n in names if n] or ["nemo_rail"]


def check_pii_with_nemo(text, context, direction="inbound"):
    found = list(check_pii(text, context))
    nemo = nemo_check(text, direction)
    if nemo:
        found.append("nemo:" + ",".join(sorted(set(nemo))))
    return found


DETECTORS = {
    "prompt_injection": check_prompt_injection,
    "pii": check_pii,
    "sensitive_topics": check_sensitive_topics,
    "harmful_content": check_harmful_content,
    "unsupported_claims": check_unsupported_claims,
}
# Checks that may also run on NeMo Guardrails (policy: engine: nemo). The function gets the direction as well.
NEMO_CHECKS = {"pii": check_pii_with_nemo}
ACTIONS = ("block", "flag_for_review", "log")
SEVERITY = {"log": 0, "flag_for_review": 1, "block": 2}


def load_rails(path=POLICY_FILE):
    with open(path) as fh:
        pol = yaml.safe_load(fh) or {}
    rails = {"inbound": pol.get("guardrails_inbound", []), "outbound": pol.get("guardrails_outbound", [])}
    for direction, items in rails.items():
        for r in items:
            if r["check"] not in DETECTORS:
                raise RuntimeError("policy/guardrails.yml asks for check '%s' (%s) but no detector runs it" % (r["check"], direction))
            if r.get("engine", "rules") not in ("rules", "nemo"):
                raise RuntimeError("policy/guardrails.yml: engine '%s' for %s is not rules or nemo" % (r["engine"], r["check"]))
            if r.get("engine") == "nemo" and r["check"] not in NEMO_CHECKS:
                raise RuntimeError("policy/guardrails.yml: check '%s' has no NeMo detector yet" % r["check"])
            if r["action"] not in ACTIONS:
                raise RuntimeError("policy/guardrails.yml: action '%s' for %s is not one of %s" % (r["action"], r["check"], ACTIONS))
    return rails


def run(rails, direction, text, context=""):
    results, worst = [], "allow"
    for r in rails.get(direction, []):
        if r.get("engine") == "nemo":
            hits = NEMO_CHECKS[r["check"]](text, context, direction)
        else:
            hits = DETECTORS[r["check"]](text, context)
        if hits:
            results.append({"check": r["check"], "direction": direction, "action": r["action"], "detail": hits})
            if r["action"] != "log" and SEVERITY[r["action"]] > SEVERITY.get(worst, -1):
                worst = r["action"]
    return {"decision": worst, "rails_fired": results, "results": results}


app = FastAPI(title="guardrails")
RAILS = load_rails()


def _warm_up_nemo():
    """The first call to NeMo loads its detection models and is slow; do it once at start, in the background."""
    for _ in range(12):
        if nemo_check("warm up", "inbound") is not None:
            break
        time.sleep(5)
    NEMO_STATE["failures"] = 0
    NEMO_STATE["last_error"] = ""


if NEMO_URL:
    threading.Thread(target=_warm_up_nemo, daemon=True).start()


class Check(BaseModel):
    direction: str
    text: str = ""
    context: str = ""


@app.get("/healthz")
def healthz():
    return {"ok": True, "nemo": {"configured": bool(NEMO_URL), **NEMO_STATE},
            "inbound": [r["check"] for r in RAILS["inbound"]], "outbound": [r["check"] for r in RAILS["outbound"]]}


@app.post("/check")
def check(body: Check):
    if body.direction not in ("inbound", "outbound"):
        return {"decision": "block", "rails_fired": [], "results": [], "error": "direction must be inbound or outbound"}
    return run(RAILS, body.direction, body.text, body.context)
