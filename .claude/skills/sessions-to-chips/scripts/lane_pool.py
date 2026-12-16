#!/usr/bin/env python3
"""Pick the headless pool: the Claude account with the largest pace deficit while one is under its limit,
then plan-included API credits, then Codex. Credits about to expire go first.

Expected usage is the percentage of the window already elapsed, clamped to 0–100; the deficit
(expected_percent minus used_percent) ranks Claude accounts only.
Native Agent/Workflow is never a candidate here: it is the last fallback, taken by the
dispatcher when no headless lane can run (codex-first-gate hook, Native-why).

Usage:
  lane_pool.py                         measure live, then pick. This is the only live reader:
                                       spawn-lane.sh and a human at a shell run the same command.
  lane_pool.py --measurements <file|->  pick from an injected measurement document (tests,
                                       SPAWN_LANE_POOL_MEASUREMENTS).

The measurement document (one JSON object), injected so the choice is unit-testable:
  {"codex":  <the object `codex-headroom.sh --json` prints> | null,
   "claude": [{"account": "<label>", "used_percent": <0..100+>, "expected_percent": <0..100>}, ...] | null,
   "credits": [{"account": "<label>", "days_left": <days to renewal>}, ...] | null}
A Claude account label is a short opaque name ([A-Za-z0-9_-]{1,32}), never an email.
If Codex omits expected_percent or reports null, derive it from resets_at and window_minutes.

The live measurement: Codex is `~/.claude/scripts/codex-headroom.sh --json`, run with
CODEX_HEADROOM_LOG=/dev/null (a probe is not a dispatch); a missing gate, a failure or garbage is
unmeasured. The claude list is read from usage snapshots, one per account, at
$LANE_POOL_CLAUDE_USAGE_DIR (default ~/.claude/run/claude-usage)/<email>.json (written by
record_claude_usage.py):
  {"account": "<email>", "seven_day": {"used_percentage": n, "resets_at": epoch},
   "written_at": epoch}
Use seven_day.used_percentage and compute elapsed pace from seven_day.resets_at and a seven-day window.
A snapshot is UNMEASURED (skipped,
never guessed, one stderr line naming why) when it is malformed, its account does not match
its filename, or its seven_day window has reset (resets_at <= now). The label is the email's
local part plus a hash of the email; record_claude_usage.py takes either the email or that pool id.
A snapshot older than 30 minutes (written_at or mtime) stays MEASURED until its window resets:
usage only grows inside a window, so its used_percent is a LOWER BOUND and its deficit an upper
bound. It is printed "used >=N%" with one stderr line naming its age. A stale Claude reading that
still loses to Codex is a safe Codex pick, so routing never waits on a fresh snapshot.

Credits are read by lane_credits.py, which lists only a pool that can be spent now: configured, not
parked as spent, with its key in the Keychain.

The live reader never reads stdin, and the gate runs with stdin closed in its own process group,
killed whole at the timeout, so a bare run always returns. `--measurements -` refuses a terminal.

Output (stdout, two lines): "<runtime> <pool>", then a one-line reason.
  runtime  claude | codex
  pool     codex | claude | claude:<label> | credits:<label>

Rules, in order (founder ruling 2026-12-16 "all sessions to use claude-headless heavily":
Claude headless, then Codex headless, then native; supersedes the 2026-12-05 Codex-first order):
  1. A pool is MEASURED when used_percent >= 0 and expected_percent is in [0, 100].
     A Codex reading with verdict "unknown" or stale:true is unmeasured.
  2. Credits renewing within CREDITS_FIRST_DAYS → those credits, nearest renewal first: what is left
     expires at the renewal.
  3. Any measured Claude account under 100% → the one with the largest pace deficit (a tie goes to
     input order), whatever Codex reads.
  4. Every Claude account at its limit or unmeasured → any other usable credits, nearest renewal first.
  5. Then Codex, when measured and under 100%.
  6. Otherwise → claude, reason "fallback". If that lane cannot run (logged out, quota wall), the
     dispatcher goes native without asking anyone.
"""
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lane_credits  # noqa: E402

LABEL_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
LIMIT = 100.0
CREDITS_FIRST_DAYS = 5
CLAUDE_WINDOW_S = 7 * 24 * 60 * 60
SNAPSHOT_MAX_AGE_S = 30 * 60
SNAPSHOT_DIR_ENV = "LANE_POOL_CLAUDE_USAGE_DIR"


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return float(value) if math.isfinite(value) else None
    except OverflowError:
        return None


