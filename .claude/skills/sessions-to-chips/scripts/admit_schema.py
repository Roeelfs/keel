#!/usr/bin/env python3
"""admit_schema.py - the admission ledger's row schema, its read and derived state, and the week-file schema.

Split out of admit.py only to keep each file under 800 lines; admit.py is the one writer, admit_views.py holds the
read-only views consumers call (role_brief, state_index). Nothing here writes. Owner of: the row schema, derived
state and its controlling row (`controller`), pool membership (`member`, the only predicate) and the evidence count
(`evidence`, the only counter), and the goal page's customer keys (`customer_keys`, never a name).
Rules: ../specs/2026-11-29-overseer-admission.md and ../specs/2026-12-01-parked-work-pool.md
"""
import datetime as dt
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import jsonl_ledger as jl  # noqa: E402
import work_state_store as st  # noqa: E402

LEDGER = "admissions.jsonl"
WEEK = "overseer.week.json"
GOAL = "overseer.goal.md"
WEEK_SCHEMA = "overseer-week/1"
OVERSEER = "overseer"
ID_RX = re.compile(r"^adm-\d{8}-(\d{3}|[0-9a-f]{6})$")
TRACK_RX = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
WEEK_RX = re.compile(r"^\d{4}-W\d{2}$")
DATE_RX = re.compile(r"^\d{4}-\d{2}-\d{2}$")
VERBS = ("request", "admit", "amend", "park", "kill", "join", "appeal", "withdraw", "ruling", "lane")
LANE_ROLES = ("fix",)  # a `lane` row: one use of an allowance a start carries (admit.py lane-claim)
DECISIONS = ("admit", "amend", "park", "kill", "join")
STARTS = ("admit", "amend")
POOL_VERDICTS = ("park", "kill")
SKIP_POOL = ("customer-broken", "money")
CUSTOMER_RX = re.compile(r"^c[1-9]\d{0,2}$")
KINDS = ("spec", "review", "build", "burn", "fix")  # fix: a round acting on review findings (spawn-lane Role: fix)
REVIEW_KINDS = ("spec", "review")  # one subject to the spec-review gate: managers file a review under either


def kinds_for(kind):
    """The one lookup rule: every kind whose ids answer a request of `kind`."""
    return REVIEW_KINDS if kind in REVIEW_KINDS else (kind,)


RANKS = ("NOW", "NEXT", "PARKED", "BURN")
TIERS = ("light", "standard", "critical")
STATE_OF = {"admit": "admitted", "amend": "amended", "park": "parked", "kill": "killed", "join": "joined"}
SUBJECT = ("program", "ticket", "track", "track_step", "blocks", "kind")
LINE_MAX, LONG_MAX = 200, 2000
DEFAULT_WINDOW_H = 24
BLOCK_BUDGET = 4096
CAP_DECIDED, CAP_PARKED, CAP_NOW, CAP_PAGE = 8, 5, 5, 30
NOT_MIGRATED = "ledger not migrated: run admit.py migrate-seed --apply"
CMD = f"python3 {HERE}/admit.py"


class Refused(Exception):
    pass


def programs_dir(programs=None):
    return programs or os.environ.get("WORK_STATE_PROGRAMS") or st.PROGRAMS


def ledger_path(programs=None):
    return os.path.join(programs_dir(programs), LEDGER)


def week_path(programs=None):
    return os.path.join(programs_dir(programs), WEEK)


def _lock(programs=None):
    return jl.Lock(ledger_path(programs) + ".lock")


# ---------- the row schema ----------

def _line(v, where, cap=LINE_MAX):
    if not isinstance(v, str) or not v.strip() or "\n" in v or "\r" in v or len(v) > cap:
        raise st.SchemaError(f"{where}: a non-empty single line of at most {cap} characters")


def _long(v, where):
    if not isinstance(v, str) or not v.strip() or len(v) > LONG_MAX:
        raise st.SchemaError(f"{where}: non-empty, at most {LONG_MAX} characters")


def _utc(v, where):
    if not isinstance(v, str) or not st.RFC3339.match(v):
        raise st.SchemaError(f"{where}: RFC3339 UTC (YYYY-MM-DDTHH:MM:SSZ)")


