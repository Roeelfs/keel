"""Select the ledger id that answers an admission check or an open request."""
import re

from admit_schema import Ledger, STATE_OF, admitted, effective, expired, kinds_for, last_decision, state, subject


def _pick(found, now):
    """Which of a ticket's (id, rows) answers, deterministically (spec 2026-11-30 §3); None when `found` is empty.
    Pick the latest decision on a `review` or a `spec` whose `what` names a review. An unexpired decision yields to
    the latest-opened `review` if it is pending or timed out and opened after the decision. Without a decision, try
    the latest opened named `spec`, the admitted `spec` with the most lanes, then the latest `review` or remaining id."""
    found = sorted(found, key=lambda x: subject(x[1])["ts"])
    reviews = [x for x in found if subject(x[1])["kind"] == "review"]
    specs = [x for x in found if subject(x[1])["kind"] == "spec"]
    named = [x for x in specs if re.search(r"\breview\b", subject(x[1]).get("what") or "", re.I)]
    ruled = [x for x in reviews + named if last_decision(x[1])]
    if ruled:
        winner = max(ruled, key=lambda x: (last_decision(x[1])["ts"], subject(x[1])["ts"]))
        decision = last_decision(winner[1])
        if reviews and not expired(decision, now):
            latest = reviews[-1]
            if subject(latest[1])["ts"] > decision["ts"] and state(latest[1], now) in ("pending", "timed-out"):
                return latest
        return winner
    if named:
        return named[-1]
    def lanes(x):
        cap = (last_decision(x[1]).get("ceiling") or {}).get("lanes_max")
        return float("inf") if cap is None else cap, last_decision(x[1])["ts"]

    started = [x for x in specs if admitted(x[1], now)]
    if started:
        return max(started, key=lanes)
    return (reviews or found or [None])[-1]


def _answer(led, ticket, kind, now):
    """First match wins (spec 2026-11-30 §3): `_pick` of the non-withdrawn ids of `kinds_for(kind)` for the ticket,
    else the latest founder ruling whose subject kind is one of those or census. -> (id, rows, rule) or (None, None, None)."""
    mine = [(a, rs) for a, rs in led.ids.items() if subject(rs)["ticket"] == ticket]
    candidates = [(a, rs) for a, rs in mine if subject(rs)["kind"] in kinds_for(kind) and state(rs, now) != "withdrawn"]
    best = _pick(candidates, now)
    if best and (decision := last_decision(best[1])) and expired(decision, now):
        best = _pick([(a, rs) for a, rs in candidates if state(rs, now) in ("pending", "timed-out")], now) or best
    if best:
        return best + ("id",)
    ruled = sorted([(a, rs) for a, rs in mine if subject(rs)["kind"] in kinds_for(kind) + ("census",) and state(rs, now) == "ruled"],
                   key=lambda x: last_decision(x[1])["ts"])
    return ruled[-1] + ("standing",) if ruled else (None, None, None)


def dispatch_holds(tickets, now, programs=None):
    """Read ticket-level holds for the dispatch guard, which has no admission kind in its tracker facts."""
    ledger = Ledger(programs)
    if ledger.error or ledger.bad or ledger.legacy:
        return {}, ["admission_holds_unavailable"]

    latest = {}
    for rows in ledger.ids.values():
        opening = subject(rows)
        ticket = opening["ticket"]
        if ticket in tickets and (ticket not in latest or opening["ts"] >= subject(latest[ticket])["ts"]):
            latest[ticket] = rows

    holds, notes = {}, []
    for ticket, rows in latest.items():
        try:
            status = state(rows, now)
        except ValueError:  # a deadline can have valid RFC3339 shape but an impossible date
            notes.append(f"admission_hold_invalid_deadline:{ticket}")
            continue
        if status == "ruled":
            status = STATE_OF[effective(last_decision(rows))]
        if status in ("pending", "timed-out", "appealed", "parked", "killed", "joined"):
            holds[ticket] = {"ticket": ticket, "reason": f"admission:{subject(rows)['id']}", "args": [status]}
    return holds, notes


def shadow_phases(ledger, tickets, program, now):
    """Same-program phase history as of Stop, newest request first."""
    cutoff = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    phases = {}
    for rows in ledger.ids.values():
        opening = subject(rows)
        ticket = opening["ticket"]
        if (ticket in tickets and opening.get("program") == program
                and opening["kind"] != "census" and opening["ts"] <= cutoff):
            phases.setdefault(ticket, []).append([row for row in rows if row["ts"] <= cutoff])
    return {
        ticket: sorted(history, key=lambda phase: subject(phase)["ts"], reverse=True)
        for ticket, history in phases.items()
    }
