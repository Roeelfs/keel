#!/usr/bin/env python3
"""admit.py - the Overseer's admission ledger and week file: spec reviews are gated by spec-review's admission check
(the `gate` verb); everything else is advisory.

Owner of: the only writer of the admission ledger (`<programs>/admissions.jsonl`) and of the week file
(`<programs>/overseer.week.json`), the verbs and their transport, the role-load block
(`admissions_block`, printed by role_brief.py), the index page model (`page_model`, read by state_index.py) and
the one-time seed migration, and `gate_view` (the `gate` verb spec-review's admission check runs as a subprocess,
reading one JSON object; rules: ../specs/2026-11-30-spec-review-admission-check.md). The row and week schemas and derived state live in admit_schema.py (split only for
the 800-line cap). It reuses jsonl_ledger (lock and line handling), coordinate.World (contact identity
and fold owners) and work_state_store (key checks, timestamps).
Lock order: admissions.jsonl.lock only. Manifests and the session index are read without locks.
Rules: ../specs/2026-11-29-overseer-admission.md
"""
import argparse
import datetime as dt
import json
import os
import re
import secrets
import shutil
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import jsonl_ledger as jl  # noqa: E402
import work_state_store as st  # noqa: E402
from admit_schema import (  # noqa: E402
    BLOCK_BUDGET, CAP_DECIDED, CAP_NOW, CAP_PARKED, CMD, DATE_RX, DECISIONS, DEFAULT_WINDOW_H, GOAL, KINDS, LEDGER,
    Ledger, NOT_MIGRATED, OVERSEER, RANKS, Refused, STATE_OF, TIERS, WEEK, _lock, effective, id_line, iso_week,
    label, last_decision, ledger_path, programs_dir, read_week, requesters, state, subject, this_week,
    validate_row, validate_week, week_path, window_h)


# ---------- the week file's writer ----------

def week_set(draft_path, now, session="", programs=None):
    try:
        with open(draft_path, encoding="utf-8") as fh:
            w = json.load(fh)
    except (OSError, ValueError) as exc:
        raise Refused(f"draft unreadable: {exc}")
    if not isinstance(w, dict):
        raise Refused("draft: expected an object")
    w = dict(w, set_at=st.now_iso(now.timestamp()), session=session or "")
    try:
        validate_week(w, now)
    except st.SchemaError as exc:
        raise Refused(str(exc))
    path = week_path(programs)
    with _lock(programs):
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(w, fh, indent=2)
            fh.write("\n")
        os.replace(tmp, path)
        idx = write_index(now, programs)
    return [f"installed {w['week']}", idx]


def week_show(programs=None):
    try:
        with open(week_path(programs), encoding="utf-8") as fh:
            text = fh.read()
    except FileNotFoundError:
        return ["no week file"]
    _, problem = read_week(programs)
    return [text.rstrip(), f"valid: {'no: ' + problem if problem else 'yes'}"]


# ---------- writers ----------

def write_index(now, programs=None):
    """Re-render index.state.html while the ledger lock is still held, so renders publish in ledger order.
    render_state.write_index takes no lock of its own and builds from the store's programs dir."""
    try:
        import render_state
        if os.path.realpath(programs_dir(programs)) != os.path.realpath(st.PROGRAMS):
            return f"index: not written: programs dir is not the store's ({st.PROGRAMS})"
        return "index: " + render_state.write_index(os.path.join(st.PROGRAMS, "index.state.html"), now)
    except Exception as exc:  # the index is a view: a failed render never fails the write
        return f"index: not written: {type(exc).__name__}: {exc}"


def _world(now, programs, rows):
    import coordinate
    return coordinate.World(now, programs_dir(programs), rows, ledger=[])


def _owner(world, slug):
    return world.owner(slug) if slug in world.manifests else None


def _payload(target, message):
    return ("SendMessage this payload now, from a non-final message (the row is already written, so a lost message "
            "still reaches them at their next role load):\n"
            + json.dumps({"to": target, "message": message, "notify_when_idle": True}))


def _new_id(led, now):
    while True:
        aid = f"adm-{now:%Y%m%d}-{secrets.token_hex(3)}"
        if aid not in led.ids:
            return aid


def _same_requester(rows, program, session, world):
    """Is (program, session) a requester of this id? Same program family (fold owners compared), or the same
    session when the request carries no program."""
    for p, s in requesters(rows):
        if p and program and (p == program or (_owner(world, p) or p) == (_owner(world, program) or program)):
            return True
        if not p and s and s == session:
            return True
    return False


def _doorbell_overseer(world, aid, who, s, what):
    target, why = world.contact(OVERSEER)
    if not target:
        return f"ledger-only: {OVERSEER} {why}; the row reaches the Overseer in its next role load's queue"
    msg = (f"[admission {aid}] {who} requests {s['kind']} for {s['ticket']} (track {s['track']}): {what} — decide "
           f"with: {CMD} admit|amend|park|kill --program {OVERSEER} --id {aid} --reason \"…\"")
    return _payload(target, msg)


