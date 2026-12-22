#!/usr/bin/env python3
"""admit.py - the Overseer's admission ledger and week file: spec reviews are gated by spec-review's admission check
(the `gate` verb), and a `Role: fix` lane by spawn-lane.sh (the read-only `lane-check` verb, then `lane-claim` at
launch, which records a build admission's one fix lane: founder 2026-12-08); everything else is advisory.

Owner of: the only writer of the admission ledger (`<programs>/admissions.jsonl`) and of the week file
(`<programs>/overseer.week.json`), the verbs and their transport, the one-time seed migration, the CLI, and
`gate_view` (the `gate` verb spec-review's admission check runs as a subprocess, reading one JSON object; rules:
../specs/2026-11-30-spec-review-admission-check.md). The gate's id selection lives in admit_selection.py.
The row and week schemas, derived state, pool membership and evidence live in admit_schema.py; the read-only views
(the pool, the role-load block, the index page model) in admit_views.py; the founder's standing admission file in
admit_standing.py (all split for the 800-line cap). The pool's writes (../specs/2026-12-01-parked-work-pool.md §5,
§7, §9): `join` (a `decide` verb, and `ruling --verdict join`), fused starts that name a resolved owner and a cut
ticket, `--customer` and `--skip-pool`; delivery resolves destinations first, then deduplicates. It reuses
jsonl_ledger (lock and line handling), coordinate.World (contact identity and fold owners) and work_state_store
(key checks, timestamps).
Lock order: admissions.jsonl.lock only. Manifests and the session index are read without locks.
Rules: ../specs/2026-11-29-overseer-admission.md
"""
import datetime as dt
import json
import os
import secrets
import shutil
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import jsonl_ledger as jl  # noqa: E402
import work_state_store as st  # noqa: E402
from admit_schema import (  # noqa: E402
    CMD, DATE_RX, KINDS, Ledger, NOT_MIGRATED, OVERSEER, RANKS, Refused, SKIP_POOL, STARTS, STATE_OF, TIERS, _lock,
    controller, counts_text, effective, evidence, expired, id_line, is_pool_item, label, last_decision, ledger_path,
    kinds_for, programs_dir, read_week, requesters, state, subject, this_week, validate_row, validate_week, week_path,
    window_h)
import admit_pool as ap  # noqa: E402
from admit_pool import QuietParser  # noqa: E402
from admit_selection import _answer, _pick  # noqa: E402
import admit_standing as sa  # noqa: E402
import admit_views as av  # noqa: E402

VERDICTS = ("admit", "amend", "park", "kill", "join")  # the Overseer's five answers; a ruling's verdicts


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
           f"with: {CMD} admit|amend|park|kill|join --program {OVERSEER} --id {aid} --reason \"…\" (join: --into <pool "
           "item>)")
    return _payload(target, msg)


def _answer_or_ring(now, session, program, world, aid, s, what, programs, wrote=False):
    """An open id's next step, inside the caller's lock: a valid standing admission admits it as filed, else the
    Overseer's doorbell. `wrote`: the caller appended a row, so the index is due. -> output lines."""
    standing, warning = sa.read(programs)
    if not standing:
        return ([warning] if warning else []) + [_doorbell_overseer(world, aid, program or session, s, what)] \
            + ([write_index(now, programs)] if wrote else [])
    r = {"ts": st.now_iso(now.timestamp()), "id": aid, "verb": "admit", "session": session or "",
         "decided_by": OVERSEER, "reason": f"standing admission since {standing['since']}, founder: \"{standing['quote']}\""}
    return _commit(now, world, aid, r, programs, filer=(program, session)) + [f"next: start; {r['reason']}"]