def validate_ceiling(c, where="ceiling"):
    st._check_keys(c, {"cut": (str, False), "review_tier": (str, False), "lanes_max": (int, False),
                       "falsifiers_max": (int, False),
                       "legal_lane": (bool, False), "expires": (str, False), "note": (str, False)}, where)
    if "cut" in c:
        _line(c["cut"], f"{where}.cut")
    if "review_tier" in c and c["review_tier"] not in TIERS:
        raise st.SchemaError(f"{where}.review_tier: one of {TIERS}")
    if c.get("lanes_max", 0) < 0:
        raise st.SchemaError(f"{where}.lanes_max: >= 0")
    if c.get("falsifiers_max", 0) < 0:
        raise st.SchemaError(f"{where}.falsifiers_max: >= 0")
    if "expires" in c and not DATE_RX.match(c["expires"]):
        raise st.SchemaError(f"{where}.expires: YYYY-MM-DD")


def _spec(r):
    """The allowed keys for this row's verb: {key: (type, required)}."""
    verb = r.get("verb")
    spec = {"ts": (str, True), "id": (str, True), "verb": (str, True), "session": (str, True)}
    subject = {"program": (str, False), "ticket": (str, True), "track": (str, True), "track_step": (str, False),
               "blocks": (list, True), "kind": (str, True)}
    decision = {"decided_by": (str, True), "reason": (str, True), "ceiling": (dict, False)}
    if verb == "request":
        spec.update(subject, what=(str, True), why_now=(str, True), smallest_cut=(str, True), est_lanes=(int, True),
                    deadline=(str, True), customer=(str, False))
    elif verb in DECISIONS:
        spec.update(decision, supersede=(str, False))
        if verb in ("kill", "park", "join"):
            del spec["ceiling"]
        if verb == "amend":
            spec["changes"] = (str, True)
        if verb == "park":
            spec.update(revisit_when=(str, True), rank=(str, False))
        if verb == "join":
            spec.update(into=(str, True), customer=(str, False))
    elif verb == "ruling":
        spec.update(decision, verdict=(str, True), quote=(str, True), rank=(str, False))
        if r.get("verdict") == "amend":
            spec["changes"] = (str, True)
        if r.get("verdict") == "park":
            spec["revisit_when"] = (str, True)
        if r.get("verdict") == "join":
            del spec["ceiling"]
            spec.update(into=(str, True), customer=(str, False))
        if any(k in r for k in SUBJECT):
            spec.update(subject)
    if effective(r) in STARTS:
        spec.update(fused=(list, False), owner=(str, "fused" in r), cut_ticket=(str, "fused" in r))
        if effective(r) == "admit":
            spec["skip_pool"] = (str, False)
    elif verb == "appeal":
        spec.update(program=(str, False), text=(str, True))
    elif verb == "withdraw":
        spec.update(program=(str, False), reason=(str, True))
    elif verb == "lane":
        spec.update(role=(str, True), lane=(str, True))
    return spec


