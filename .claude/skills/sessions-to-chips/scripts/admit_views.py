#!/usr/bin/env python3
"""admit_views.py - the admission ledger's read-only views: the pool, the role-load block and the index page model.

Owner of: `pool` (the parked-work pool view, `admit.py pool`), `admissions_block` (printed by role_brief.py),
`page_model` (read by state_index.py), `lane_check` (spawn-lane.sh's check of a `Role: fix` lane, via
`admit.py lane-check`, and the rule `admit.py lane-claim` re-runs under the ledger lock before it records a build's
one fix lane) and the reader helpers admit.py's `mine`, `show`, `queue` and `rulings` import
back. It never imports admit (the writer) and writes nothing. Counts come from admit_schema.evidence only; customer
keys never appear here, only counts. Rules: ../specs/2026-11-29-overseer-admission.md and
../specs/2026-12-01-parked-work-pool.md
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import admit_standing as sa  # noqa: E402
import work_state_store as st  # noqa: E402
from admit_schema import (  # noqa: E402
    BLOCK_BUDGET, CAP_DECIDED, CAP_NOW, CAP_PARKED, CMD, DECISIONS, DEFAULT_WINDOW_H, GOAL, KINDS, LEDGER, Ledger,
    NOT_MIGRATED, OVERSEER, RANKS, STARTS, WEEK, admitted, counts_text, effective, evidence, id_line, is_pool_item,
    iso_week, join_index, label, last_decision, ledger_path, programs_dir, read_week, state, subject, this_week)

POOL_LINES, POOL_TOP, KILL_DAYS, POOL_LINE_MAX = 80, 10, 90, 160
OPEN = ("pending", "timed-out", "appealed")


# ---------- reader helpers (admit.py imports these back) ----------

def _manifests(programs):
    return st.read_all(programs_dir(programs))


def view_world(now, programs=None, manifests=None):
    """The snapshot evidence reads: manifests (fold families) only, never the session index or the peer ledger."""
    import coordinate
    return coordinate.World(now, programs_dir(programs), rows={},
                            manifests=_manifests(programs) if manifests is None else manifests, ledger=[])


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


def queue_ids(led, now):
    """Open ids only: a joined id is answered, so it never queues."""
    return [aid for aid, rs in led.ids.items() if state(rs, now) in OPEN]


def standing(led, now):
    """The founder's standing rulings grouped by rank, whatever week they were made (a `ruling: join` included)."""
    out = {k: [] for k in RANKS + ("unranked",)}
    for aid, rs in led.ids.items():
        d = last_decision(rs)
        if d is not None and d["verb"] == "ruling" and state(rs, now) != "withdrawn":
            out[d.get("rank") or "unranked"].append(aid)
    return out


def fused_lines(led, rows, now):
    """`show`'s drill-down on a start: each fused request beside its current state (pool spec §7)."""
    return [f"- fused {x} {subject(led.ids[x])['ticket'] if x in led.ids else '?'} "
            f"[{label(led.ids[x], now) if x in led.ids else 'unknown id'}]"
            for r in rows if effective(r) in STARTS for x in r.get("fused") or []]


def covered(led):
    """{request id: the start that covers it}, for every item whose controlling row is a start with `fused`."""
    out = {}
    for aid, rs in led.ids.items():
        d = last_decision(rs)
        if d is not None and effective(d) in STARTS:
            out.update({x: aid for x in d.get("fused") or [] if x in led.ids})
    return out


# ---------- the pool (spec 2026-12-01 §4) ----------

def _order_key(aid, ev):
    return (-ev["reasons"], -ev["customers"], -ev["tracks"], -st.parse_iso(ev["last"]), aid)


def pool_items(led, world, index=None):
    """Every pool item in pool order -> [(id, evidence)]. One join index per call."""
    index = join_index(led) if index is None else index
    items = [(aid, evidence(led, world, aid, index)) for aid, rs in led.ids.items() if is_pool_item(rs)]
    return sorted(items, key=lambda x: _order_key(*x))


def _old_kill(rows, ev, now):
    d = last_decision(rows)
    return (effective(d) == "kill" and not ev["requests"]
            and now.timestamp() - st.parse_iso(d["ts"]) > KILL_DAYS * 86400)