def _file(now, session, ticket, track, kind, what, why_now, smallest_cut, est_lanes, program=None,
          track_step=None, blocks=(), programs=None, rows=None, customer=None, *, join_id=None):
    """Write one request (or join the open id) and print prior verdicts, never applying them.
    The gate can supply its selected open id while holding the ledger lock.
    -> (id, "new" | "joined" | None for an id already open to this requester, output lines)."""
    ticket = (ticket or "").strip()
    if kind not in KINDS:
        raise Refused(f"kind: one of {KINDS}")
    if not program and not session:
        raise Refused("no requester identity: pass --program or --session")
    with _lock(programs):  # manifests and the goal page are read inside the lock that covers the append
        world = _world(now, programs, rows)
        if program and program not in world.manifests:
            raise Refused(f"no program {program}: --program must name a program with a manifest")
        ap.check_customer(customer, programs)
        led = Ledger(programs)
        led.refuse_writes()
        prior = [(aid, rs) for aid, rs in led.ids.items() if subject(rs)["ticket"] == ticket]
        out = [f"prior: {aid} {label(rs, now)}" for aid, rs in prior] or ["prior: none"]
        open_ = (join_id, led.ids[join_id]) if join_id else _pick(
            [(aid, rs) for aid, rs in prior if subject(rs)["kind"] in kinds_for(kind)
             and state(rs, now) in ("pending", "timed-out")], now)
        if open_ and _same_requester(open_[1], program, session, world):
            aid, rs = open_
            out.append(f"id {aid} already open; no new row")
            return aid, None, out + _answer_or_ring(now, session, program, world, aid, subject(rs), what, programs)
        aid = open_[0] if open_ else _new_id(led, now)
        first = next((r for r in open_[1] if r["verb"] == "request"), None) if open_ else None
        deadline = first["deadline"] if first else st.now_iso(now.timestamp() + window_h(programs) * 3600)
        r = {"ts": st.now_iso(now.timestamp()), "id": aid, "verb": "request", "session": session or "",
             "ticket": ticket, "track": track, "blocks": list(blocks), "kind": kind, "what": what,
             "why_now": why_now, "smallest_cut": smallest_cut, "est_lanes": est_lanes, "deadline": deadline}
        r.update({k: v for k, v in (("program", program), ("track_step", track_step), ("customer", customer)) if v})
        try:
            jl.append(ledger_path(programs), r, validate_row)
        except st.SchemaError as exc:
            raise Refused(str(exc))
        if open_:
            out.append(f"id {aid} joined as another requester (deadline {deadline})"
                       + (f"; track differs: {subject(open_[1])['track']}" if subject(open_[1])["track"] != track else ""))
        else:
            out.append(f"id {aid}")
        out += _answer_or_ring(now, session, program, world, aid, r, what, programs, wrote=True)
    return aid, "joined" if open_ else "new", out


def request(*args, **kw):
    """Write one request (or join the open id) and print prior verdicts, never applying them. -> output lines."""
    return _file(*args, **kw)[2]


# ---------- the spec-review gate's read: what the ledger says about one (ticket, kind) ----------

class GateRefused(Refused):
    def __init__(self, source, text):
        super().__init__(text)
        self.source = source


def _view(aid, rs, rule, now, session, world, led=None):
    v = {"id": aid, "rule": rule, "state": "none", "verdict": None, "decided_by": None, "decision_ts": None,
         "ceiling": None, "changes": None, "reason": None, "revisit_when": None, "rank": None, "quote": None,
         "deadline": None, "subject_kind": None, "requester": False, "ruling_cmd": None, "joined": None}
    if not aid:
        return v
    d = last_decision(rs) or {}
    if d and expired(d, now):
        return dict(v, reason=f"{aid} expired on {d['ceiling']['expires']}")
    req = next((r for r in rs if r["verb"] == "request"), {})
    v.update(state=state(rs, now), verdict=effective(d) if d else None, decided_by=d.get("decided_by"),
             decision_ts=d.get("ts"), ceiling=d.get("ceiling"), changes=d.get("changes"), reason=d.get("reason"),
             revisit_when=d.get("revisit_when"), rank=d.get("rank"), quote=d.get("quote"),
             deadline=req.get("deadline"), subject_kind=subject(rs)["kind"],
             requester=bool(session) and _same_requester(rs, None, session, world),
             ruling_cmd=f"{CMD} ruling --id {aid} --verdict admit|amend|park|kill|join --quote \"<founder's words>\" "
                        "--reason \"…\"")
    if v["state"] == "joined" and led is not None:
        v["joined"] = av.joined_view(led, d["into"], controller(rs), now, world)
    return v