def _file(now, session, ticket, track, kind, what, why_now, smallest_cut, est_lanes, program=None,
          track_step=None, blocks=(), programs=None, rows=None):
    """Write one request (or join the open id) and print prior verdicts, never applying them.
    -> (id, "new" | "joined" | None for an id already open to this requester, output lines)."""
    ticket = (ticket or "").strip()
    if kind not in KINDS:
        raise Refused(f"kind: one of {KINDS}")
    world = _world(now, programs, rows)
    if program and program not in world.manifests:
        raise Refused(f"no program {program}: --program must name a program with a manifest")
    if not program and not session:
        raise Refused("no requester identity: pass --program or --session")
    who = program or session
    with _lock(programs):
        led = Ledger(programs)
        led.refuse_writes()
        prior = [(aid, rs) for aid, rs in led.ids.items() if subject(rs)["ticket"] == ticket]
        out = [f"prior: {aid} {label(rs, now)}" for aid, rs in prior] or ["prior: none"]
        open_ = next(((aid, rs) for aid, rs in prior if subject(rs)["kind"] == kind
                      and state(rs, now) in ("pending", "timed-out")), None)
        if open_ and _same_requester(open_[1], program, session, world):
            aid, rs = open_
            out.append(f"id {aid} already open; no new row")
            out.append(_doorbell_overseer(world, aid, who, subject(rs), what))
            return aid, None, out
        aid = open_[0] if open_ else _new_id(led, now)
        first = next((r for r in open_[1] if r["verb"] == "request"), None) if open_ else None
        deadline = first["deadline"] if first else st.now_iso(now.timestamp() + window_h(programs) * 3600)
        r = {"ts": st.now_iso(now.timestamp()), "id": aid, "verb": "request", "session": session or "",
             "ticket": ticket, "track": track, "blocks": list(blocks), "kind": kind, "what": what,
             "why_now": why_now, "smallest_cut": smallest_cut, "est_lanes": est_lanes, "deadline": deadline}
        if program:
            r["program"] = program
        if track_step:
            r["track_step"] = track_step
        try:
            jl.append(ledger_path(programs), r, validate_row)
        except st.SchemaError as exc:
            raise Refused(str(exc))
        if open_:
            out.append(f"id {aid} joined as another requester (deadline {deadline})"
                       + (f"; track differs: {subject(open_[1])['track']}" if subject(open_[1])["track"] != track else ""))
        else:
            out.append(f"id {aid}")
        out.append(_doorbell_overseer(world, aid, who, r, what))
        out.append(write_index(now, programs))
    return aid, "joined" if open_ else "new", out


def request(*args, **kw):
    """Write one request (or join the open id) and print prior verdicts, never applying them. -> output lines."""
    return _file(*args, **kw)[2]


# ---------- the spec-review gate's read: what the ledger says about one (ticket, kind) ----------

class GateRefused(Refused):
    def __init__(self, source, text):
        super().__init__(text)
        self.source = source


def _expired(d, now):
    exp = (d.get("ceiling") or {}).get("expires")
    return bool(exp) and effective(d) in ("admit", "amend") and now.strftime("%Y-%m-%d") > exp


def _answer(led, ticket, kind, now):
    """First match wins (spec 2026-11-30 §3): the latest-opened non-withdrawn id of this kind for the ticket, else
    the latest founder ruling whose subject kind is this kind or census. -> (id, rows, rule) or (None, None, None)."""
    mine = [(a, rs) for a, rs in led.ids.items() if subject(rs)["ticket"] == ticket]
    ids = sorted([(a, rs) for a, rs in mine if subject(rs)["kind"] == kind and state(rs, now) != "withdrawn"],
                 key=lambda x: subject(x[1])["ts"])
    if ids:
        return ids[-1] + ("id",)
    ruled = sorted([(a, rs) for a, rs in mine if subject(rs)["kind"] in (kind, "census") and state(rs, now) == "ruled"],
                   key=lambda x: last_decision(x[1])["ts"])
    return ruled[-1] + ("standing",) if ruled else (None, None, None)


def _view(aid, rs, rule, now, session, world):
    v = {"id": aid, "rule": rule, "state": "none", "verdict": None, "decided_by": None, "decision_ts": None,
         "ceiling": None, "changes": None, "reason": None, "revisit_when": None, "rank": None, "quote": None,
         "deadline": None, "subject_kind": None, "requester": False, "ruling_cmd": None}
    if not aid:
        return v
    d = last_decision(rs) or {}
    if d and _expired(d, now):
        return dict(v, reason=f"{aid} expired on {d['ceiling']['expires']}")
    req = next((r for r in rs if r["verb"] == "request"), {})
    v.update(state=state(rs, now), verdict=effective(d) if d else None, decided_by=d.get("decided_by"),
             decision_ts=d.get("ts"), ceiling=d.get("ceiling"), changes=d.get("changes"), reason=d.get("reason"),
             revisit_when=d.get("revisit_when"), rank=d.get("rank"), quote=d.get("quote"),
             deadline=req.get("deadline"), subject_kind=subject(rs)["kind"],
             requester=bool(session) and _same_requester(rs, None, session, world),
             ruling_cmd=f"{CMD} ruling --id {aid} --verdict admit|amend|park|kill --quote \"<founder's words>\" "
                        "--reason \"…\"")
    return v


