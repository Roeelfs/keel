#!/usr/bin/env python3
"""Scope steward: one feature in flight per program, and no new spec while its acceptance is red. Read-only.

Run at every manager wake (references/role.md step 3d; references/manager-contract.md "Scope steward"):
  scope_steward.py --program SLUG [--registry PATH]

Reads three things:
  registry   the repo's acceptance registry, {"entries": [{id, program, status: red|green, ...}]}. Found by
             --registry, else $ACCEPTANCE_REGISTRY (a file path), else the line
             `Acceptance registry: <repo-relative path>` in the AGENTS.md of each manifest repo. A declared
             registry is read at the repo's origin default branch (as last fetched), so a stale or dirty
             checkout cannot answer; a repo with no such ref is read from its files.
  manifest   <programs>/SLUG.json and every program folded into it. A feature in flight is an open binding with
             a worker carrier. The map issue and the acceptance script's own ticket are not features.
  ledger     <programs>/admissions.jsonl `spec` requests, plus bindings whose artifact is a spec file. A spec is
             closed when its request was withdrawn, parked, killed or joined, or its binding was retired later.

An entry belongs to the program when its `program` is the slug (any case) or its `map` is the program's map
issue. `last_green.date`, when present, dates the red: a spec started before that day is not counted.
A spec for a ticket a red entry names in `unblocks` (or its own `ticket`) is the work that turns it green, so it
is allowed while red; every other open spec is not.

Exit 0: nothing violated. Exit 1: one VIOLATION line per broken rule. Exit 2: CANNOT CHECK, which is never a pass
(no registry declared, one unreadable or malformed, or a program with work in flight and no entry).
"""
import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import admit_schema as adm  # noqa: E402
import program_family as pf  # noqa: E402

ENV = "ACCEPTANCE_REGISTRY"
DECLARED = re.compile(r"^[\s>*_-]*acceptance registry[*_]*:[*_]*\s*`?([^\s`]+)", re.I | re.M)
SPEC_FILE = re.compile(r"(^|/)specs?/[^\s]*\.md$")
WORKERS = frozenset({"lane", "session", "agent", "workflow", "bg"})
CLOSED_SPEC = frozenset({"withdrawn", "parked", "killed", "joined"})


class CannotCheck(Exception):
    pass


def _git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def _repo_file(repo, path):
    """-> (text | None, where it was read)."""
    ref = (_git(repo, "rev-parse", "--abbrev-ref", "origin/HEAD") or "").strip()
    if ref:
        return _git(repo, "show", f"{ref}:{path}"), f"{repo} {ref}:{path}"
    full = os.path.join(repo, path)
    try:
        with open(full, encoding="utf-8") as fh:
            return fh.read(), full
    except OSError:
        return None, full


def parse_registry(text, where):
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise CannotCheck(f"acceptance registry {where} is not JSON: {exc}") from exc
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise CannotCheck(f"acceptance registry {where} has no `entries` list")
    for i, e in enumerate(entries):
        if not isinstance(e, dict) or not all(isinstance(e.get(k), str) and e[k] for k in ("id", "program")) \
                or e.get("status") not in ("red", "green"):
            raise CannotCheck(f"acceptance registry {where} entry {i}: needs id, program and status red|green")
    return entries


def load_registry(manifests, explicit=None):
    """-> (entries, [where read])."""
    path = explicit or os.environ.get(ENV)
    if path:
        try:
            with open(os.path.expanduser(path), encoding="utf-8") as fh:
                return parse_registry(fh.read(), path), [path]
        except OSError as exc:
            raise CannotCheck(f"acceptance registry unreadable: {exc}") from exc
    repos = sorted({os.path.expanduser(r["path"]) for m in manifests for r in m.get("repos") or [] if r.get("path")})
    entries, read = [], []
    for repo in repos:
        declared = DECLARED.search(_repo_file(repo, "AGENTS.md")[0] or "")
        if not declared:
            continue
        text, where = _repo_file(repo, declared.group(1))
        if text is None:
            raise CannotCheck(f"declared acceptance registry is missing: {where}")
        entries += parse_registry(text, where)
        read.append(where)
    if not read:
        raise CannotCheck("no acceptance registry is declared: add `Acceptance registry: <path>` to the AGENTS.md "
                          f"of a manifest repo, or set {ENV} (repos looked at: {', '.join(repos) or 'none'})")
    return entries, read


def _read_manifest(path):
    try:
        with open(path, encoding="utf-8") as fh:
            m = json.load(fh)
    except (OSError, ValueError) as exc:
        raise CannotCheck(f"program manifest unreadable: {exc}") from exc
    if not isinstance(m, dict):
        raise CannotCheck(f"program manifest {path} is not an object")
    return m