def gate_view(now, session, ticket, track, kind, what, why_now, smallest_cut, est_lanes, programs=None, rows=None,
              file=True):
    """One locked operation: read what the ledger says about (ticket, kind); file the request when it says nothing,
    join a pending or timed-out id the caller is not yet on, admit it under a standing admission, and write nothing
    otherwise. `file=False` (the override's read) never writes. Raises GateRefused (no row written) on every source
    problem. -> the view dict."""
    d = programs_dir(programs)
    base = {"source": "ok", "programs_dir": d, "ledger_rows": 0, "bad_rows": 0, "filed": None, "doorbell": None}
    ticket = (ticket or "").strip()
    has_ledger = os.path.exists(ledger_path(programs))
    if not has_ledger and not os.path.isfile(os.path.join(d, f"{OVERSEER}.json")):
        return dict(base, source="no_overseer", **_view(None, None, None, now, session, None))
    if not has_ledger:
        raise GateRefused("ledger_missing", "ledger missing while the overseer program exists")
    world = _world(now, programs, rows)

    def view(led):
        base["ledger_rows"] = led.rows
        return _view(*_answer(led, ticket, kind, now), now, session, world, led)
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
        v = view(led)
        if file and v["state"] in ("none", "pending", "timed-out"):
            filed = None
            if v["state"] == "none" or not v["requester"]:
                join_id = v["id"] if v["state"] != "none" else None
                _, filed, _ = _file(now, session, ticket, track, kind, what, why_now, smallest_cut, est_lanes,
                                    programs=programs, rows=rows, join_id=join_id)
                led = Ledger(programs)
                v = view(led)
            if v["state"] in ("pending", "timed-out"):  # not admitted by the filing itself
                lines = _answer_or_ring(now, session, None, world, v["id"], subject(led.ids[v["id"]]), what, programs)
                v = view(Ledger(programs))
                v["doorbell"] = "\n".join(lines) if v["state"] in ("pending", "timed-out") else None
            v["filed"] = filed
    return dict(base, **v)


def _ceiling(cut=None, review_tier=None, lanes_max=None, legal_lane=None, expires=None, note=None, falsifiers_max=None):
    c = {k: v for k, v in (("cut", cut), ("review_tier", review_tier), ("lanes_max", lanes_max),
                           ("legal_lane", legal_lane), ("expires", expires), ("note", note),
                           ("falsifiers_max", falsifiers_max)) if v is not None}
    return c or None


def _next_step(verdict, d):
    return {"admit": "start", "amend": f"apply the changes ({d.get('changes', '')}), then start",
            "park": f"stop and take the next item; revisit when: {d.get('revisit_when', '')}",
            "kill": "close it with the reason"}[verdict]


def _destination(world, program, session):
    """-> (dedup key, target session | None, the ledger-only line). A folded requester resolves to its owner."""
    if program:
        owner = _owner(world, program)
        if not owner:
            line = f"ledger-only: routing problem: {program} has no terminal owner (missing or cyclic fold)"
            return f"broken:{program}", None, line
        (target, why), name = world.contact(owner), owner
    else:
        (target, why), name = world.resolve(session), session
    return target or f"name:{name}", target, f"ledger-only: {name} {why}; the row reaches it at its next role load " \
                                             "(mine block)"


def _binders(world, ticket):
    return [(p, "") for p, m in sorted(world.manifests.items()) if _owner(world, p) == p
            and any(b.get("ticket") == ticket for x in world.members(p)
                    for b in (world.manifests.get(x) or {}).get("bindings") or [])]