def gate_view(now, session, ticket, track, kind, what, why_now, smallest_cut, est_lanes, programs=None, rows=None):
    """One locked operation: read what the ledger says about (ticket, kind); file the request when it says nothing,
    join a pending or timed-out id the caller is not yet on, and write nothing otherwise. Raises GateRefused
    (no row written) on every source problem. -> the view dict."""
    d = programs_dir(programs)
    base = {"source": "ok", "programs_dir": d, "ledger_rows": 0, "bad_rows": 0, "filed": None, "doorbell": None}
    ticket = (ticket or "").strip()
    has_ledger = os.path.exists(ledger_path(programs))
    if not has_ledger and not os.path.isfile(os.path.join(d, f"{OVERSEER}.json")):
        return dict(base, source="no_overseer", **_view(None, None, None, now, session, None))
    if not has_ledger:
        raise GateRefused("ledger_missing", "ledger missing while the overseer program exists")
    world = _world(now, programs, rows)
    with _lock(programs):
        led = Ledger(programs)
        if led.error:
            raise GateRefused("ledger_unreadable", f"ledger unreadable: {led.error}")
        if led.legacy:
            raise GateRefused("not_migrated", NOT_MIGRATED)
        if led.bad:
            raise GateRefused("malformed_rows", f"{led.bad} malformed ledger rows")
        if not session:
            raise GateRefused("no_identity", "no requester identity")
        base.update(ledger_rows=led.rows)
        v = _view(*_answer(led, ticket, kind, now), now, session, world)
        if v["state"] in ("none", "pending", "timed-out"):
            filed = None
            if v["state"] == "none" or not v["requester"]:
                _, filed, _ = _file(now, session, ticket, track, kind, what, why_now, smallest_cut, est_lanes,
                                    programs=programs, rows=rows)
                led = Ledger(programs)
                base.update(ledger_rows=led.rows)
                v = _view(*_answer(led, ticket, kind, now), now, session, world)
            v.update(filed=filed, doorbell=_doorbell_overseer(world, v["id"], session, subject(led.ids[v["id"]]), what))
    return dict(base, **v)


def _ceiling(cut=None, review_tier=None, lanes_max=None, legal_lane=None, expires=None, note=None):
    c = {k: v for k, v in (("cut", cut), ("review_tier", review_tier), ("lanes_max", lanes_max),
                           ("legal_lane", legal_lane), ("expires", expires), ("note", note)) if v is not None}
    return c or None


def _next_step(verdict, d):
    return {"admit": "start", "amend": f"apply the changes ({d.get('changes', '')}), then start",
            "park": f"stop and take the next item; revisit when: {d.get('revisit_when', '')}",
            "kill": "close it with the reason"}[verdict]


def _deliver(world, aid, rows, d):
    """One payload or ledger-only line per requester; a ruling on an id with no request goes to the programs whose
    bindings hold the ticket. A folded requester resolves to its terminal owner."""
    s = subject(rows)
    verdict = effective(d)
    ceil = json.dumps(d["ceiling"], sort_keys=True) if d.get("ceiling") else "none"
    msg = (f"[admission {aid}] {verdict} by {d['decided_by']} for {s['kind']} {s['ticket']}: {d['reason']}; "
           f"ceiling {ceil}; next: {_next_step(verdict, d)}")
    reqs = requesters(rows)
    if not reqs:
        reqs = [(p, "") for p, m in sorted(world.manifests.items()) if _owner(world, p) == p
                and any(b.get("ticket") == s["ticket"] for x in world.members(p)
                        for b in (world.manifests.get(x) or {}).get("bindings") or [])]
        if not reqs:
            return ["ledger-only: no requester and no program binds this ticket"]
    out = []
    for program, session in reqs:
        if program:
            owner = _owner(world, program)
            if not owner:
                out.append(f"ledger-only: routing problem: {program} has no terminal owner (missing or cyclic fold)")
                continue
            target, why = world.contact(owner)
            name = owner
        else:
            target, why = world.resolve(session)
            name = session
        out.append(_payload(target, msg) if target else f"ledger-only: {name} {why}; the row reaches it at its next "
                                                          "role load (mine block)")
    return out


def _decision_keys(r):
    return {k: v for k, v in r.items() if k not in ("ts", "session", "supersede")}


