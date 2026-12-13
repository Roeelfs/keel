"""Read-only eligibility for the ready-despite-wake shadow event."""
import datetime as dt
import re

from admit_schema import Ledger, admitted, last_decision, subject
from admit_selection import shadow_phases
from work_state_store import parse_iso

TICKET = r"[A-Za-z][\w-]*-\d+"
HOLD_LIST = re.compile(rf"^({TICKET}(?:\s*,\s*{TICKET})*)\b")
BAKE_READ = re.compile(rf"^read\s+({TICKET})\s+bake\b", re.I)
ADMISSION_WAIT = re.compile(rf"^({TICKET}) ([a-z-]+) waits on (\S+)(?: \(Overseer\))?$", re.I)
REVIEW_CONTEXT = re.compile(r"no build before the review|spec in \S+", re.I)


def held_tickets(holds, phases, now):
    tickets = set()
    for hold in holds:
        raw = hold.get("raw", "").translate(str.maketrans("", "", "*`"))
        reason, *context = (clause.strip() for clause in raw.split(";"))
        wait = ADMISSION_WAIT.fullmatch(reason)
        if wait and (history := phases.get(wait[1])):
            phase = history[0]
            opening = subject(phase)
            # A decision can resolve its own wait before the notification arrives.
            if (wait[2].lower() == opening["kind"] and wait[3] == opening["id"] and admitted(phase, now)
                    and (not context or opening["kind"] == "review"
                         and all(REVIEW_CONTEXT.fullmatch(clause) for clause in context))):
                continue
        tickets.add(hold["ticket"])
        leading = HOLD_LIST.match(raw)
        if leading:
            tickets.update(re.findall(TICKET, leading[1]))
    return tickets


def dispatch_times(receipts, now):
    latest = {}
    for receipt in receipts:
        try:
            when = parse_iso(receipt.get("ts"))
        except ValueError:
            continue
        if not 0 < when <= now.timestamp():
            continue
        key = receipt.get("admission") or receipt.get("ticket")
        if key:
            latest[key] = max(latest.get(key, 0), when)
    return latest


def phase_ready(ticket, history, dispatched, completed, now):
    phase = history[0]
    if not admitted(phase, now):
        return False
    if last_decision(phase).get("rank") in ("NEXT", "PARKED"):
        return False
    opening = subject(phase)
    if opening["id"] in dispatched or any(row["verb"] == "lane" for row in phase):
        return False
    if dispatched.get(ticket, 0) >= parse_iso(opening["ts"]):
        return False
    # An artifact graded by ticket without a phase id can settle the first phase only.
    return len(history) > 1 or ticket not in completed


def ready_items(program, ready, facts, *, programs=None, now=None):
    """Filter the ordinary READY ids using evidence exclusive to shadow logging."""
    now = dt.datetime.now(dt.timezone.utc) if now is None else now
    candidates = set(ready)
    if not candidates:
        return []
    ledger = Ledger(programs)
    if ledger.error or ledger.bad or ledger.legacy:
        return []
    phases = shadow_phases(ledger, candidates, program, now)
    candidates -= held_tickets(facts.get("holds", []), phases, now)
    dispatched = dispatch_times(facts.get("dispatches", []), now)
    completed = set(facts.get("completed", []))
    bake = BAKE_READ.match(facts.get("next", "").strip())
    # An explicit AT-WAKE assignment authorizes only the manager's read-only bake measurement.
    ready_bake = {bake[1]} - completed - dispatched.keys() if bake else set()
    return [ticket for ticket in ready if ticket in candidates and (
        phase_ready(ticket, phases[ticket], dispatched, completed, now)
        if ticket in phases else ticket in ready_bake)]