def _deliver(world, led, aid, d, now, filer=None):
    """One payload or ledger-only line per destination (pool spec §7). Every requester of the id, and on a fused
    start every requester of each fused request still not withdrawn, resolves to a destination first; then
    destinations dedupe and each message lists the ids it covers. An id with no request goes to the programs whose
    bindings hold its ticket. `filer`, the (program, session) reading this output now, gets no message. `led` already
    holds the row `d`."""
    rows, verdict = led.ids[aid], effective(d)
    groups = [(aid, requesters(rows) or _binders(world, subject(rows)["ticket"]))]
    groups += [(x, requesters(led.ids[x])) for x in d.get("fused") or []
               if x in led.ids and state(led.ids[x], now) != "withdrawn"]
    dests = {}
    for x, reqs in groups:
        for program, session in reqs:
            key, target, line = _destination(world, program, session)
            ids = dests.get(key, (target, line, []))[2]
            dests[key] = (target, line, ids + ([x] if x not in ids else []))
    if not dests:
        return ["ledger-only: no requester and no program binds this ticket"]
    if filer:
        dests.pop(_destination(world, *filer)[0], None)
    if verdict == "join":
        text = ap.join_text(led, aid, d, evidence(led, world, d["into"]), now)
    elif d.get("fused"):
        text = None
    else:
        s, ceil = subject(rows), json.dumps(d["ceiling"], sort_keys=True) if d.get("ceiling") else "none"
        text = (f"[admission {aid}] {verdict} by {d['decided_by']} for {s['kind']} {s['ticket']}: {d['reason']}; "
                f"ceiling {ceil}; next: {_next_step(verdict, d)}")
    return [_payload(target, text or ap.start_text(aid, d, ids)) if target else line
            for target, line, ids in dests.values()]


def _decision_keys(r):
    """What makes two verdicts identical: the flags, never the derived `fused`."""
    return {k: v for k, v in r.items() if k not in ("ts", "session", "supersede", "fused")}


def _append(programs, r):
    try:
        jl.append(ledger_path(programs), r, validate_row)
    except st.SchemaError as exc:
        raise Refused(str(exc))
    return Ledger(programs)


def _commit(now, world, aid, r, programs, filer=None):
    """Append one decision row and tell everyone it concerns: the one path of a verdict, a ruling and a standing
    admission. Caller holds the lock. -> output lines."""
    led = _append(programs, r)
    return [_receipt(led, world, aid, r, now)] + _deliver(world, led, aid, r, now, filer) + [write_index(now, programs)]


def decide(now, session, verb, program, aid, reason, changes=None, revisit_when=None, rank=None, supersede=None,
           ceiling=None, programs=None, rows=None, into=None, customer=None, owner=None, cut_ticket=None,
           skip_pool=None):
    """The Overseer's verdict on a pending id (or, with --supersede, on one it already answered). A join names its
    pool item; a start on a pool item with members is a fused start (pool spec §5, §7, §9)."""
    if verb not in VERDICTS:
        raise Refused(f"verb: one of {VERDICTS}")
    if program != OVERSEER:
        raise Refused(f"{verb} needs --program {OVERSEER}")
    with _lock(programs):  # manifests and the goal page are read inside the lock that covers the append
        world = _world(now, programs, rows)
        ap.check_customer(customer, programs)
        led = Ledger(programs)
        led.refuse_writes()
        rs = led.ids.get(aid)
        if not rs:
            raise Refused(f"unknown id {aid}")
        if (not session or any(r["verb"] == "request" and r["session"] == session for r in rs)
                or _same_requester(rs, program, "", world)):
            raise Refused(f"a requester of {aid} cannot decide it")
        s = state(rs, now)
        if controller(rs) == "founder":
            raise Refused(f"{aid} is {s}, controlled by a founder ruling: only `ruling` changes it")
        if s in ("timed-out", "appealed"):
            raise Refused(f"{aid} is {s}: the founder holds it; only `ruling` changes it")
        if s == "withdrawn":
            raise Refused(f"{aid} is withdrawn")
        r = {"ts": st.now_iso(now.timestamp()), "id": aid, "verb": verb, "session": session or "",
             "decided_by": OVERSEER, "reason": reason}
        r.update({k: v for k, v in (("changes", changes), ("revisit_when", revisit_when), ("rank", rank),
                                    ("ceiling", ceiling), ("into", into), ("customer", customer),
                                    ("skip_pool", skip_pool), ("supersede", supersede)) if v is not None})
        if verb == "join":
            ap.check_join(led, aid, into, now)
        r = ap.start_keys(led, aid, r, lambda p: _owner(world, p), owner, cut_ticket)
        d = last_decision(rs)
        if d is not None and _decision_keys(d) == _decision_keys(r):
            return [f"{aid} already {label(rs, now)}: identical verdict, no new row"] + _deliver(world, led, aid, d, now)
        if d is not None and not supersede:
            raise Refused(f"{aid} already answered ({label(rs, now)}); pass --supersede \"<why>\" to decide again")
        return _commit(now, world, aid, r, programs)