def decide(now, session, verb, program, aid, reason, changes=None, revisit_when=None, rank=None, supersede=None,
           ceiling=None, programs=None, rows=None):
    """The Overseer's verdict on a pending id (or, with --supersede, on one it already answered)."""
    if verb not in DECISIONS:
        raise Refused(f"verb: one of {DECISIONS}")
    if program != OVERSEER:
        raise Refused(f"{verb} needs --program {OVERSEER}")
    world = _world(now, programs, rows)
    with _lock(programs):
        led = Ledger(programs)
        led.refuse_writes()
        rs = led.ids.get(aid)
        if not rs:
            raise Refused(f"unknown id {aid}")
        if not session or any(r["verb"] == "request" and r["session"] == session for r in rs):
            raise Refused(f"a requester of {aid} cannot decide it")
        s = state(rs, now)
        if s in ("timed-out", "appealed", "ruled"):
            raise Refused(f"{aid} is {s}: the founder holds it; only `ruling` changes it")
        if s == "withdrawn":
            raise Refused(f"{aid} is withdrawn")
        r = {"ts": st.now_iso(now.timestamp()), "id": aid, "verb": verb, "session": session or "",
             "decided_by": OVERSEER, "reason": reason}
        for k, v in (("changes", changes), ("revisit_when", revisit_when), ("rank", rank), ("ceiling", ceiling),
                     ("supersede", supersede)):
            if v is not None:
                r[k] = v
        d = last_decision(rs)
        if d is not None and _decision_keys(d) == _decision_keys(r):
            return [f"{aid} already {label(rs, now)}: identical verdict, no new row"] + _deliver(world, aid, rs, d)
        if d is not None and not supersede:
            raise Refused(f"{aid} already answered ({label(rs, now)}); pass --supersede \"<why>\" to decide again")
        try:
            jl.append(ledger_path(programs), r, validate_row)
        except st.SchemaError as exc:
            raise Refused(str(exc))
        return [f"{aid} {STATE_OF[verb]}"] + _deliver(world, aid, rs + [r], r) + [write_index(now, programs)]


def _requester_check(rs, program, session, world):
    if not any(p or s for p, s in requesters(rs)):
        raise Refused("no requester identity on the request")
    if not _same_requester(rs, program, session, world):
        raise Refused("only a requester of this id (same program, or same session when the request has none) may")


def appeal(now, session, aid, text, program=None, programs=None, rows=None):
    world = _world(now, programs, rows)
    with _lock(programs):
        led = Ledger(programs)
        led.refuse_writes()
        rs = led.ids.get(aid)
        if not rs:
            raise Refused(f"unknown id {aid}")
        _requester_check(rs, program, session, world)
        s = state(rs, now)
        if s not in ("amended", "parked", "killed"):
            raise Refused(f"{aid} is {s}: an appeal needs amended, parked or killed")
        r = {"ts": st.now_iso(now.timestamp()), "id": aid, "verb": "appeal", "session": session or "", "text": text}
        if program:
            r["program"] = program
        try:
            jl.append(ledger_path(programs), r, validate_row)
        except st.SchemaError as exc:
            raise Refused(str(exc))
        return [f"{aid} appealed", "goes to the founder: it shows under Needs you on the index; the Overseer sees it at "
                                   "its next role load", write_index(now, programs)]


def withdraw(now, session, aid, reason, program=None, programs=None, rows=None):
    world = _world(now, programs, rows)
    with _lock(programs):
        led = Ledger(programs)
        led.refuse_writes()
        rs = led.ids.get(aid)
        if not rs:
            raise Refused(f"unknown id {aid}")
        _requester_check(rs, program, session, world)
        s = state(rs, now)
        if s not in ("pending", "timed-out", "parked"):
            raise Refused(f"{aid} is {s}: withdraw needs pending, timed-out or parked")
        r = {"ts": st.now_iso(now.timestamp()), "id": aid, "verb": "withdraw", "session": session or "",
             "reason": reason}
        if program:
            r["program"] = program
        try:
            jl.append(ledger_path(programs), r, validate_row)
        except st.SchemaError as exc:
            raise Refused(str(exc))
        return [f"{aid} withdrawn", write_index(now, programs)]


def ruling(now, session, verdict, quote, reason, aid=None, new=None, changes=None, revisit_when=None, rank=None,
           ceiling=None, programs=None, rows=None):
    """Relay the founder's decision. `new` = {ticket, track, kind, blocks, track_step?, program?} opens an id."""
    world = _world(now, programs, rows)
    with _lock(programs):
        led = Ledger(programs)
        led.refuse_writes()
        r = {"ts": st.now_iso(now.timestamp()), "verb": "ruling", "session": session or "", "decided_by": "founder",
             "verdict": verdict, "quote": quote, "reason": reason}
        if new is not None:
            aid = _new_id(led, now)
            rs = []
            r.update({k: v for k, v in new.items() if v is not None})
            if "ticket" in r:
                r["ticket"] = r["ticket"].strip()
        else:
            rs = led.ids.get(aid)
            if not rs:
                raise Refused(f"unknown id {aid}")
            if state(rs, now) == "withdrawn":
                raise Refused(f"{aid} is withdrawn")
        r["id"] = aid
        for k, v in (("changes", changes), ("revisit_when", revisit_when), ("rank", rank), ("ceiling", ceiling)):
            if v is not None:
                r[k] = v
        try:
            jl.append(ledger_path(programs), r, validate_row)
        except st.SchemaError as exc:
            raise Refused(str(exc))
        return [f"{aid} ruled: {verdict}"] + _deliver(world, aid, rs + [r], r) + [write_index(now, programs)]