def load_family(slug, programs):
    """-> {slug: manifest} of the program and every program folded into it."""
    own = _read_manifest(os.path.join(programs, f"{slug}.json"))
    rows = pf.load_manifests(programs)
    paths = {r["slug"]: r["manifest"] for r in rows}
    return {slug: own, **{s: _read_manifest(paths[s]) for s in pf.fold_family(slug, rows)}}


def _map_issue(m):
    return (m.get("map") or {}).get("issue")


def owned(entries, family):
    names = {s.casefold() for s in family}
    maps = {_map_issue(m) for m in family.values()} - {None}
    return [e for e in entries if e["program"].casefold() in names or e.get("map") in maps]


def features(family, entries):
    """Tickets of open bindings with a worker carrier, less the map issues and the acceptance scripts' tickets."""
    skip = {_map_issue(m) for m in family.values()} | {e.get("ticket") for e in entries}
    return sorted({b["ticket"] for m in family.values() for b in m.get("bindings") or []
                   if b["ticket"] not in skip and any(c.get("type") in WORKERS for c in b.get("carriers") or [])})


def _retired(family, programs):
    """-> {ticket: newest binding-retired timestamp}."""
    out = {}
    for slug in family:
        try:
            with open(os.path.join(programs, f"{slug}.events.jsonl"), encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        except FileNotFoundError:
            continue
        for line in lines:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict) and e.get("event") == "binding-retired" and e.get("lane"):
                out[e["lane"]] = max(out.get(e["lane"], ""), str(e.get("ts") or ""))
    return out


def open_specs(family, programs, now):
    """-> [(ticket, started ISO, source)], oldest first."""
    led = adm.Ledger(programs)
    if led.error:
        raise CannotCheck(f"admissions ledger unreadable: {led.error}")
    retired = _retired(family, programs)
    found = []
    for aid, rows in led.ids.items():
        first = adm.subject(rows)
        if first.get("kind") != "spec" or first.get("program") not in family:
            continue
        d = adm.last_decision(rows)
        ended = adm.state(rows, now) in CLOSED_SPEC or adm.effective(d) in adm.POOL_VERDICTS
        if not ended and retired.get(first["ticket"], "") <= first["ts"]:
            found.append((first["ticket"], first["ts"], aid))
    for m in family.values():
        found += [(b["ticket"], str(b.get("bound_at") or ""), b["artifact"]) for b in m.get("bindings") or []
                  if SPEC_FILE.search(str(b.get("artifact") or ""))]
    return sorted(found, key=lambda s: s[1])


def red_since(red):
    """The first day any red entry can have been red, or "" when one was never green."""
    return min((str((e.get("last_green") or {}).get("date") or "") for e in red), default="")


def check(slug, programs, now, registry=None):
    """-> (exit code, output lines)."""
    family = load_family(slug, programs)
    entries, read = load_registry(list(family.values()), registry)
    mine = owned(entries, family)
    flight, specs = features(family, mine), open_specs(family, programs, now)
    if not mine:
        if flight or specs:
            raise CannotCheck(f"{slug} has work in flight and no entry in the acceptance registry "
                              f"({', '.join(read)}): write its acceptance scenario first")
        return 0, [f"scope: OK {slug}: nothing in flight and no acceptance entry"]
    red = [e for e in mine if e["status"] == "red"]
    ids = ", ".join(e["id"] for e in red)
    out = []
    if red and len(flight) > 1:
        out.append(f"VIOLATION wip: acceptance {ids} is red with {len(flight)} features in flight "
                   f"(limit 1): {', '.join(flight)}")
    since = red_since(red)
    started = {}
    allowed = {t for e in red for t in [e.get("ticket"), *(e.get("unblocks") or [])] if t}
    for ticket, ts, _ in specs if red else []:
        if ts[:10] >= since and ticket not in allowed:
            started[ticket] = max(started.get(ticket, ""), ts[:10])
    if started:
        newest = sorted(started, key=lambda t: (started[t], t), reverse=True)
        out.append(f"VIOLATION spec-while-red: acceptance {ids} is red with {len(started)} open specs (newest first): "
                   + ", ".join(f"{t} ({started[t]})" for t in newest))
    state = f"red ({ids})" if red else "green"
    head = f"scope: {'VIOLATED' if out else 'OK'} {slug}: acceptance {state}, {len(flight)} in flight"
    return (1 if out else 0), [head, *out, f"registry: {', '.join(read)}"]


def main(argv=None, now=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--program", required=True)
    ap.add_argument("--registry", help=f"registry file; overrides ${ENV} and AGENTS.md")
    a = ap.parse_args(argv)
    try:
        rc, lines = check(a.program, adm.programs_dir(), now or adm.dt.datetime.now(adm.dt.timezone.utc), a.registry)
    except CannotCheck as exc:
        rc, lines = 2, [f"scope: CANNOT CHECK {a.program} (not a pass): {exc}"]
    print("\n".join(lines))
    return rc


if __name__ == "__main__":
    sys.exit(main())