def _receipt(led, world, aid, r, now):
    """The writer's first line: the new state; a join adds its target's counts, a fused start what it covers."""
    rs, v = led.ids[aid], effective(r)
    if v == "join":
        return f"{aid} {label(rs, now)}; {r['into']} now has {counts_text(evidence(led, world, r['into']))}"
    head = f"{aid} {STATE_OF[r['verb']] if r['verb'] != 'ruling' else 'ruled: ' + v}"
    if r.get("fused"):
        head += f"; fused {', '.join(r['fused'])}; owner {r['owner']}; cut ticket {r['cut_ticket']}"
    return head + (f"; skip: {r['skip_pool']}" if r.get("skip_pool") else "")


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
        if s not in ("amended", "parked", "killed", "joined"):
            raise Refused(f"{aid} is {s}: an appeal needs amended, parked, killed or joined")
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
        if s not in ("pending", "timed-out", "parked", "joined"):
            raise Refused(f"{aid} is {s}: withdraw needs pending, timed-out, parked or joined")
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
           ceiling=None, programs=None, rows=None, into=None, customer=None, owner=None, cut_ticket=None,
           skip_pool=None):
    """Relay the founder's decision. `new` = {ticket, track, kind, blocks, track_step?, program?} opens an id. The
    founder may join any non-withdrawn request and start a founder-controlled pool item (pool spec §5, §7)."""
    if verdict not in VERDICTS:
        raise Refused(f"verdict: one of {VERDICTS}")
    if verdict == "join" and new is not None:
        raise Refused("an opening ruling cannot join: name the request with --id")
    with _lock(programs):  # manifests and the goal page are read inside the lock that covers the append
        world = _world(now, programs, rows)
        ap.check_customer(customer, programs)
        led = Ledger(programs)
        led.refuse_writes()
        r = {"ts": st.now_iso(now.timestamp()), "verb": "ruling", "session": session or "", "decided_by": "founder",
             "verdict": verdict, "quote": quote, "reason": reason}
        if new is not None:
            aid = _new_id(led, now)
            r.update(ap.opening_keys(new))
            if "ticket" in r:
                r["ticket"] = r["ticket"].strip()
        else:
            if aid not in led.ids:
                raise Refused(f"unknown id {aid}")
            if state(led.ids[aid], now) == "withdrawn":
                raise Refused(f"{aid} is withdrawn")
        r["id"] = aid
        r.update({k: v for k, v in (("changes", changes), ("revisit_when", revisit_when), ("rank", rank),
                                    ("ceiling", ceiling), ("into", into), ("customer", customer),
                                    ("skip_pool", skip_pool)) if v is not None})
        if verdict == "join":
            ap.check_join(led, aid, into, now)
        r = ap.start_keys(led, aid, r, lambda p: _owner(world, p), owner, cut_ticket)
        return _commit(now, world, aid, r, programs)


# ---------- the one-time seed migration ----------