def _used(value):
    value = _number(value)
    return value if value is not None and value >= 0 else None


def _expected(value):
    value = _number(value)
    return value if value is not None and 0 <= value <= LIMIT else None


def _elapsed_percent(resets, window_s, now):
    return LIMIT * min(1, max(0, 1 - (resets - now) / window_s))


def _codex_expected(reading, now):
    reported = reading.get("expected_percent")
    if reported is not None:
        return _expected(reported)
    resets = _number(reading.get("resets_at"))
    minutes = _number(reading.get("window_minutes"))
    if resets is None or minutes is None or minutes <= 0 or not math.isfinite(minutes * 60):
        return None
    return _elapsed_percent(resets, minutes * 60, time.time() if now is None else now)


def codex_measurement(reading, now=None):
    """Validate the Codex reading for routing and the index."""
    if not isinstance(reading, dict) or reading.get("verdict") == "unknown" or reading.get("stale") is True:
        return None
    used, expected = _used(reading.get("used_percent")), _codex_expected(reading, now)
    if used is None or expected is None:
        return None
    return {"used_percent": used, "expected_percent": expected, "resets_at": _number(reading.get("resets_at"))}


def _claude(accounts):
    pools = []
    for acct in accounts if isinstance(accounts, list) else []:
        if not isinstance(acct, dict):
            continue
        label, used = acct.get("account"), _used(acct.get("used_percent"))
        expected = _expected(acct.get("expected_percent"))
        if isinstance(label, str) and LABEL_RE.fullmatch(label) and used is not None and expected is not None:
            pools.append(("claude", "claude:" + label, used, expected, acct.get("stale") is True))
    return pools


def _credits(entries):
    """Usable credit pools as (pool, days_left), nearest renewal first."""
    pools = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        name, days = entry.get("account"), _used(entry.get("days_left"))
        if isinstance(name, str) and LABEL_RE.fullmatch(name) and days is not None:
            pools.append(("credits:" + name, days))
    return sorted(pools, key=lambda p: p[1])


def _fmt(pools):
    return ", ".join("%s used %s%g%% expected %g%% deficit %g" % (pool, ">=" if stale else "", used, expected,
                                                                  expected - used)
                     for _, pool, used, expected, stale in pools)


def pick(measurements, now=None):
    """Return (runtime, pool, reason), using now for Codex timing fallback if needed."""
    m = measurements if isinstance(measurements, dict) else {}
    codex = codex_measurement(m.get("codex"), now)
    pools = _claude(m.get("claude"))
    credits = _credits(m.get("credits"))
    if credits and credits[0][1] <= CREDITS_FIRST_DAYS:
        return "claude", credits[0][0], "api credits first: %s expire in %.1f days" % credits[0]
    open_pools = [p for p in pools if p[2] < LIMIT]
    skipped = [p for p in pools if p[2] >= LIMIT]
    if open_pools:
        # max keeps the first account on ties.
        best = max(open_pools, key=lambda p: p[3] - p[2])
        reason = "claude headless first, largest pace deficit: %s" % _fmt(open_pools)
        if skipped:
            reason += "; skipped at limit: %s" % _fmt(skipped)
        return best[0], best[1], reason
    why = "claude unmeasured" if not pools else "every claude account at or over its limit (%s)" % _fmt(pools)
    if credits:
        return "claude", credits[0][0], "%s; api credits: %s renew in %.1f days" % (why, *credits[0])
    if codex is not None:
        cx = [("codex", "codex", codex["used_percent"], codex["expected_percent"], False)]
        if codex["used_percent"] < LIMIT:
            return "codex", "codex", "%s; codex: %s" % (why, _fmt(cx))
        return "claude", "claude", "fallback: %s, codex at limit (%s)" % (why, _fmt(cx))
    return "claude", "claude", "fallback: %s, codex unmeasured" % why


def label(email):
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", email.split("@", 1)[0]).strip("-")[:20] or "acct"
    return "%s-%s" % (slug, hashlib.sha256(email.lower().encode()).hexdigest()[:8])