# ---------- the one-time seed migration ----------

def _seed_row(r):
    out = {"verb": "ruling"}
    for k, v in r.items():
        if k == "ts" and isinstance(v, str) and DATE_RX.match(v):
            v = v + "T00:00:00Z"
        if k == "requester_session":
            k, v = "session", v or ""
        if k in ("program", "track_step", "revisit_when", "actual") and v is None:
            continue
        out[k] = v
    out.setdefault("session", "")
    out["quote"] = "Approve"
    if ("revisit_when" in out) != (out.get("verdict") == "park"):
        raise st.SchemaError("revisit_when must be on every park row and on no other")
    validate_row(out)
    return out


def migrate_seed(now, apply=False, programs=None):
    path = ledger_path(programs)
    with _lock(programs):
        try:
            with open(path, encoding="utf-8") as fh:
                lines = fh.readlines()
        except FileNotFoundError:
            lines = []
        except OSError as exc:
            raise Refused(f"ledger unreadable: {exc}")
        out, counts, n = [], {}, 0
        for line in lines:
            try:
                r = json.loads(line)
            except ValueError:
                out.append(line)
                continue
            if not isinstance(r, dict) or "verb" in r:
                out.append(line)
                continue
            try:
                new = _seed_row(r)
            except st.SchemaError as exc:
                raise Refused(f"{r.get('id', '(no id)')}: {exc}")
            for k in sorted(set(r) | set(new)):
                if k == "requester_session":
                    counts["requester_session -> session"] = counts.get("requester_session -> session", 0) + 1
                elif k not in new:
                    counts[f"{k} omitted"] = counts.get(f"{k} omitted", 0) + 1
                elif k not in r:
                    counts[f"{k} added"] = counts.get(f"{k} added", 0) + 1
                elif r[k] != new[k]:
                    counts[f"{k} rewritten"] = counts.get(f"{k} rewritten", 0) + 1
            out.append(json.dumps(new, sort_keys=True) + "\n")
            n += 1
        if not n:
            return ["already migrated"]
        report = [f"  {k}: {v}" for k, v in sorted(counts.items())]
        if not apply:
            return [f"dry run: would migrate {n} rows"] + report
        backup = path + ".pre-migrate"
        if os.path.exists(backup):
            raise Refused(f"backup {backup} already exists; it is never overwritten")
        shutil.copyfile(path, backup)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.writelines(out)
        os.replace(tmp, path)
        return [f"migrated {n} rows; backup {backup}"] + report + [write_index(now, programs)]


# ---------- readers: mine, show, queue, rulings ----------

def _manifests(programs):
    return st.read_all(programs_dir(programs))


def _family(slug, manifests):
    import program_family as pf
    owner = pf.terminal_owner(slug, manifests) if slug in manifests else None
    if not owner:
        return None, {slug}
    return owner, {s for s in manifests if pf.terminal_owner(s, manifests) == owner}


def own_ids(led, slug=None, session=None, manifests=None):
    """Ids whose request names the program's fold family (or the session), or whose ticket that family binds."""
    out = []
    if slug is not None:
        _, fam = _family(slug, manifests or {})
        bound = {b.get("ticket") for s in fam for b in (manifests.get(s) or {}).get("bindings") or []}
        for aid, rs in led.ids.items():
            if any(r.get("program") in fam for r in rs if r["verb"] == "request") or subject(rs)["ticket"] in bound:
                out.append(aid)
    else:
        out = [aid for aid, rs in led.ids.items() if any(r["verb"] == "request" and r["session"] == session
                                                         for r in rs)]
    return out


def _readable(programs):
    led = Ledger(programs)
    if led.error:
        raise Refused(f"ledger unreadable: {led.error}")
    return led


def _skipped(led):
    return ([f"{led.bad} unreadable rows skipped"] if led.bad else []) + ([NOT_MIGRATED] if led.legacy else [])


def mine(now, slug=None, session=None, all_=False, programs=None):
    led = _readable(programs)
    ids = own_ids(led, slug, session, _manifests(programs))
    out = []
    for aid in ids:
        rs = led.ids[aid]
        s = state(rs, now)
        if s == "withdrawn" or (not all_ and s in ("admitted", "amended", "killed", "ruled")
                                and not this_week(last_decision(rs)["ts"], now)):
            continue
        out.append(id_line(aid, rs, now, f" [{label(rs, now)}]"))
    return (out or ["No admissions."]) + _skipped(led)