def validate_row(r):
    """Strict: an unknown key, a key the verb does not take, a missing required key or a wrong type refuses."""
    if not isinstance(r, dict):
        raise st.SchemaError("admission row: expected an object")
    if r.get("verb") not in VERBS:
        raise st.SchemaError(f"verb: one of {VERBS}")
    st._check_keys(r, _spec(r), f"{r['verb']} row")
    _utc(r["ts"], "ts")
    if not ID_RX.match(r["id"]):
        raise st.SchemaError("id: adm-<YYYYMMDD>-<6 hex> (or a seed's 3 digits)")
    if r["verb"] == "lane" and r["role"] not in LANE_ROLES:
        raise st.SchemaError(f"role: one of {LANE_ROLES}")
    for k in ("program", "ticket", "track_step", "what", "why_now", "smallest_cut", "changes", "supersede", "lane"):
        if k in r:
            _line(r[k], k)
    for k in ("reason", "revisit_when"):
        if k in r:
            _line(r[k], k, LONG_MAX)
    for k in ("quote", "text"):
        if k in r:
            _long(r[k], k)
    if "track" in r and not TRACK_RX.match(r["track"]):
        raise st.SchemaError("track: a week-file line id, core or none")
    if "blocks" in r and not all(isinstance(b, str) and TRACK_RX.match(b) for b in r["blocks"]):
        raise st.SchemaError("blocks: a list of line ids")
    if "kind" in r and r["kind"] not in KINDS + (("census",) if r["verb"] == "ruling" else ()):
        raise st.SchemaError(f"kind: one of {KINDS}" + (" or census" if r["verb"] == "ruling" else ""))
    if r["verb"] == "request":
        if r["est_lanes"] < 1:
            raise st.SchemaError("est_lanes: >= 1")
        _utc(r["deadline"], "deadline")
    if "decided_by" in r and r["decided_by"] != ("founder" if r["verb"] == "ruling" else OVERSEER):
        raise st.SchemaError("decided_by: founder on a ruling, overseer on a verdict")
    if r["verb"] == "ruling" and r["verdict"] not in DECISIONS:
        raise st.SchemaError(f"verdict: one of {DECISIONS}")
    if "ceiling" in r:
        validate_ceiling(r["ceiling"])
    if "rank" in r and r["rank"] not in (RANKS if r["verb"] == "ruling" else ("NEXT", "PARKED")):
        raise st.SchemaError("rank: NOW, NEXT, PARKED or BURN on a ruling; NEXT or PARKED on a park")
    _validate_pool_keys(r)


def _validate_pool_keys(r):
    """The parked-work pool's keys (spec 2026-12-01 §2). A refusal never quotes a customer value."""
    if "into" in r and (not isinstance(r["into"], str) or not ID_RX.match(r["into"]) or r["into"] == r["id"]):
        raise st.SchemaError("into: another admission id")
    if r["verb"] == "ruling" and r["verdict"] == "join" and "ticket" in r:
        raise st.SchemaError("verdict: an opening ruling cannot join")
    if "customer" in r and not CUSTOMER_RX.match(r["customer"]):
        raise st.SchemaError(f"customer: an opaque key ({CUSTOMER_RX.pattern})")
    if "fused" in r:
        f = r["fused"]
        if not f or len(set(f)) != len(f) or not all(isinstance(x, str) and ID_RX.match(x) for x in f) or r["id"] in f:
            raise st.SchemaError("fused: a non-empty list of distinct other admission ids")
        if "cut" not in (r.get("ceiling") or {}):
            raise st.SchemaError("ceiling.cut: required on a start with fused")
    for k in ("owner", "cut_ticket"):
        if k in r:
            _line(r[k], k)
    if "skip_pool" in r and r["skip_pool"] not in SKIP_POOL:
        raise st.SchemaError(f"skip_pool: one of {SKIP_POOL}")


# ---------- reading and derived state ----------

class Ledger:
    """One read: valid rows grouped by id in file order, skipped and verb-less counts, and a source error."""

    def __init__(self, programs=None):
        legacy = []

        def check(r):
            if isinstance(r, dict) and "verb" not in r:
                legacy.append(r)
                raise st.SchemaError("no verb")
            validate_row(r)
        rows, bad, self.error = jl.read(ledger_path(programs), check)
        self.legacy = len(legacy)
        self.bad = bad - self.legacy
        self.ids, self.lines, n = {}, {}, 0
        for r in rows:
            n += 1
            first = r["id"] not in self.ids
            opening = r["verb"] == "request" or (r["verb"] == "ruling" and "ticket" in r)
            if (first and not opening) or (not first and r["verb"] == "ruling" and "ticket" in r):
                self.bad += 1  # an orphan, or subject keys on a ruling of an existing id
                continue
            self.ids.setdefault(r["id"], []).append(r)
            self.lines.setdefault(r["id"], []).append(n)
        self.rows = sum(len(v) for v in self.ids.values())

    def refuse_writes(self):
        if self.error:
            raise Refused(f"ledger unreadable: {self.error}")
        if self.legacy:
            raise Refused(NOT_MIGRATED)
        if self.bad:
            raise Refused(f"{self.bad} malformed ledger rows: every writer refuses until they are repaired")