def lane_claim(now, session, role, aid, lane, programs=None):
    """spawn-lane.sh's last step before the model starts. Re-runs av.lane_check inside the ledger lock and, when the
    admission carries a counted allowance (a build's one fix lane), appends the `lane` row that spends it. The write
    lives here, not in lane_check, because this file is the ledger's one writer and the lock is what makes two racing
    launches spend one allowance once; lane_check stays read-only for every other caller. -> one line."""
    with _lock(programs):
        ok, line, allowance = av.lane_check(now, role, aid, programs)
        if not ok:
            raise Refused(line)
        if not allowance:
            return line
        _append(programs, {"ts": st.now_iso(now.timestamp()), "id": aid, "verb": "lane", "session": session or "",
                           "role": role, "lane": lane})
        return f"admission {aid}: lane {lane} claims its one {role} lane"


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

def _readable(programs):
    led = Ledger(programs)
    if led.error:
        raise Refused(f"ledger unreadable: {led.error}")
    return led


def _skipped(led):
    return ([f"{led.bad} unreadable rows skipped"] if led.bad else []) + ([NOT_MIGRATED] if led.legacy else [])


def mine(now, slug=None, session=None, all_=False, programs=None):
    led = _readable(programs)
    ids = av.own_ids(led, slug, session, av._manifests(programs))
    out = []
    for aid in ids:
        rs = led.ids[aid]
        s = state(rs, now)
        if s == "withdrawn" or (not all_ and s in ("admitted", "amended", "killed", "ruled")
                                and not this_week(last_decision(rs)["ts"], now)):
            continue
        out.append(id_line(aid, rs, now, f" [{label(rs, now)}]"))
    cov = av.covered(led) if all_ else {}
    out += [f"- {a} covered by a start on {cov[a]}: admit.py show --id {cov[a]}" for a in ids if a in cov]
    return (out or ["No admissions."]) + _skipped(led)


def show(now, aid, programs=None):
    """The id's rows; a joined id names its target with the target's counts; a pool item (or an item with joins)
    adds its deciding actor, reason, revisit condition, evidence and one line per joined request."""
    led = _readable(programs)
    rs = led.ids.get(aid)
    if not rs:
        raise Refused(f"unknown id {aid}")
    out = [f"{aid} {label(rs, now)}"] + [f"- {r['ts']} {r['verb']}: " + json.dumps(
        {k: v for k, v in r.items() if k not in ("ts", "id", "verb")}, sort_keys=True) for r in rs]
    world, d = av.view_world(now, programs), last_decision(rs) or {}
    if state(rs, now) == "joined" and d["into"] in led.ids:
        ps = led.ids[d["into"]]
        tail = f"; {counts_text(evidence(led, world, d['into']))}" if is_pool_item(ps) else ""
        out.append(f"into: {d['into']} {label(ps, now)}{tail}")
    ev = evidence(led, world, aid)
    if is_pool_item(rs) or ev["requests"]:
        out.append(f"decided by {controller(rs)}: {d.get('reason', '')}"
                   + (f"; revisit when: {d['revisit_when']}" if d.get("revisit_when") else ""))
        out.append(f"evidence: {counts_text(ev, now)}")
        for rid, counted, why in ev["members"]:
            m = led.ids[rid]
            what = next((r["what"] for r in m if r["verb"] == "request"), "")
            out.append(f"- {rid} {subject(m)['ticket']} {subject(m)['track']} "
                       f"[{'counted' if counted else 'not counted: ' + why}] — {what}")
    return out + av.fused_lines(led, rs, now)


def queue(now, programs=None):
    led = _readable(programs)
    lines = [id_line(aid, led.ids[aid], now, f" [{state(led.ids[aid], now)}]") for aid in av.queue_ids(led, now)]
    return sa.note(programs) + [f"queue ({len(lines)}):"] + (lines or ["- empty"]) + _skipped(led)