def pool(led, world, now, all_=False, items=None):
    """The pool view: every item with --all; by default every item with a member, every park and every kill of the
    last 90 days, cut at 80 lines after ordering. -> {items, total, hidden, older, past}."""
    items = pool_items(led, world) if items is None else items
    if all_:
        return {"items": items, "total": len(items), "hidden": 0, "older": 0, "past": 0}
    kept = [(a, ev) for a, ev in items if not _old_kill(led.ids[a], ev, now)]
    older = len(items) - len(kept)
    past = max(0, len(kept) - POOL_LINES)
    return {"items": kept[:POOL_LINES], "total": len(items), "hidden": older + past, "older": older, "past": past}


def _cut(text, n):
    return text if len(text) <= n else text[:n - 3] + "..."


def pool_line(aid, rows, ev, now):
    """One line, at most 160 characters: id, subject, rank or killed, the counts, then what and revisit."""
    s, d = subject(rows), last_decision(rows)
    tag = (d.get("rank") or "PARKED") if effective(d) == "park" else "killed"
    what = next((r["what"] for r in rows if r["verb"] == "request"), None) or d.get("reason") or ""
    rv = f"; revisit: {_cut(d['revisit_when'], 40)}" if d.get("revisit_when") else ""
    line = f"- {aid} {s['kind']} {s['ticket']} {s['track']} [{tag}] {counts_text(ev, now)} — {_cut(what, 50)}{rv}"
    return _cut(line, POOL_LINE_MAX)


def pool_lines(led, view, now):
    if not view["total"]:
        return ["Pool (0)"]
    out = [f"Pool ({view['total']}); details: admit.py show --id <id>"]
    out += [pool_line(a, led.ids[a], ev, now) for a, ev in view["items"]]
    if view["hidden"]:
        out.append(f"+{view['hidden']} more ({view['older']} older kills, {view['past']} past {POOL_LINES} lines): "
                   "admit.py pool --all")
    return out


def pool_json(led, view, now):
    """The allowlisted count summary: no customer key, no reason text."""
    items = []
    for aid, ev in view["items"]:
        s = subject(led.ids[aid])
        items.append({"id": aid, "kind": s["kind"], "ticket": s["ticket"], "track": s["track"],
                      "state": state(led.ids[aid], now), **{k: ev[k] for k in (
                          "reasons", "tracks", "customers", "unknown_customers", "requests", "last")}})
    return {"ok": True, "items": items, "hidden": view["hidden"]}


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


def _overseer_lines(led, w, now, items):
    q = queue_ids(led, now)
    out = [f"Queue ({len(q)}), decide all in one batched turn:"]
    out += [id_line(a, led.ids[a], now, f" [{state(led.ids[a], now)}]") for a in q] or ["- empty"]
    out += [f"Pool ({len(items)}), read before deciding:"]
    out += _capped([pool_line(a, led.ids[a], ev, now) for a, ev in items], POOL_TOP, "admit.py pool --all")
    if w:
        out += ["Budgets:"] + [f"- {ln['line']}: {ln['budget_lanes']} lanes, {len(ln['now'])} NOW" for ln in w["lines"]]
    last = {a: [r for r in rs if r["verb"] != "lane"][-1] for a, rs in led.ids.items()}  # a lane use is no answer
    ruled = [a for a, rs in led.ids.items() if last[a]["verb"] == "ruling" and this_week(last[a]["ts"], now)
             and any(r["verb"] in DECISIONS for r in rs)]
    out += [f"Founder rulings this week on ids you answered ({len(ruled)}):"]
    return out + ([id_line(a, led.ids[a], now, f" [{label(led.ids[a], now)}]") for a in ruled] or ["- none"])


def _held_line(led, aid, now, evs):
    """A parked or joined id with its target's counts (a parked id is its own target)."""
    rs, d = led.ids[aid], last_decision(led.ids[aid])
    target = d["into"] if effective(d) == "join" else aid
    counts = counts_text(evs[target]) if target in evs else label(led.ids[target], now) if target in led.ids else "?"
    if target == aid:
        return id_line(aid, rs, now, f" [{d.get('rank') or 'PARKED'}; revisit when: {d.get('revisit_when', '?')}; "
                                     f"{counts}]")
    return id_line(aid, rs, now, f" [{label(rs, now)}; {target}: {counts}]")