def _snapshot(path, now):
    """Return (account reading, skip reason) for a snapshot."""
    email = path.stem
    account = {"account": label(email)}
    try:
        mtime = path.stat().st_mtime
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return account, "malformed"
    week = doc.get("seven_day") if isinstance(doc, dict) else None
    if not isinstance(week, dict) or doc.get("account") != email:
        return account, "malformed"
    used, resets, written = _used(week.get("used_percentage")), _number(week.get("resets_at")), _number(doc.get("written_at"))
    if used is None or resets is None or written is None:
        return account, "malformed"
    if resets <= now:
        return account, "expired (seven_day window reset)"
    reading = dict(account, used_percent=used, expected_percent=_elapsed_percent(resets, CLAUDE_WINDOW_S, now),
                   resets_at=resets)
    age = now - min(written, mtime)
    if age > SNAPSHOT_MAX_AGE_S:
        return dict(reading, stale=True), "%d minutes old, used is a lower bound until reset" % (age // 60)
    return reading, None


def claude_snapshots(directory, now, *, include_unmeasured=False):
    """Return account readings and skip notes. For the index, keep labels of unmeasured accounts."""
    accounts, notes = [], []
    try:
        paths = sorted(p for p in Path(directory).iterdir() if p.name.endswith(".json") and "@" in p.name)
    except OSError:
        return accounts, notes
    for path in paths:
        account, why = _snapshot(path, now)
        if why:
            notes.append("claude:%s snapshot %s: %s" % (account["account"], "stale" if account.get("stale")
                                                         else "unmeasured", why))
        if "used_percent" in account or include_unmeasured:
            accounts.append(account)
    return accounts, notes


def _run_gate(args, *, env, capture_output, text, timeout):
    """subprocess.run, but stdin closed and the whole process group killed at the timeout.

    subprocess.run kills only the child, then waits for EOF on pipes a grandchild may still hold."""
    del capture_output, text
    proc = subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, 9)
        except OSError:
            pass
        proc.wait()
        proc.stdout.close()
        raise
    return subprocess.CompletedProcess(args, proc.returncode, out, None)


def read_codex_gate(run=_run_gate, timeout=30):
    """Return the raw `codex-headroom.sh --json` reading (exit 0, or 1 = near cap), or None when unreadable."""
    gate = Path.home() / ".claude/scripts/codex-headroom.sh"
    try:
        result = run([str(gate), "--json"], env=dict(os.environ, CODEX_HEADROOM_LOG="/dev/null"),
                     capture_output=True, text=True, timeout=timeout)
        reading = json.loads(result.stdout) if result.returncode in (0, 1) else None  # exit 1 = near cap, still dispatches
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return reading if isinstance(reading, dict) else None


def measure(codex, directory, now):
    """Return (measurement document, skip notes) for pick(), from a raw Codex reading and the snapshots."""
    if isinstance(codex, dict):
        reading = codex_measurement(codex, now)
        if reading is not None:
            codex = dict(codex, expected_percent=reading["expected_percent"])
    else:
        codex = None
    accounts, notes = claude_snapshots(directory, now)
    credits, credit_notes = lane_credits.readings(now)
    return {"codex": codex, "claude": accounts, "credits": credits}, notes + credit_notes


def snapshot_directory():
    return os.environ.get(SNAPSHOT_DIR_ENV) or Path.home() / ".claude/run/claude-usage"


def _load(source):
    try:
        text = sys.stdin.read() if source == "-" else Path(source).read_text()
        return json.loads(text)
    except (OSError, ValueError):
        return None


def main():
    args = sys.argv[1:]
    if args and (len(args) != 2 or args[0] != "--measurements"):
        print("usage: lane_pool.py [--measurements <file|->]", file=sys.stderr)
        return 2
    if args and args[1] == "-" and sys.stdin.isatty():
        print("lane_pool.py: --measurements - needs a document on stdin, not a terminal", file=sys.stderr)
        return 2
    if args:
        measurements = _load(args[1])
    else:
        now = time.time()
        measurements, notes = measure(read_codex_gate(), snapshot_directory(), now)
        for note in notes:
            print("lane_pool.py: " + note, file=sys.stderr)
    runtime, pool, reason = pick(measurements)
    print("%s %s" % (runtime, pool))
    print(reason)
    return 0


if __name__ == "__main__":
    sys.exit(main())
