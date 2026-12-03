#!/usr/bin/env python3
"""Record the desktop get_usage weekly all-model window for lane routing (until a native Claude usage reader exists)."""
import argparse
import datetime as dt
import json
import math
import os
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lane_pool import LABEL_RE, label, snapshot_directory  # noqa: E402

EMAIL_RE = re.compile(
    r"[A-Za-z0-9_+%-]+(?:\.[A-Za-z0-9_+%-]+)*@"
    r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
)
WEEKLY_LABEL = "Weekly · all models"


def weekly_window(document):
    plan = document.get("plan", document) if isinstance(document, dict) else None
    if not isinstance(plan, dict) or plan.get("status") != "ok":
        raise ValueError("usage plan status is not ok")
    windows = plan.get("windows")
    for window in windows if isinstance(windows, list) else []:
        label = window.get("label") if isinstance(window, dict) else None
        if isinstance(label, str) and label.startswith(WEEKLY_LABEL):
            return window
    raise ValueError("weekly all-model window is missing")


def snapshot(document, account):
    window = weekly_window(document)
    used = window.get("percentUsed")
    if type(used) not in (int, float) or used < 0 or not math.isfinite(used):
        raise ValueError("invalid weekly usage percentage")
    reset = window.get("resetsAt")
    try:
        if not isinstance(reset, str):
            raise ValueError
        parsed = dt.datetime.fromisoformat(reset[:-1] + "+00:00" if reset.endswith("Z") else reset)
        if parsed.tzinfo is None:
            raise ValueError
        resets_at = parsed.timestamp()
    except (ValueError, OverflowError, OSError):
        raise ValueError("invalid weekly reset timestamp") from None
    return {"account": account, "seven_day": {"used_percentage": used, "resets_at": resets_at},
            "written_at": time.time()}


def write_snapshot(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    try:
        with tmp:
            json.dump(data, tmp)
            tmp.write("\n")
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def resolve_account(value, directory):
    """The account email for an email, or for the pool id lane_pool prints (claude:<label> or <label>)."""
    if len(value) <= 250 and EMAIL_RE.fullmatch(value):
        return value
    pool = value.removeprefix("claude:")
    if LABEL_RE.fullmatch(pool):
        try:
            emails = [p.stem for p in Path(directory).iterdir() if p.name.endswith(".json") and "@" in p.name]
        except OSError:
            emails = []
        for email in emails:
            if label(email) == pool:
                return email
        raise ValueError(f"unknown pool id claude:{pool}: record it once with the account email")
    raise ValueError("invalid account: pass the email or the claude:<label> pool id")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account", required=True, help="the account email, or the pool id lane_pool prints")
    value = parser.parse_args().account
    if sys.stdin.isatty():
        print("record_claude_usage.py: pipe the get_usage JSON on stdin", file=sys.stderr)
        return 2
    try:
        directory = Path(snapshot_directory())
        account = resolve_account(value, directory)
        data = snapshot(json.load(sys.stdin), account)
        write_snapshot(directory / f"{account}.json", data)
        print(f"recorded claude:{label(account)} used {data['seven_day']['used_percentage']:g}%")
    except (ValueError, OSError, OverflowError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else "could not record usage snapshot"
        print(f"record_claude_usage.py: {message}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