def _manager_lines(led, slug, now, items, manifests, session=""):
    more = f"admit.py mine --program {slug}"
    mine_ids = own_ids(led, slug, None, manifests)
    by_session = [a for a in own_ids(led, None, session) if a not in mine_ids] if session else []
    live = [a for a in mine_ids if state(led.ids[a], now) in OPEN]
    out = [f"Yours open ({len(live)}):"]
    out += [id_line(a, led.ids[a], now, f" [{state(led.ids[a], now)}]") for a in live] or ["- none"]
    dec = [a for a in mine_ids if state(led.ids[a], now) not in OPEN + ("withdrawn",)
           and this_week(last_decision(led.ids[a])["ts"], now)]
    out += [f"Decided this week ({len(dec)}):"]
    out += _capped([id_line(a, led.ids[a], now, f" [{label(led.ids[a], now)}]") for a in dec], CAP_DECIDED, more)
    cov, evs = covered(led), dict(items)
    rank = {a: i for i, (a, _) in enumerate(items)}

    def target(a):
        d = last_decision(led.ids[a])
        return d["into"] if effective(d) == "join" else a
    held = [a for a in mine_ids if a not in cov and (state(led.ids[a], now) == "joined" or (
        effective(last_decision(led.ids[a])) == "park" and state(led.ids[a], now) in ("parked", "ruled")))]
    held = sorted(held, key=lambda a: (rank.get(target(a), len(rank)), a))
    out += [f"Parked or joined ({len(held)}):"]
    out += _capped([_held_line(led, a, now, evs) for a in held], CAP_PARKED, more)
    mine_cov = [a for a in mine_ids + by_session if a in cov]  # session-only requesters too (pool spec §7)
    out += [f"Covered by a start ({len(mine_cov)}):"]
    return out + _capped([id_line(a, led.ids[a], now, f" [covered by {cov[a]} {label(led.ids[cov[a]], now)}: "
                                                      f"admit.py show --id {cov[a]}]") for a in mine_cov],
                         CAP_PARKED, more + " --all")


def admissions_block(slug, session, now, programs=None):
    """The block role_brief prints after the peer view. Raises on an unreadable ledger (the load degrades)."""
    led = Ledger(programs)
    if led.error:
        raise RuntimeError(f"ledger unreadable: {led.error}")
    w, problem = read_week(programs)
    manifests = _manifests(programs)
    items = pool_items(led, view_world(now, programs, manifests))
    head = "Admissions (spec reviews gated; the rest advisory)" + (f"; {led.bad} unreadable rows skipped" if led.bad else "")
    out = [head] + ([f"- {NOT_MIGRATED}"] if led.legacy else [])
    out += sa.note(programs) if slug == OVERSEER else []
    out += _overseer_lines(led, w, now, items) if slug == OVERSEER else _manager_lines(led, slug, now, items, manifests, session)
    out += _now_lines(w, problem, now)
    out.append(f"Request before a new spec or build: {CMD} request --program {slug} --ticket <id> --track "
               f"<line|core|none> --kind {'|'.join(KINDS)} --what \"…\" --why-now \"…\" --smallest-cut \"…\" "
               "--est-lanes <n>")
    text = "\n".join(out)
    size = len(text.encode("utf-8"))
    return text + (f"\nover budget: {size}" if size > BLOCK_BUDGET else "")


def joined_view(led, into, by, now, world):
    """The gate's `joined` key (pool spec §6): the target's label and counts, and who started it, if started."""
    ps = led.ids.get(into)
    if not ps:
        return {"into": into, "by": by, "state": "unknown", "label": "unknown id", "ticket": None, "reasons": None,
                "tracks": None, "customers": None, "started": False, "decided_by": None,
                "owner": None, "cut_ticket": None}
    d = last_decision(ps) or {}
    ev = evidence(led, world, into) if is_pool_item(ps) else None
    started = effective(d) in STARTS and state(ps, now) in ("admitted", "amended", "ruled")
    return {"into": into, "by": by, "state": state(ps, now), "label": label(ps, now), "ticket": subject(ps)["ticket"],
            "reasons": ev and ev["reasons"], "tracks": ev and ev["tracks"], "customers": ev and ev["customers"],
            "started": started, "decided_by": d.get("decided_by"),
            "owner": d.get("owner"), "cut_ticket": d.get("cut_ticket")}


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
            "into": d.get("into"), "fused": len(d.get("fused") or []), "skip_pool": d.get("skip_pool"),
            "command": f"{CMD} ruling --id {aid} --verdict admit|amend|park|kill|join --quote \"<founder's words>\" "
                       "--reason \"…\""}