def subject(rows):
    return rows[0]


def last_decision(rows):
    return next((r for r in reversed(rows) if r["verb"] in DECISIONS + ("ruling",)), None)


def effective(d):
    return None if d is None else (d.get("verdict") if d.get("verb") == "ruling" else d.get("verb"))


def controller(rows):
    """Who controls the id: the controlling row's actor, `founder` when it is a ruling, None when undecided."""
    d = last_decision(rows)
    return None if d is None else ("founder" if d["verb"] == "ruling" else d["decided_by"])


def _held(rows):
    """The state every rule but the deadline settles, else None. A join, by verb or ruling, reads `joined`."""
    if any(r["verb"] == "withdraw" for r in rows):
        return "withdrawn"
    appeals = [i for i, r in enumerate(rows) if r["verb"] == "appeal"]
    if appeals and not any(r["verb"] == "ruling" for r in rows[appeals[-1]:]):
        return "appealed"
    d = last_decision(rows)
    if d is None:
        return None
    if effective(d) == "join":
        return "joined"
    return "ruled" if d["verb"] == "ruling" else STATE_OF[d["verb"]]


def expired(d, now):
    """A start whose ceiling has passed its `expires` date: it no longer admits anything."""
    exp = (d.get("ceiling") or {}).get("expires")
    return bool(exp) and effective(d) in ("admit", "amend") and now.strftime("%Y-%m-%d") > exp


def admitted(rows, now):
    """The id lets its work run: admitted or amended (by the Overseer or a founder ruling) and not expired."""
    d = last_decision(rows)
    return d is not None and not expired(d, now) and state(rows, now) in ("admitted", "amended", "ruled") \
        and effective(d) in STARTS


def state(rows, now):
    """Derived from the id's rows in file order, never stored. First match wins (spec §3; 2026-12-01 §2)."""
    held = _held(rows)
    if held is not None:
        return held
    deadline = next((r["deadline"] for r in rows if r["verb"] == "request"), None)
    return "timed-out" if deadline and now.timestamp() > st.parse_iso(deadline) else "pending"


def label(rows, now):
    s = state(rows, now)
    d = last_decision(rows)
    if s == "joined":
        return f"joined → {d['into']} ({'ruled' if d['verb'] == 'ruling' else 'by ' + d['decided_by']})"
    if s == "ruled":
        return f"ruled: {d['verdict']}"
    if s in STATE_OF.values():
        return f"{s} (by {d['decided_by']})"
    return s


def requesters(rows):
    """[(program | None, session)] in first-request order, one per requester."""
    out = []
    for r in rows:
        if r["verb"] == "request":
            who = (r.get("program"), r["session"])
            if who not in out:
                out.append(who)
    return out


def _age(ts, now):
    s = max(0, int(now.timestamp() - st.parse_iso(ts)))
    return f"{s // 86400}d" if s >= 86400 else f"{s // 3600}h" if s >= 3600 else f"{s // 60}m"


def id_line(aid, rows, now, extra=""):
    """One fixed line: `id kind ticket track age`, then `what` cut to 80 characters."""
    s = subject(rows)
    what = next((r["what"] for r in rows if r["verb"] == "request"), None) or s.get("reason") or ""
    what = what if len(what) <= 80 else what[:77] + "..."
    return f"- {aid} {s['kind']} {s['ticket']} {s['track']} {_age(s['ts'], now)}{extra} — {what}"


def iso_week(t):
    y, w, _ = t.isocalendar()
    return f"{y}-W{w:02d}"


def this_week(ts, now):
    return iso_week(dt.datetime.fromtimestamp(st.parse_iso(ts), dt.timezone.utc)) == iso_week(now)



# ---------- the parked-work pool: membership and evidence (spec 2026-12-01 §3) ----------

def _decision_at(led, aid):
    """-> (the controlling row, its ledger line) or (None, None)."""
    rows = led.ids[aid]
    for i in range(len(rows) - 1, -1, -1):
        if rows[i]["verb"] in DECISIONS + ("ruling",):
            return rows[i], led.lines[aid][i]
    return None, None


