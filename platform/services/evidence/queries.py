"""The questions the evidence plane answers. Two routers, so each screen mounts only what its role may use.

  audit_router   who asked what and what was decided (needs can_view_audit)
  usage_router   how much each caller used (needs can_view_usage_dashboard, or can_view_audit)
Prompts and answers are never stored in the evidence table, so neither router can show any.
"""
from collections import Counter, defaultdict

from fastapi import APIRouter, Request

import common

audit_router = APIRouter()
usage_router = APIRouter()


def outcome(decision):
    """One plain word for a recorded decision."""
    d = decision or ""
    if d == "allow":
        return "allowed"
    if "held_for_review" in d:
        return "held"
    if d.startswith("block:") or d.startswith("error:"):
        return "refused" if d.startswith("block:") else "error"
    return "activity"  # intake, review, reveal, catalog and screening steps


def _day(ts):
    return ts[:10]


@audit_router.get("/api/summary")
def summary(request: Request, days: int = 7):
    common.person(request, ["can_view_audit"])
    rows = common.records_since(common.since(days))
    out = Counter(outcome(r["decision"]) for r in rows)
    by_day = defaultdict(Counter)
    callers, rails, destinations = Counter(), Counter(), Counter()
    for r in rows:
        by_day[_day(r["timestamp"])][outcome(r["decision"])] += 1
        callers[r["caller"]] += 1
        destinations[r["destination"]] += 1
        for rail in r["rails_fired"] or []:
            rails[rail] += 1
    return {"days": days, "total": len(rows), "outcomes": dict(out), "truncated": len(rows) >= common.MAX_ROWS,
            "by_day": [{"day": d, **by_day[d]} for d in sorted(by_day)],
            "callers": [{"caller": c, "records": n} for c, n in callers.most_common(10)],
            "destinations": [{"destination": c, "records": n} for c, n in destinations.most_common()],
            "rails": [{"rail": c, "times": n} for c, n in rails.most_common()],
            "decisions": [{"decision": c, "records": n} for c, n in Counter(r["decision"] for r in rows).most_common()]}


@audit_router.get("/api/records")
def records(request: Request, days: int = 7, caller: str = "", decision: str = "", limit: int = 100):
    who = common.person(request, ["can_view_audit"])
    rows = common.records_since(common.since(days), caller, decision, max(1, min(limit, 500)))
    common.evidence(who, "audit:viewed_records")
    return {"records": [{**r, "outcome": outcome(r["decision"])} for r in rows]}


@usage_router.get("/api/usage")
def usage(request: Request, days: int = 7):
    common.person(request, ["can_view_usage_dashboard", "can_view_audit"])
    rows = common.records_since(common.since(days))
    total_tokens = sum(r["tokens"] or 0 for r in rows)
    by_day, by_caller, by_dest, by_role = (defaultdict(lambda: [0, 0]) for _ in range(4))
    lat = defaultdict(list)
    for r in rows:
        for table, key in ((by_day, _day(r["timestamp"])), (by_caller, r["caller"]), (by_dest, r["destination"]), (by_role, r["role"])):
            table[key][0] += 1
            table[key][1] += r["tokens"] or 0
        if r["latency_ms"]:
            lat[r["caller"]].append(r["latency_ms"])
    avg = [x for v in lat.values() for x in v]
    pack = lambda t, k: [{k: key, "requests": v[0], "tokens": v[1]} for key, v in t.items()]  # noqa: E731
    callers = pack(by_caller, "caller")
    for c in callers:
        c["avg_latency_ms"] = round(sum(lat[c["caller"]]) / len(lat[c["caller"]])) if lat.get(c["caller"]) else 0
    return {"days": days, "requests": len(rows), "tokens": total_tokens, "active_callers": len(by_caller),
            "avg_latency_ms": round(sum(avg) / len(avg)) if avg else 0, "truncated": len(rows) >= common.MAX_ROWS,
            "by_day": sorted(pack(by_day, "day"), key=lambda x: x["day"]),
            "callers": sorted(callers, key=lambda x: -x["requests"]),
            "destinations": sorted(pack(by_dest, "destination"), key=lambda x: -x["requests"]),
            "roles": sorted(pack(by_role, "role"), key=lambda x: -x["requests"])}