def rulings(now, rank=None, programs=None):
    led = _readable(programs)
    groups = av.standing(led, now)
    total = sum(len(v) for v in groups.values())
    out = [f"standing rulings ({total}): " + ", ".join(f"{k} {len(v)}" for k, v in groups.items() if v or k in RANKS)]
    for k, ids in groups.items():
        if (rank and k != rank) or not ids:
            continue
        out.append(f"{k} ({len(ids)}):")
        out += [id_line(aid, led.ids[aid], now, f" [{label(led.ids[aid], now)}]") for aid in ids]
    return out + _skipped(led)


def pool(now, all_=False, as_json=False, programs=None):
    """The read-only pool view (pool spec §4): lines, or the allowlisted JSON summary."""
    led = _readable(programs)
    view = av.pool(led, av.view_world(now, programs), now, all_)
    return av.pool_json(led, view, now) if as_json else av.pool_lines(led, view, now) + _skipped(led)


# ---------- CLI ----------

def _gate_cli(a, now):
    """One JSON object on stdout on every exit: the view (exit 0) or {ok: false, source, output} (exit 1)."""
    try:
        v = gate_view(now, a.session, a.ticket, a.track, a.kind, a.what, a.why_now, a.smallest_cut, a.est_lanes,
                      file=not a.no_file)
        ok, out = True, dict(v, ok=True)
    except GateRefused as exc:
        ok, out = False, {"ok": False, "source": exc.source, "output": [f"refused: {exc}"]}
    except (Refused, st.SchemaError, OSError) as exc:
        ok, out = False, {"ok": False, "source": "refused", "output": [f"refused: {exc}"]}
    print(json.dumps(out, sort_keys=True))
    return 0 if ok else 1


def _parser():
    ap = QuietParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name, **extra):
        p = sub.add_parser(name)
        p.add_argument("--session", default=os.environ.get("CLAUDE_SESSION_ID", ""))
        p.add_argument("--json", action="store_true")
        for k, kw in extra.items():
            p.add_argument(f"--{k}", **kw)
        return p
    req = {"required": True}
    ceil = {"cut": {}, "review-tier": {"choices": TIERS}, "lanes-max": {"type": int}, "falsifiers-max": {"type": int},
            "legal-lane": {"choices": ("yes", "no")}, "expires": {}, "note": {}}
    start = {"owner": {}, "cut-ticket": {}}
    skip = {"skip-pool": {"choices": SKIP_POOL}}
    cmd("request", ticket=req, track=req, kind={"required": True, "choices": KINDS}, what=req, customer={}, **{
        "why-now": req, "smallest-cut": req, "est-lanes": {"required": True, "type": int}, "program": {},
        "track-step": {}, "blocks": {"default": ""}})
    for v in VERDICTS[:4]:
        cmd(v, program=req, id=req, reason=req, changes={}, **{"revisit-when": {}, "rank": {"choices": ("NEXT", "PARKED")},
                                                               "supersede": {}}, **ceil,
            **(start if v in STARTS else {}), **(skip if v == "admit" else {}))
    cmd("join", program=req, id=req, into=req, reason=req, customer={}, supersede={})
    cmd("gate", ticket=req, track={"default": "none"}, kind={"default": "review", "choices": KINDS}, what=req, **{
        "why-now": req, "smallest-cut": req, "est-lanes": {"required": True, "type": int},
        "no-file": {"action": "store_true"}})
    cmd("appeal", id=req, text=req, program={})
    cmd("withdraw", id=req, reason=req, program={})
    cmd("ruling", id={}, new={"action": "store_true"}, verdict={"required": True, "choices": VERDICTS}, quote=req,
        reason=req, changes={}, ticket={}, track={}, kind={"choices": KINDS + ("census",)}, blocks={"default": ""},
        program={}, rank={"choices": RANKS}, into={}, customer={}, **{"revisit-when": {}, "track-step": {}}, **ceil,
        **start, **skip)
    cmd("lane-check", role=req, id={"default": ""})
    cmd("lane-claim", role=req, id=req, lane=req)
    cmd("mine", program={}, all={"action": "store_true", "dest": "all_"})
    cmd("show", id=req)
    cmd("pool", all={"action": "store_true", "dest": "all_"})
    cmd("queue")
    cmd("standing", program={}, set={"action": "store_true", "dest": "set_"}, clear={"action": "store_true"}, quote={})
    cmd("rulings", rank={"choices": RANKS})
    cmd("week", set={"dest": "draft"}, show={"action": "store_true"})
    cmd("migrate-seed", apply={"action": "store_true"})
    return ap