def is_pool_item(rows):
    """Effective verdict park or kill, and state parked, killed, appealed or ruled. Joined/withdrawn never are."""
    v = effective(last_decision(rows))
    return v in POOL_VERDICTS and _held(rows) in ("parked", "killed", "appealed", "ruled")


def fused_on(rows):
    """Every id any start row on this item listed in `fused`: the historical record, never counted again."""
    return {x for r in rows if effective(r) in STARTS for x in r.get("fused") or []}


def member(led, rid, pid):
    """The only membership predicate: R reads `joined`, its controlling row joins it into P, and no start row on P
    lists R in `fused`. Never transitive."""
    rs, ps = led.ids.get(rid), led.ids.get(pid)
    if not rs or not ps or _held(rs) != "joined":
        return False
    return last_decision(rs)["into"] == pid and rid not in fused_on(ps)


def join_index(led):
    """{target: [joined request ids in the ledger line order of their controlling join]}. Candidates only:
    `member` decides."""
    found = []
    for aid, rs in led.ids.items():
        if _held(rs) == "joined":
            d, line = _decision_at(led, aid)
            found.append((line, aid, d["into"]))
    out = {}
    for _, aid, into in sorted(found):
        out.setdefault(into, []).append(aid)
    return out


def family(world, program, session):
    """A requester's identity: the program's current fold family (terminal owner), else the session."""
    if program:
        owner = world.owner(program) if world is not None and program in world.manifests else None
        return "program:" + (owner or program)
    return "session:" + session if session else None


def _who(world, rows):
    return {k for k in (family(world, r.get("program"), r["session"]) for r in rows if r["verb"] == "request") if k}


def _customers(rows, d):
    """A member's customer keys: its join's key overrides its request rows' keys."""
    if d is not None and d.get("customer"):
        return {d["customer"]}
    return {r["customer"] for r in rows if r["verb"] == "request" and r.get("customer")}


def _tracks(rows):
    return {r["track"] for r in rows if "track" in r and r["track"] != "none"}


def evidence(led, world, aid, index=None):
    """The one evidence count for pool item `aid`, over the caller's snapshot (`world`, built once per command or
    render). Members are taken in ledger line order, never by ts. -> {reasons, tracks, customers,
    unknown_customers, requests, last, members: [(id, counted, why)]}."""
    ps = led.ids[aid]
    cands = (index if index is not None else join_index(led)).get(aid, [])
    tickets, holders = {subject(ps)["ticket"]}, set(_who(world, ps))
    tracks, keys = _tracks(ps), _customers(ps, None)
    unknown = 0 if keys else 1
    reasons, members, last = 1, [], (last_decision(ps) or subject(ps))["ts"]
    for rid in cands:
        if not member(led, rid, aid):
            continue
        rs, d = led.ids[rid], last_decision(led.ids[rid])
        who, ticket = _who(world, rs), subject(rs)["ticket"]
        why = "same ticket" if ticket in tickets else "same requester" if who & holders else None
        if why is None:
            reasons, tickets, holders = reasons + 1, tickets | {ticket}, holders | who
        members.append((rid, why is None, why))
        tracks = tracks | _tracks(rs)
        mk = _customers(rs, d)
        keys, unknown = keys | mk, unknown + (0 if mk else 1)
        last = max(last, d["ts"])
    return {"reasons": reasons, "tracks": len(tracks), "customers": len(keys), "unknown_customers": unknown,
            "requests": len(members), "last": last, "members": members}


def _n(k, word):
    return f"{k} {word}{'' if k == 1 else 's'}"


def counts_text(ev, last_now=None):
    """`3 reasons, 2 tracks, 1 customer (+2 unknown), 4 requests[, last 2d]`: counts only, never a key."""
    unk = f" (+{ev['unknown_customers']} unknown)" if ev["unknown_customers"] else ""
    text = (f"{_n(ev['reasons'], 'reason')}, {_n(ev['tracks'], 'track')}, {_n(ev['customers'], 'customer')}{unk}, "
            f"{_n(ev['requests'], 'request')}")
    return text + (f", last {_age(ev['last'], last_now)}" if last_now is not None else "")