def page_model(now, programs=None):
    """The index's Plan, Admissions (with the Pool) and Needs you sections. A source that cannot be read says why,
    never zero."""
    d = programs_dir(programs)
    w, problem = read_week(programs)
    present = any(os.path.exists(os.path.join(d, f)) for f in (LEDGER, WEEK, GOAL))
    out = {"ok": True, "why": None, "present": present, "goal": goal_lines(programs),
           "week": {"id": w["week"] if w else None, "current": bool(w) and w["week"] == iso_week(now),
                    "problem": problem, "window_h": w["answer_window_h"] if w else DEFAULT_WINDOW_H},
           "lines": w["lines"] if w else [], "burn": w["burn"] if w else [], "pending": [], "decided_week": [],
           "pool": [], "pool_hidden": 0, "needs_you": [], "standing": {k: [] for k in RANKS}, "ledger_rows": 0,
           "bad_rows": 0}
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
    out["decided_week"].sort(key=lambda i: i["decided_at"], reverse=True)
    view = pool(led, view_world(now, programs), now)
    out["pool"] = [dict(items[a], **{k: v for k, v in ev.items() if k != "members"}) for a, ev in view["items"]]
    out["pool_hidden"] = view["hidden"]
    for k, ids in standing(led, now).items():
        out["standing"][k] = [items[a] for a in ids]
    if not out["standing"].get("unranked"):
        out["standing"].pop("unranked", None)
    out.update(ledger_rows=led.rows, bad_rows=led.bad)
    return out


# ---------- the lane check: a role that may only run on an admission (spawn-lane.sh) ----------

LANE_ROLES = {"fix": ("fix", "review", "build")}  # the role a mission declares -> the admission kinds that cover it
ALLOWANCE = {("fix", "build"): 1}  # (role, kind) -> lanes the admission carries with no new request (founder 2026-12-08)


def lane_request_cmd(role):
    return (f'{CMD} request --kind {role} --ticket <ticket> --track <track> --what "<the {role} round>" '
            '--why-now "<why now>" --smallest-cut "<smallest cut>" --est-lanes <lane cap>')


def lane_uses(rs, role):
    """The `lane` rows spending (role)'s allowance on this id, in ledger order."""
    return [r for r in rs if r["verb"] == "lane" and r["role"] == role]


def lane_check(now, role, aid, programs=None):
    """Does admission `aid` cover a lane that declares `Role: <role>`? Read-only and lock-free: it writes nothing,
    and a missing, unreadable, unmigrated or malformed ledger refuses (fail closed). A fix or review admission covers
    any number (today's rule); an admitted build covers ONE fix lane, spent by the `lane` row admit.py's `lane-claim`
    writes under the ledger lock at launch, so this read answers "still unspent" and the claim re-asks it locked.
    -> (ok, one line, allowance | None)."""
    kinds = LANE_ROLES.get(role)
    if kinds is None:
        return False, f"Role: {role} has no admission rule (known: {', '.join(LANE_ROLES)})", None
    need = f"a Role: {role} lane needs --admission <id> of an admitted fix or review request, or a build's one fix lane"
    file_it = f"file one: {lane_request_cmd(role)}"
    if not aid:
        return False, f"{need}; none given; {file_it}", None
    path = ledger_path(programs)
    if not os.path.isfile(path):
        return False, f"{need}; no admission ledger at {path}; {file_it}", None
    led = Ledger(programs)
    if led.error or led.legacy or led.bad:
        why = led.error or (NOT_MIGRATED if led.legacy else f"{led.bad} malformed ledger rows")
        return False, f"{need}; ledger unreadable ({why})", None
    rs = led.ids.get(aid)
    if not rs:
        return False, f"{need}; unknown id {aid}; {file_it}", None
    kind = subject(rs)["kind"]
    if kind not in kinds:
        return False, f"{need}; {aid} is a {kind} admission; {file_it}", None
    if not admitted(rs, now):
        return False, f"{need}; {aid} is {label(rs, now)}, not admitted", None
    allowance = ALLOWANCE.get((role, kind))
    used = lane_uses(rs, role) if allowance else []
    if allowance and len(used) >= allowance:
        return False, (f"{aid} is a build admission and its one {role} lane is used (lane {used[-1]['lane']}, "
                       f"{used[-1]['ts']}); {file_it}"), allowance
    if allowance:
        return True, f"admission {aid} ({kind}, {label(rs, now)}) carries one {role} lane, unspent", allowance
    ceiling = last_decision(rs).get("ceiling") or {}
    asked = next((r["est_lanes"] for r in rs if r["verb"] == "request"), None)
    cap = ceiling.get("lanes_max", asked)
    return True, f"admission {aid} ({kind}, {label(rs, now)}, lane cap {cap if cap is not None else 'unset'}) covers it", None
