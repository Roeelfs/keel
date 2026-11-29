#!/usr/bin/env python3
"""admit_schema.py - the admission ledger's row schema, its read and derived state, and the week-file schema.

Split out of admit.py only to keep each file under 800 lines; admit.py is the one writer and the one reader
consumers call (role_brief, state_index). Nothing here writes. Rules: ../specs/2026-11-29-overseer-admission.md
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
VERBS = ("request", "admit", "amend", "park", "kill", "appeal", "withdraw", "ruling")
DECISIONS = ("admit", "amend", "park", "kill")
KINDS = ("spec", "review", "build", "burn")
RANKS = ("NOW", "NEXT", "PARKED", "BURN")
TIERS = ("light", "standard", "critical")
STATE_OF = {"admit": "admitted", "amend": "amended", "park": "parked", "kill": "killed"}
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
                       "legal_lane": (bool, False), "expires": (str, False), "note": (str, False)}, where)
    if "cut" in c:
        _line(c["cut"], f"{where}.cut")
    if "review_tier" in c and c["review_tier"] not in TIERS:
        raise st.SchemaError(f"{where}.review_tier: one of {TIERS}")
    if c.get("lanes_max", 0) < 0:
        raise st.SchemaError(f"{where}.lanes_max: >= 0")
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
                    deadline=(str, True))
    elif verb in DECISIONS:
        spec.update(decision, supersede=(str, False))
        if verb == "kill" or verb == "park":
            del spec["ceiling"]
        if verb == "amend":
            spec["changes"] = (str, True)
        if verb == "park":
            spec.update(revisit_when=(str, True), rank=(str, False))
    elif verb == "ruling":
        spec.update(decision, verdict=(str, True), quote=(str, True), rank=(str, False))
        if r.get("verdict") == "amend":
            spec["changes"] = (str, True)
        if r.get("verdict") == "park":
            spec["revisit_when"] = (str, True)
        if any(k in r for k in SUBJECT):
            spec.update(subject)
    elif verb == "appeal":
        spec.update(program=(str, False), text=(str, True))
    elif verb == "withdraw":
        spec.update(program=(str, False), reason=(str, True))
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
    for k in ("program", "ticket", "track_step", "what", "why_now", "smallest_cut", "changes", "supersede"):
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
        self.ids = {}
        for r in rows:
            first = r["id"] not in self.ids
            opening = r["verb"] == "request" or (r["verb"] == "ruling" and "ticket" in r)
            if (first and not opening) or (not first and r["verb"] == "ruling" and "ticket" in r):
                self.bad += 1  # an orphan, or subject keys on a ruling of an existing id
                continue
            self.ids.setdefault(r["id"], []).append(r)
        self.rows = sum(len(v) for v in self.ids.values())

    def refuse_writes(self):
        if self.error:
            raise Refused(f"ledger unreadable: {self.error}")
        if self.legacy:
            raise Refused(NOT_MIGRATED)


def subject(rows):
    return rows[0]


def last_decision(rows):
    return next((r for r in reversed(rows) if r["verb"] in DECISIONS + ("ruling",)), None)


def effective(d):
    return None if d is None else (d["verdict"] if d["verb"] == "ruling" else d["verb"])


def state(rows, now):
    """Derived from the id's rows in file order, never stored. First match wins (spec §3)."""
    if any(r["verb"] == "withdraw" for r in rows):
        return "withdrawn"
    appeals = [i for i, r in enumerate(rows) if r["verb"] == "appeal"]
    if appeals and not any(r["verb"] == "ruling" for r in rows[appeals[-1]:]):
        return "appealed"
    d = last_decision(rows)
    if d is not None:
        return "ruled" if d["verb"] == "ruling" else STATE_OF[d["verb"]]
    deadline = next((r["deadline"] for r in rows if r["verb"] == "request"), None)
    return "timed-out" if deadline and now.timestamp() > st.parse_iso(deadline) else "pending"


def label(rows, now):
    s = state(rows, now)
    d = last_decision(rows)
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