def customer_keys(programs=None):
    """The valid keys under the goal page's `## Customers` section (`- c1: <name>` lines). Never a name; an absent
    page or section is the empty set."""
    try:
        with open(os.path.join(programs_dir(programs), GOAL), encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return frozenset()
    m = re.search(r"^##\s+Customers\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    keys = (re.match(r"^\s*-\s*(\S+?)\s*:", ln) for ln in (m.group(1) if m else "").splitlines())
    return frozenset(k.group(1) for k in keys if k and CUSTOMER_RX.match(k.group(1)))

# ---------- the week file ----------

def _entries(items, where):
    if not isinstance(items, list):
        raise st.SchemaError(f"{where}: a list")
    for i, e in enumerate(items):
        st._check_keys(e, {"ticket": (str, False), "program": (str, False), "note": (str, False)}, f"{where}[{i}]")
        if ("ticket" in e) == ("program" in e):
            raise st.SchemaError(f"{where}[{i}]: exactly one of ticket or program")
        for k in e:
            _line(e[k], f"{where}[{i}].{k}")


def validate_week(w, now=None):
    """Strict. With `now`, `week` must also be the current or the next ISO week (the --set rule)."""
    st._check_keys(w, {"schema": (str, True), "week": (str, True), "set_at": (str, True), "session": (str, True),
                       "approved_quote": (str, True), "answer_window_h": (int, True), "lines": (list, True),
                       "burn": (list, True)}, "week file")
    if w["schema"] != WEEK_SCHEMA:
        raise st.SchemaError(f"schema: {WEEK_SCHEMA}")
    if not WEEK_RX.match(w["week"]):
        raise st.SchemaError("week: YYYY-Www")
    _utc(w["set_at"], "set_at")
    _long(w["approved_quote"], "approved_quote")
    if not 1 <= w["answer_window_h"] <= 168:
        raise st.SchemaError("answer_window_h: 1 to 168")
    seen = []
    for i, ln in enumerate(w["lines"]):
        where = f"lines[{i}]"
        st._check_keys(ln, {"line": (str, True), "finish_line": (str, True), "current_step": (str, True),
                            "budget_lanes": (int, True), "now": (list, True)}, where)
        if not TRACK_RX.match(ln["line"]) or ln["line"] in seen:
            raise st.SchemaError(f"{where}.line: a unique id ({TRACK_RX.pattern})")
        seen.append(ln["line"])
        _line(ln["finish_line"], f"{where}.finish_line")
        _line(ln["current_step"], f"{where}.current_step")
        if ln["budget_lanes"] < 0:
            raise st.SchemaError(f"{where}.budget_lanes: >= 0")
        _entries(ln["now"], f"{where}.now")
    if seen.count("core") != 1 or len(seen) < 2:
        raise st.SchemaError("lines: exactly one core line and at least one front")
    _entries(w["burn"], "burn")
    tickets = [e["ticket"] for ln in w["lines"] for e in ln["now"] if "ticket" in e] + \
              [e["ticket"] for e in w["burn"] if "ticket" in e]
    dup = sorted({t for t in tickets if tickets.count(t) > 1})
    if dup:
        raise st.SchemaError(f"ticket listed twice across the NOW and burn lists: {', '.join(dup)}")
    if now is not None and w["week"] not in (iso_week(now), iso_week(now + dt.timedelta(days=7))):
        raise st.SchemaError(f"week: {w['week']} is neither the current ({iso_week(now)}) nor the next ISO week")


def read_week(programs=None):
    """-> (week dict | None, problem | None). Absent, unreadable and invalid each say why."""
    try:
        with open(week_path(programs), encoding="utf-8") as fh:
            w = json.load(fh)
    except FileNotFoundError:
        return None, "no week file"
    except (OSError, ValueError) as exc:
        return None, f"week file unreadable: {exc}"
    try:
        validate_week(w)
    except st.SchemaError as exc:
        return None, f"week file invalid: {exc}"
    return w, None


def window_h(programs=None):
    w, _ = read_week(programs)
    return w["answer_window_h"] if w else DEFAULT_WINDOW_H
