#!/usr/bin/env python3
"""Plan-included Claude API credits as a headless lane pool. One owner for their setup, state and key.

A Max or Ultra plan grants monthly API credits to one linked Console organization. They expire at the
renewal, and `claude -p` spends them only when it runs with that organization's API key.

Usage:
  lane_credits.py add <label> --renews-day <1-31> [--max-budget-usd <x>]
                              run in a real terminal: `security` prompts for the key. Also unparks the pool.
  lane_credits.py launch <label>   print what a lane needs: the --settings JSON, then the spend cap
  lane_credits.py park <label>     stop picking this pool until its next renewal (or the next `add`)

A label is a short opaque name ([A-Za-z0-9_-]{1,32}), never an email. The key lives only in the macOS
Keychain, as service lane-credits-<label>. A lane reads it through Claude Code's apiKeyHelper, so it
is never in an environment, an argv or a file. A key beats the plan login for that one process only.
Pools: ~/.claude/run/lane-credits.json          {"<label>": {"renews_day": n, "max_budget_usd": x}}
Parks: ~/.claude/run/lane-credits-parked.json   {"<label>": <epoch the park ends>}
No config, or no key in the Keychain, means no pool: the lane pick behaves as if this file did not exist.
"""
import argparse
import calendar
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path

LABEL_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
DEFAULT_CAP_USD = 10.0
DAY_S = 24 * 60 * 60


def _run_dir():
    return Path.home() / ".claude/run"


def _read(path):
    """The JSON object at path; {} when the file is absent. Anything else unreadable raises ValueError."""
    try:
        doc = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except OSError as err:
        raise ValueError(str(err)) from err
    if not isinstance(doc, dict):
        raise ValueError("not a JSON object")
    return doc


def _write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name)
    with os.fdopen(fd, "w") as fh:
        json.dump(doc, fh, indent=2, sort_keys=True)
    os.replace(tmp, path)


def config_path():
    return _run_dir() / "lane-credits.json"


def parks_path():
    return _run_dir() / "lane-credits-parked.json"


def service(label):
    return "lane-credits-" + label


def _valid(label, pool):
    if not LABEL_RE.fullmatch(label) or not isinstance(pool, dict):
        return False
    day, cap = pool.get("renews_day"), pool.get("max_budget_usd", DEFAULT_CAP_USD)
    return (type(day) is int and 1 <= day <= 31
            and isinstance(cap, (int, float)) and not isinstance(cap, bool) and 0 < cap < float("inf"))


def _renewal_in(year, month, day):
    """Local midnight of the renewal day; a short month renews on its last day."""
    day = min(day, calendar.monthrange(year, month)[1])
    return datetime(year, month, day).timestamp()


def renewals(day, now):
    """(last renewal, next renewal) around now, as epochs."""
    today = date.fromtimestamp(now)
    months = [((today.year * 12 + today.month - 1 + step) // 12, (today.month - 1 + step) % 12 + 1)
              for step in (-1, 0, 1)]
    points = [_renewal_in(year, month, day) for year, month in months]
    return max(p for p in points if p <= now), min(p for p in points if p > now)


def park_until(day, now):
    """The next renewal. Inside the first day after a renewal, retry in a day instead: the grant may
    simply not have landed yet, and parking for the whole month would waste it."""
    last, upcoming = renewals(day, now)
    return now + DAY_S if now - last < DAY_S else upcoming


def has_key(label):
    try:
        return subprocess.run(["security", "find-generic-password", "-s", service(label)], timeout=10,
                              stdin=subprocess.DEVNULL, capture_output=True).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def readings(now):
    """Return ([{"account", "days_left"}] for every usable pool, notes on the skipped ones)."""
    try:
        pools, parks = _read(config_path()), _read(parks_path())
    except ValueError as err:
        return [], ["credits config unreadable: %s" % err]
    usable, notes = [], []
    for label, pool in sorted(pools.items()):
        until = parks.get(label, 0)
        if not _valid(label, pool):
            notes.append("a credits pool is malformed in %s" % config_path().name)
        elif isinstance(until, (int, float)) and until > now:
            notes.append("credits:%s parked until %s" % (label, date.fromtimestamp(until).isoformat()))
        elif not has_key(label):
            notes.append("credits:%s has no Keychain key (%s)" % (label, service(label)))
        else:
            usable.append({"account": label, "days_left": (renewals(pool["renews_day"], now)[1] - now) / DAY_S})
    return usable, notes


def _pool(label):
    pool = _read(config_path()).get(label)
    if not _valid(label, pool):
        raise ValueError("no valid credits pool named %s" % label)
    return pool


def launch(label):
    pool = _pool(label)
    helper = "security find-generic-password -s %s -w" % service(label)
    print(json.dumps({"apiKeyHelper": helper}))
    print("%g" % pool.get("max_budget_usd", DEFAULT_CAP_USD))


def park(label):
    until = park_until(_pool(label)["renews_day"], time.time())
    _write(parks_path(), {**_read(parks_path()), label: until})
    print("credits:%s parked until %s" % (label, date.fromtimestamp(until).isoformat()))


def add(label, renews_day, cap):
    pool = {"renews_day": renews_day, "max_budget_usd": cap}
    if not _valid(label, pool):
        raise ValueError("needs a label of [A-Za-z0-9_-], a day from 1 to 31 and a positive cap")
    pools, parks = _read(config_path()), _read(parks_path())
    # -w last, with no value: `security` prompts, so the key is never in argv or shell history.
    subprocess.run(["security", "add-generic-password", "-U", "-a", "lane", "-s", service(label), "-w"], check=True)
    stored = subprocess.run(["security", "find-generic-password", "-s", service(label), "-w"], check=True,
                            capture_output=True, text=True).stdout.strip()
    if not stored.startswith("sk-ant-"):
        raise ValueError("the stored value is not an Anthropic API key; run add again")
    _write(config_path(), {**pools, label: pool})
    _write(parks_path(), {k: v for k, v in parks.items() if k != label})
    print("credits:%s ready: renews on day %d, at most $%g per lane" % (label, renews_day, cap))


def main():
    parser = argparse.ArgumentParser(description="Plan-included Claude API credits as a lane pool.")
    verbs = parser.add_subparsers(dest="verb", required=True)
    for name in ("add", "launch", "park"):
        verb = verbs.add_parser(name)
        verb.add_argument("label")
        if name == "add":
            verb.add_argument("--renews-day", type=int, required=True)
            verb.add_argument("--max-budget-usd", type=float, default=DEFAULT_CAP_USD)
    args = parser.parse_args()
    try:
        if args.verb == "add":
            add(args.label, args.renews_day, args.max_budget_usd)
        else:
            {"launch": launch, "park": park}[args.verb](args.label)
    except (ValueError, OSError, subprocess.CalledProcessError) as err:
        print("lane_credits.py: %s" % err, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