def _run(a, now):
    """One CLI verb -> its output lines (or, for `pool --json`, the summary dict). Raises Refused."""
    blocks = [b.strip() for b in (getattr(a, "blocks", "") or "").split(",") if b.strip()]
    ceiling = _ceiling(a.cut, a.review_tier, a.lanes_max, None if a.legal_lane is None else a.legal_lane == "yes",
                       a.expires, a.note, a.falsifiers_max) if hasattr(a, "cut") else None
    pool_kw = {k: getattr(a, k, None) for k in ("into", "customer", "owner", "cut_ticket", "skip_pool")}
    if a.cmd == "request":
        return request(now, a.session, a.ticket, a.track, a.kind, a.what, a.why_now, a.smallest_cut, a.est_lanes,
                       a.program, a.track_step, blocks, customer=a.customer)
    if a.cmd in VERDICTS:
        return decide(now, a.session, a.cmd, a.program, a.id, a.reason, getattr(a, "changes", None),
                      getattr(a, "revisit_when", None), getattr(a, "rank", None), a.supersede, ceiling, **pool_kw)
    if a.cmd in ("appeal", "withdraw"):
        return (appeal if a.cmd == "appeal" else withdraw)(now, a.session, a.id, getattr(a, "text", None)
                                                           or a.reason, a.program)
    if a.cmd == "ruling":
        if a.new == bool(a.id):
            raise Refused("ruling takes exactly one of --id or --new")
        new = {"ticket": a.ticket, "track": a.track, "kind": a.kind, "blocks": blocks,
               "track_step": a.track_step, "program": a.program} if a.new else None
        return ruling(now, a.session, a.verdict, a.quote, a.reason, a.id, new, a.changes, a.revisit_when, a.rank,
                      ceiling, **pool_kw)
    if a.cmd == "mine":
        if not a.program and not a.session:
            raise Refused("mine needs --program or --session")
        return mine(now, a.program, None if a.program else a.session, a.all_)
    if a.cmd == "standing":
        return sa.run(now, a.program, a.set_, a.clear, a.quote)
    if a.cmd == "week":
        if bool(a.draft) == a.show:
            raise Refused("week takes exactly one of --set <draft.json> or --show")
        return week_set(a.draft, now, a.session) if a.draft else week_show()
    return {"show": lambda: show(now, a.id), "queue": lambda: queue(now), "rulings": lambda: rulings(now, a.rank),
            "pool": lambda: pool(now, a.all_, a.json), "migrate-seed": lambda: migrate_seed(now, a.apply)}[a.cmd]()


def main(argv=None):
    a = _parser().parse_args(argv)
    now = dt.datetime.now(dt.timezone.utc)
    if a.cmd == "gate":
        return _gate_cli(a, now)
    if a.cmd in ("lane-check", "lane-claim"):  # spawn-lane.sh: one line, exit 0 only when admitted (and claimed)
        try:
            ok, line = (True, lane_claim(now, a.session, a.role, a.id, a.lane)) if a.cmd == "lane-claim" else \
                av.lane_check(now, a.role, a.id)[:2]
        except Refused as exc:
            ok, line = False, str(exc)
        except (st.SchemaError, OSError) as exc:
            ok, line = False, f"admission check failed: {exc}"
        print(line)
        return 0 if ok else 1
    try:
        out, ok = _run(a, now), True
    except (Refused, st.SchemaError, OSError) as exc:
        ok, out = False, [f"refused: {exc}"]
    if isinstance(out, dict):
        print(json.dumps(out))
    else:
        print(json.dumps({"ok": ok, "output": out}) if a.json else "\n".join(out))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