def show(now, aid, programs=None):
    led = _readable(programs)
    rs = led.ids.get(aid)
    if not rs:
        raise Refused(f"unknown id {aid}")
    return [f"{aid} {label(rs, now)}"] + [f"- {r['ts']} {r['verb']}: " + json.dumps(
        {k: v for k, v in r.items() if k not in ("ts", "id", "verb")}, sort_keys=True) for r in rs]


def queue_ids(led, now):
    return [aid for aid, rs in led.ids.items() if state(rs, now) in ("pending", "timed-out", "appealed")]


def queue(now, programs=None):
    led = _readable(programs)
    lines = [id_line(aid, led.ids[aid], now, f" [{state(led.ids[aid], now)}]") for aid in queue_ids(led, now)]
    return [f"queue ({len(lines)}):"] + (lines or ["- empty"]) + _skipped(led)


def standing(led, now):
    """The founder's standing rulings grouped by rank, whatever week they were made."""
    out = {k: [] for k in RANKS + ("unranked",)}
    for aid, rs in led.ids.items():
        d = last_decision(rs)
        if d is not None and d["verb"] == "ruling" and state(rs, now) != "withdrawn":
            out[d.get("rank") or "unranked"].append(aid)
    return out


def rulings(now, rank=None, programs=None):
    led = _readable(programs)
    groups = standing(led, now)
    total = sum(len(v) for v in groups.values())
    out = [f"standing rulings ({total}): " + ", ".join(f"{k} {len(v)}" for k, v in groups.items() if v or k in RANKS)]
    for k, ids in groups.items():
        if (rank and k != rank) or not ids:
            continue
        out.append(f"{k} ({len(ids)}):")
        out += [id_line(aid, led.ids[aid], now, f" [{label(led.ids[aid], now)}]") for aid in ids]
    return out + _skipped(led)


# ---------- the role-load block (display only) ----------

def _now_lines(w, problem, now):
    if not w:
        return [f"This week's NOW: none ({problem}; default {DEFAULT_WINDOW_H} h window)"]
    stale = "" if w["week"] == iso_week(now) else f" (stale week {w['week']})"
    out = [f"This week's NOW ({w['week']}{stale}):"]
    for ln in w["lines"]:
        items = [e.get("ticket") or e.get("program") for e in ln["now"]]
        more = f"; +{len(items) - CAP_NOW} more: admit.py week --show" if len(items) > CAP_NOW else ""
        out.append(f"- {ln['line']} ({ln['current_step']}): " + (", ".join(
            f"{i + 1}. {x}" for i, x in enumerate(items[:CAP_NOW])) or "none") + more)
    return out


def _capped(lines, cap, more):
    return lines if len(lines) <= cap else lines[:cap] + [f"- +{len(lines) - cap} more: {more}"]


def _parked_sort(led, ids):
    rank = {"NEXT": 0, "PARKED": 1}
    return sorted(ids, key=lambda a: rank.get(last_decision(led.ids[a]).get("rank"), 2))


def admissions_block(slug, session, now, programs=None):
    """The block role_brief prints after the peer view. Raises on an unreadable ledger (the load degrades)."""
    led = Ledger(programs)
    if led.error:
        raise RuntimeError(f"ledger unreadable: {led.error}")
    w, problem = read_week(programs)
    head = "Admissions (spec reviews gated; the rest advisory)" + (f"; {led.bad} unreadable rows skipped" if led.bad else "")
    out = [head] + ([f"- {NOT_MIGRATED}"] if led.legacy else [])
    more = f"admit.py mine --program {slug}"
    if slug == OVERSEER:
        q = queue_ids(led, now)
        out += [f"Queue ({len(q)}), decide all in one batched turn:"]
        out += [id_line(a, led.ids[a], now, f" [{state(led.ids[a], now)}]") for a in q] or ["- empty"]
        if w:
            out += ["Budgets:"] + [f"- {ln['line']}: {ln['budget_lanes']} lanes, {len(ln['now'])} NOW"
                                   for ln in w["lines"]]
        ruled = [a for a, rs in led.ids.items() if rs[-1]["verb"] == "ruling" and this_week(rs[-1]["ts"], now)
                 and any(r["verb"] in DECISIONS for r in rs)]
        out += [f"Founder rulings this week on ids you answered ({len(ruled)}):"]
        out += [id_line(a, led.ids[a], now, f" [{label(led.ids[a], now)}]") for a in ruled] or ["- none"]
    else:
        mine_ids = own_ids(led, slug, None, _manifests(programs))
        live = [a for a in mine_ids if state(led.ids[a], now) in ("pending", "timed-out", "appealed")]
        out += [f"Yours open ({len(live)}):"]
        out += [id_line(a, led.ids[a], now, f" [{state(led.ids[a], now)}]") for a in live] or ["- none"]
        dec = [a for a in mine_ids if state(led.ids[a], now) not in ("pending", "timed-out", "appealed", "withdrawn")
               and this_week(last_decision(led.ids[a])["ts"], now)]
        out += [f"Decided this week ({len(dec)}):"]
        out += _capped([id_line(a, led.ids[a], now, f" [{label(led.ids[a], now)}]") for a in dec], CAP_DECIDED, more)
        parked = _parked_sort(led, [a for a in mine_ids if effective(last_decision(led.ids[a])) == "park"
                                    and state(led.ids[a], now) in ("parked", "ruled")])
        out += [f"Parked ({len(parked)}):"]
        out += _capped([id_line(a, led.ids[a], now, f" [{last_decision(led.ids[a]).get('rank') or 'PARKED'}; revisit "
                                                    f"when: {last_decision(led.ids[a]).get('revisit_when', '?')}]")
                        for a in parked], CAP_PARKED, more)
    out += _now_lines(w, problem, now)
    out.append(f"Request before a new spec or build: {CMD} request --program {slug} --ticket <id> --track "
               "<line|core|none> --kind spec|build|burn --what \"…\" --why-now \"…\" --smallest-cut \"…\" "
               "--est-lanes <n>")
    text = "\n".join(out)
    size = len(text.encode("utf-8"))
    return text + (f"\nover budget: {size}" if size > BLOCK_BUDGET else "")


