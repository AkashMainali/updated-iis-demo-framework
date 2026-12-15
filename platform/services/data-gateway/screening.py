"""The screening step: find personal data in text, replace each value with a stable token, keep what it stood for
(encrypted) so that only a reviewer can read it back.

The detection patterns and the token format come from Amboy's de-identification gateway
(demos/amboy/upstream/amboy-baremetal/app/common/pii_patterns.py and deid.py), so a value gets the same kind of token
in both. What differs here:
  * the token key and the encryption key come from one platform secret (IIS_TOKEN_KEY), not from an app's Vault;
  * Presidio is used when IIS_PRESIDIO_URL is set, and the regex sweep always runs, so the checks still happen if
    Presidio is down;
  * Amboy's trained model (names in running text) is not part of this service. Names the patterns cannot see are
    the reason every upload still goes to a human reviewer.
"""
import base64
import hashlib
import hmac
import json
import os
import re

import httpx

from common import db, new_id, now

SCREENING_VERSION = "screen-1"
TOKEN_RE = re.compile(r"\[[A-Z_]+:[0-9a-fA-F]+\]")

PATTERNS = {
    "US_SSN": re.compile(r"\b\d{3}[-\s]?\d{2}[-\s]?\d{4}\b"),
    "US_SSN_LAST4": re.compile(r"(?i)\bssn\b.{0,25}?(\d{4})\b"),
    "PHONE": re.compile(r"(?<!\d)(?:\+?1[-.\s])?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b"),
    "EMAIL": re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
    "ADDRESS": re.compile(
        r"\b\d{1,6}\s+[A-Z][A-Za-z0-9.\-]*(?:\s+[A-Z][A-Za-z0-9.\-]*){0,3}\s+"
        r"(?:St|Street|Ave|Avenue|Blvd|Boulevard|Rd|Road|Dr|Drive|Ln|Lane|Ct|Court|Way|Ter|Terrace|Pl|Place|Cir|Circle)\b\.?",
        re.IGNORECASE),
    "CREDIT_CARD": re.compile(r"\b(?:\d[ -]?){13,19}\b"),
}
_LABELS = {"US_SSN_LAST4": "US_SSN", "PHONE_NUMBER": "PHONE", "EMAIL_ADDRESS": "EMAIL", "STREET_ADDRESS": "ADDRESS",
           "LOCATION": "ADDRESS"}


def _luhn(digits):
    d = [int(c) for c in digits if c.isdigit()]
    if not 13 <= len(d) <= 19:
        return False
    s = 0
    for i, n in enumerate(reversed(d)):
        if i % 2:
            n = n * 2 - 9 if n * 2 > 9 else n * 2
        s += n
    return s % 10 == 0


def _key():
    k = os.environ.get("IIS_TOKEN_KEY", "")
    if not k:
        raise RuntimeError("IIS_TOKEN_KEY is not set: the screening step cannot tokenize without its key")
    return k.encode()


def token_for(entity, value):
    mac = hmac.new(_key(), value.strip().encode(), hashlib.sha256).hexdigest()
    return "[%s:%s]" % (entity, mac[:12])


def _fernet():
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"iis-data-vault|" + _key()).digest()))


def seal(value):
    return _fernet().encrypt(value.encode()).decode()


def unseal(ciphertext):
    return _fernet().decrypt(ciphertext.encode()).decode()


def custom_rules():
    out = []
    for r in db.run("SELECT pattern, entity_type FROM screening_rules"):
        try:
            out.append((re.compile(r["pattern"]), r["entity_type"]))
        except re.error:
            continue
    return out


def _presidio(text):
    url = os.environ.get("IIS_PRESIDIO_URL", "")
    if not url:
        return []
    try:
        r = httpx.post(url.rstrip("/") + "/analyze", json={"text": text, "language": "en"}, timeout=10)
        r.raise_for_status()
        return [(d["start"], d["end"], d["entity_type"]) for d in r.json() if d.get("score", 1) >= 0.5]
    except Exception:
        return []  # the regex sweep below still runs


def find_spans(text):
    spans = list(_presidio(text))
    masked = TOKEN_RE.sub(lambda m: " " * len(m.group(0)), text)  # never re-tokenize an existing token
    for label, rx in PATTERNS.items():
        for m in rx.finditer(masked):
            if label == "CREDIT_CARD" and not _luhn(m.group(0)):
                continue
            spans.append((m.start(), m.end(), label))
    for rx, etype in custom_rules():
        for m in rx.finditer(masked):
            spans.append((m.start(), m.end(), etype))
    spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))
    out, last = [], -1
    for s, e, label in spans:
        if s >= last and not TOKEN_RE.fullmatch(text[s:e] or ""):
            out.append((s, e, label))
            last = e
    return out


def screen(text):
    """Returns (tokenized_text, entity_counts). Stores what each token stood for, encrypted."""
    spans = find_spans(text or "")
    counts, found = {}, []
    for s, e, label in spans:
        etype = _LABELS.get(label, label)
        found.append((s, e, etype, text[s:e]))
        counts[etype] = counts.get(etype, 0) + 1
    out = text or ""
    for s, e, etype, value in sorted(found, reverse=True):
        tok = token_for(etype, value)
        db.run("INSERT INTO token_vault (token, entity_type, ciphertext, created_at) VALUES (%s,%s,%s,%s) "
               "ON CONFLICT (token) DO NOTHING", (tok, etype, seal(value), now()))
        out = out[:s] + tok + out[e:]
    return out, counts


def extract_text(filename, raw):
    """Plain text from an upload. pdf, xlsx, csv and text are accepted (policy/data-gateway.yml, stage sources)."""
    name = (filename or "").lower()
    if name.endswith(".pdf"):
        import io
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(raw)).pages)
    if name.endswith(".xlsx"):
        import io
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        lines = []
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                lines.append(",".join("" if c is None else str(c) for c in row))
        return "\n".join(lines)
    return raw.decode("utf-8", errors="replace")


def source_kind(filename, requested, accepts):
    """The source kind of an upload (policy/data-gateway.yml, stage sources: pdf, xlsx, csv, crm, filings), or None."""
    ext = (filename or "").lower().rsplit(".", 1)[-1] if "." in (filename or "") else ""
    kind = requested or ("filings" if ext in ("txt", "md") else ext)
    return kind if kind in accepts else None
