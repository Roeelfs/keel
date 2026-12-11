#!/usr/bin/env python3
"""jsonl_ledger.py - the one copy of an append-only JSONL ledger's lock and line handling.

Owner of: the re-entrant per-path flock (`Lock`), the validated append (`append`) and the tolerant read (`read`).
Consumers: coordinate.py (coordination.jsonl) and admit.py (admissions.jsonl). Each consumer owns its own row
schema and passes its validator in; this module knows nothing about either schema.
Rules: ../specs/2026-11-29-overseer-admission.md §1
"""
import fcntl
import json


class Lock:
    """Exclusive flock on `path`; re-entrant within one process per lock path (a writer holds it across its
    read-check-write, and the append inside takes it again). Distinct paths nest in the caller's order."""
    _held = {}

    def __init__(self, path):
        self.path = path

    def __enter__(self):
        fh, n = self._held.get(self.path, (None, 0))
        if n:
            self._held[self.path] = (fh, n + 1)
            return self
        fh = open(self.path, "a")
        fcntl.flock(fh, fcntl.LOCK_EX)
        self._held[self.path] = (fh, 1)
        return self

    def __exit__(self, *exc):
        fh, n = self._held[self.path]
        if n > 1:
            self._held[self.path] = (fh, n - 1)
            return
        del self._held[self.path]
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


def append(path, row, validate, lock_path=None):
    """Validate, then append one row as a sorted-key JSON line under `lock_path` (default `<path>.lock`). -> row.
    A last line without its newline gets one first, so the new row never shares a physical line with it."""
    validate(row)
    line = (json.dumps(row, sort_keys=True) + "\n").encode("utf-8")
    with Lock(lock_path or path + ".lock"):
        with open(path, "ab+") as fh:
            if fh.seek(0, 2):
                fh.seek(-1, 2)
                line = (b"" if fh.read(1) == b"\n" else b"\n") + line
            fh.write(line)
    return row


def read(path, validate, errors=(ValueError,), *, missing_ok=True):
    """-> (valid rows in file order, skipped-line count, source error | None).
    A zero-length file is empty, as is a missing file when `missing_ok` is true.
    A line that is not JSON or fails `validate` (raising one of `errors`)
    is skipped and counted, never fatal. Any other open or read failure, including one mid-read, is a source
    error: the rows are then incomplete and the caller must not read them as the whole ledger."""
    rows, bad = [], 0
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError as exc:
        error = None if missing_ok and isinstance(exc, FileNotFoundError) else f"{type(exc).__name__}: {exc}"
        return rows, bad, error
    try:
        with fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                    validate(r)
                    rows.append(r)
                except errors:
                    bad += 1
    except OSError as exc:
        return rows, bad, f"{type(exc).__name__}: {exc}"
    return rows, bad, None