# ---------- the page model ----------

def goal_lines(programs=None):
    try:
        with open(os.path.join(programs_dir(programs), GOAL), encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return []
    m = re.search(r"^##\s+End goal\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    return [ln.strip() for ln in (m.group(1) if m else "").splitlines() if ln.strip()][:2]


def _item(aid, rs, now):
    s = subject(rs)
    req = next((r for r in rs if r["verb"] == "request"), {})
    d = last_decision(rs) or {}
    return {"id": aid, "kind": s["kind"], "ticket": s["ticket"], "track": s["track"], "ts": s["ts"],
            "what": req.get("what") or s.get("reason") or "", "program": req.get("program") or s.get("program"),
            "deadline": req.get("deadline"), "state": state(rs, now), "label": label(rs, now),
            "verdict": effective(d) if d else None, "decided_by": d.get("decided_by"), "decided_at": d.get("ts"),
            "ceiling": d.get("ceiling"), "rank": d.get("rank"), "revisit_when": d.get("revisit_when"),
            "command": f"{CMD} ruling --id {aid} --verdict admit|amend|park|kill --quote \"<founder's words>\" "
                       "--reason \"…\""}


def page_model(now, programs=None):
    """The index's Plan, Admissions and Needs you sections. A source that cannot be read says why, never zero."""
    d = programs_dir(programs)
    w, problem = read_week(programs)
    present = any(os.path.exists(os.path.join(d, f)) for f in (LEDGER, WEEK, GOAL))
    out = {"ok": True, "why": None, "present": present, "goal": goal_lines(programs),
           "week": {"id": w["week"] if w else None, "current": bool(w) and w["week"] == iso_week(now),
                    "problem": problem, "window_h": w["answer_window_h"] if w else DEFAULT_WINDOW_H},
           "lines": w["lines"] if w else [], "burn": w["burn"] if w else [], "pending": [], "decided_week": [],
           "parked": [], "needs_you": [], "standing": {k: [] for k in RANKS}, "ledger_rows": 0, "bad_rows": 0}
    led = Ledger(programs)
    if led.error or led.legacy:
        return dict(out, ok=False, why=f"ledger unreadable: {led.error}" if led.error else NOT_MIGRATED)
    items = {aid: _item(aid, rs, now) for aid, rs in led.ids.items()}
    for aid, it in items.items():
        if it["state"] == "pending":
            out["pending"].append(it)
        elif it["state"] in ("timed-out", "appealed"):
            out["needs_you"].append(it)
        if it["verdict"] and it["state"] != "withdrawn" and this_week(it["decided_at"], now):
            out["decided_week"].append(it)
        if it["verdict"] == "park" and it["state"] in ("parked", "ruled"):
            out["parked"].append(it)
    out["decided_week"].sort(key=lambda i: i["decided_at"], reverse=True)
    out["parked"].sort(key=lambda i: {"NEXT": 0, "PARKED": 1}.get(i["rank"], 2))
    for k, ids in standing(led, now).items():
        out["standing"].setdefault(k, [])
        out["standing"][k] = [items[a] for a in ids]
    if not out["standing"].get("unranked"):
        out["standing"].pop("unranked", None)
    out.update(ledger_rows=led.rows, bad_rows=led.bad)
    return out


# ---------- CLI ----------

def _gate_cli(a, now):
    """One JSON object on stdout on every exit: the view (exit 0) or {ok: false, source, output} (exit 1)."""
    try:
        v = gate_view(now, a.session, a.ticket, a.track, a.kind, a.what, a.why_now, a.smallest_cut, a.est_lanes)
        ok, out = True, dict(v, ok=True)
    except GateRefused as exc:
        ok, out = False, {"ok": False, "source": exc.source, "output": [f"refused: {exc}"]}
    except (Refused, st.SchemaError, OSError) as exc:
        ok, out = False, {"ok": False, "source": "refused", "output": [f"refused: {exc}"]}
    print(json.dumps(out, sort_keys=True))
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name, **extra):
        p = sub.add_parser(name)
        p.add_argument("--session", default=os.environ.get("CLAUDE_SESSION_ID", ""))
        p.add_argument("--json", action="store_true")
        for k, kw in extra.items():
            p.add_argument(f"--{k}", **kw)
        return p
    req = {"required": True}
    ceil = {"cut": {}, "review-tier": {"choices": TIERS}, "lanes-max": {"type": int},
            "legal-lane": {"choices": ("yes", "no")}, "expires": {}, "note": {}}
    cmd("request", ticket=req, track=req, kind={"required": True, "choices": KINDS}, what=req, **{
        "why-now": req, "smallest-cut": req, "est-lanes": {"required": True, "type": int}, "program": {},
        "track-step": {}, "blocks": {"default": ""}})
    for v in DECISIONS:
        cmd(v, program=req, id=req, reason=req, changes={}, **{"revisit-when": {}, "rank": {"choices": ("NEXT", "PARKED")},
                                                               "supersede": {}}, **ceil)
    cmd("gate", ticket=req, track={"default": "none"}, kind={"default": "review", "choices": KINDS}, what=req, **{
        "why-now": req, "smallest-cut": req, "est-lanes": {"required": True, "type": int}})
    cmd("appeal", id=req, text=req, program={})
    cmd("withdraw", id=req, reason=req, program={})
    cmd("ruling", id={}, new={"action": "store_true"}, verdict={"required": True, "choices": DECISIONS}, quote=req,
        reason=req, changes={}, ticket={}, track={}, kind={"choices": KINDS + ("census",)}, blocks={"default": ""},
        program={}, rank={"choices": RANKS}, **{"revisit-when": {}, "track-step": {}}, **ceil)
    p = cmd("mine", program={}, all={"action": "store_true", "dest": "all_"})
    cmd("show", id=req)
    cmd("queue")
    cmd("rulings", rank={"choices": RANKS})
    p = cmd("week", set={"dest": "draft"}, show={"action": "store_true"})
    cmd("migrate-seed", apply={"action": "store_true"})
    a = ap.parse_args(argv)
    now = dt.datetime.now(dt.timezone.utc)

    def ceiling():
        return _ceiling(a.cut, a.review_tier, a.lanes_max, None if a.legal_lane is None else a.legal_lane == "yes",
                        a.expires, a.note)
    blocks = [b.strip() for b in (getattr(a, "blocks", "") or "").split(",") if b.strip()]
    if a.cmd == "gate":
        return _gate_cli(a, now)
    try:
        if a.cmd == "request":
            out = request(now, a.session, a.ticket, a.track, a.kind, a.what, a.why_now, a.smallest_cut, a.est_lanes,
                          a.program, a.track_step, blocks)
        elif a.cmd in DECISIONS:
            out = decide(now, a.session, a.cmd, a.program, a.id, a.reason, a.changes, a.revisit_when, a.rank,
                         a.supersede, ceiling())
        elif a.cmd == "appeal":
            out = appeal(now, a.session, a.id, a.text, a.program)
        elif a.cmd == "withdraw":
            out = withdraw(now, a.session, a.id, a.reason, a.program)
        elif a.cmd == "ruling":
            if a.new == bool(a.id):
                raise Refused("ruling takes exactly one of --id or --new")
            new = {"ticket": a.ticket, "track": a.track, "kind": a.kind, "blocks": blocks,
                   "track_step": a.track_step, "program": a.program} if a.new else None
            out = ruling(now, a.session, a.verdict, a.quote, a.reason, a.id, new, a.changes, a.revisit_when, a.rank,
                         ceiling())
        elif a.cmd == "mine":
            if not a.program and not a.session:
                raise Refused("mine needs --program or --session")
            out = mine(now, a.program, None if a.program else a.session, a.all_)
        elif a.cmd == "show":
            out = show(now, a.id)
        elif a.cmd == "queue":
            out = queue(now)
        elif a.cmd == "rulings":
            out = rulings(now, a.rank)
        elif a.cmd == "week":
            if bool(a.draft) == a.show:
                raise Refused("week takes exactly one of --set <draft.json> or --show")
            out = week_set(a.draft, now, a.session) if a.draft else week_show()
        else:
            out = migrate_seed(now, a.apply)
        ok = True
    except (Refused, st.SchemaError, OSError) as exc:
        ok, out = False, [f"refused: {exc}"]
    print(json.dumps({"ok": ok, "output": out}) if a.json else "\n".join(out))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
