#!/usr/bin/env python3
"""admit_pool.py - the parked-work pool's writer rules: the checks admit.py runs inside its lock before it appends a
join, a fused start or a skip, and the texts it delivers. Nothing here appends: admit.py stays the ledger's one
writer. Split out of admit.py only for the 800-line cap. Every refusal names ids and states, never a customer key or
name. Rules: ../specs/2026-12-01-parked-work-pool.md §5 (join), §7 (fused start), §9 (skip), §10 (customer keys).
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from admit_schema import (  # noqa: E402
    REVIEW_KINDS,
    CMD, POOL_VERDICTS, STARTS, SUBJECT, Refused, counts_text, customer_keys, effective, fused_on, is_pool_item,
    join_index, label, member, subject)


class QuietParser(argparse.ArgumentParser):
    """An argparse refusal never echoes a value: a misplaced `--customer "<name>"` would print the name (§10)."""

    def error(self, message):
        if message.startswith("unrecognized arguments:"):
            message = "unrecognized arguments: " + " ".join(t for t in message.split()[2:] if t.startswith("--"))
        super().error(re.sub(r"'[^']*'", "'…'", message))


def opening_keys(new):
    """A ruling's opening subject (`ruling --new`) -> its keys. Only subject keys: `fused` is the writer's, and an
    owner or cut ticket goes through the start's own checks (§2, §7)."""
    extra = sorted(set(new) - set(SUBJECT))
    if extra:
        raise Refused(f"new: only subject keys ({', '.join(SUBJECT)}); not {', '.join(extra)}")
    return {k: v for k, v in new.items() if v is not None}


def check_customer(key, programs=None):
    """A key must be on the goal page's `## Customers` section; an absent page or section refuses every key."""
    if key is not None and key not in customer_keys(programs):
        raise Refused("customer: not a key on the goal page's Customers section (or the page or section is missing)")


def fused(led, aid):
    """Every current member of `aid`, in the ledger line order of their joins: what a start on it covers."""
    return [rid for rid in join_index(led).get(aid, []) if member(led, rid, aid)]


def check_join(led, rid, into, now):
    """The join target rules, read inside the lock that covers the append (§5)."""
    if not into:
        raise Refused("join needs --into <pool item>")
    ps = led.ids.get(into)
    if into == rid:
        raise Refused("join: a request cannot join itself")
    if not ps:
        raise Refused(f"unknown pool item {into}")
    if not any(r["verb"] == "request" for r in led.ids[rid]):
        raise Refused(f"{rid} has no request row: only a request joins a pool item")
    if not is_pool_item(ps):
        raise Refused(f"{into} is {label(ps, now)}: not in the pool (only a parked or killed item takes a join)")
    if fused(led, rid):
        raise Refused(f"{rid} is a pool item with joined requests: it cannot be joined elsewhere")
    s, t = subject(led.ids[rid]), subject(ps)
    if s["kind"] in REVIEW_KINDS and s["ticket"] == t["ticket"]:
        raise Refused(f"{rid} reviews {into}'s own ticket {t['ticket']}: decide it through the review gate, not a join")


def start_keys(led, aid, r, owner_of, owner=None, cut_ticket=None):
    """The pool keys of a decision row (§7, §9) -> a new row. `owner_of(slug)` is the terminal owner or None.
    A start on an item with members records them in `fused` and needs one resolved owner, a cut ticket and a cut."""
    rows, v = led.ids.get(aid, []), effective(r)
    if r.get("skip_pool") and v != "admit":
        raise Refused("skip_pool: on an admit only")
    if r.get("skip_pool") and any(effective(x) in POOL_VERDICTS for x in rows):
        raise Refused(f"skip_pool: {aid} was a pool item; starting it is a fused start")
    if v not in STARTS:
        if owner or cut_ticket:
            raise Refused("--owner and --cut-ticket go on a start (admit or amend) only")
        return r
    ids = fused(led, aid)
    if ids and not (owner and cut_ticket and "cut" in (r.get("ceiling") or {})):
        raise Refused(f"{aid} has {len(ids)} joined requests: a fused start needs --owner, --cut-ticket and --cut")
    clash = [x for x in ids if subject(led.ids[x])["kind"] in REVIEW_KINDS
             and subject(led.ids[x])["ticket"] == (cut_ticket or "").strip()]
    if clash:
        raise Refused(f"cut ticket {cut_ticket.strip()} is the ticket of fused review request {clash[0]}: its gate "
                      "would stop at that joined request; name a new cut ticket")
    out = dict(r)
    if owner:
        resolved = owner_of(owner)
        if not resolved:
            raise Refused(f"owner: {owner} does not resolve to one terminal program; settle ownership through the "
                          "coordination flow first")
        out["owner"] = resolved
    if cut_ticket:
        out["cut_ticket"] = cut_ticket.strip()
    return dict(out, fused=ids) if ids else out


def start_text(aid, d, ids):
    """The fused start's one message per destination, listing every id it covers there."""
    ceil = json.dumps(d["ceiling"], sort_keys=True) if d.get("ceiling") else "none"
    return (f"[admission {aid}] started ({effective(d)} by {d['decided_by']}) and covers your {', '.join(ids)}: "
            f"{d['reason']}; owner {d.get('owner')}; cut ticket {d.get('cut_ticket')}; ceiling {ceil}; next: do not "
            "start these separately")


def join_text(led, rid, d, ev, now):
    """The join's verdict payload (§5): the target, its counts after the join, and whether this request counted."""
    into, ps = d["into"], led.ids[d["into"]]
    earlier = rid in fused_on(ps)
    miss = (False, f"covered by an earlier start on {into}" if earlier else "not a member")
    hit = next(((c, why) for m, c, why in ev["members"] if m == rid), miss)
    counted = "this request counted" if hit[0] else f"this request did not count ({hit[1]})"
    told = (f"{into}'s earlier start covered it: no second message" if earlier
            else f"you are told when {into} starts")
    return (f"[admission {rid}] joined into {into} ({subject(ps)['ticket']}, {label(ps, now)}) by {d['decided_by']}: "
            f"{d['reason']}; {into} now has {counts_text(ev)}; {counted}; next: stop; {told}; appeal or withdraw: "
            f"{CMD} appeal|withdraw --id {rid} …")
