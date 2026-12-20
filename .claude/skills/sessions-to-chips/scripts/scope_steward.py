#!/usr/bin/env python3
"""Scope steward: one feature in flight per program, and no new spec while product acceptance is red. Read-only.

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
is allowed while product acceptance is red. Harness reds do not restrict new specs.
The first tier recorded on an admission start is frozen until a founder amend ruling JOINS scope into the open spec
(which gets one delta-only review round). Other scope is CUT to the spec's `## Cut` section, never split off.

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
import work_state_store as st  # noqa: E402

ENV = "ACCEPTANCE_REGISTRY"
PARKED_HOLD = "scope-parked"
OFFLINE = {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}
DECLARED = re.compile(r"^[\s>*_-]*acceptance registry[*_]*:[*_]*\s*`?([^\s`]+)", re.I | re.M)
SPEC_FILE = re.compile(r"(^|/)specs?/[^\s]*\.md$")
WORKERS = frozenset({"lane", "session", "agent", "workflow", "bg"})
CLOSED_SPEC = frozenset({"withdrawn", "parked", "killed", "joined"})


class CannotCheck(Exception):
    pass


def _git(repo, *args, offline=False):
    env = {**os.environ, **OFFLINE} if offline else None
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, env=env)
    return r.stdout if r.returncode == 0 else None


def _repo_file(repo, path, proof=False):
    """-> (text | None, where it was read). `proof` reads offline and raises when the file is there but unreadable."""
    ref = (_git(repo, "rev-parse", "--abbrev-ref", "origin/HEAD", offline=proof) or "").strip()
    if ref:
        text, where = _git(repo, "show", f"{ref}:{path}", offline=proof), f"{repo} {ref}:{path}"
        if proof and text is None and _git(repo, "ls-tree", ref, "--", path, offline=True) != "":
            raise CannotCheck(f"acceptance source unreadable: {where}")
        return text, where
    full = os.path.join(repo, path)
    try:
        with open(full, encoding="utf-8") as fh:
            return fh.read(), full
    except OSError as exc:
        if proof and not isinstance(exc, FileNotFoundError):
            raise CannotCheck(f"acceptance source unreadable: {exc}") from exc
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


def load_registry(manifests, explicit=None, proof=False):
    """-> (entries, [where read]). `proof` also refuses a repo that is gone: its registry could hold a scenario."""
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
        if proof and not os.path.isdir(repo):
            raise CannotCheck(f"acceptance source repo unreadable: {repo}")
        declared = DECLARED.search(_repo_file(repo, "AGENTS.md", proof)[0] or "")
        if not declared:
            continue
        text, where = _repo_file(repo, declared.group(1), proof)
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


def worker_tickets(family):
    maps = {_map_issue(m) for m in family.values()}
    return {b["ticket"] for m in family.values() for b in m.get("bindings") or []
            if b["ticket"] not in maps and any(c.get("type") in WORKERS for c in b.get("carriers") or [])}


def features(family, entries):
    """The plain gate excludes the acceptance scripts' own tickets from its worker count."""
    return sorted(worker_tickets(family) - {e.get("ticket") for e in entries})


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
    """Return (ticket, started ISO, source) records and any scope-freeze violations."""
    led = adm.Ledger(programs)
    if led.error:
        raise CannotCheck(f"admissions ledger unreadable: {led.error}")
    retired = _retired(family, programs)
    found, violations = [], []
    for aid, rows in led.ids.items():
        first = adm.subject(rows)
        if first.get("kind") != "spec" or first.get("program") not in family:
            continue
        d = adm.last_decision(rows)
        ended = adm.state(rows, now) in CLOSED_SPEC or adm.effective(d) in adm.POOL_VERDICTS
        if not ended and retired.get(first["ticket"], "") <= first["ts"]:
            found.append((first["ticket"], first["ts"], aid))
            violation = tier_violation(first["ticket"], aid, rows)
            if violation:
                violations.append(violation)
    for m in family.values():
        found += [(b["ticket"], str(b.get("bound_at") or ""), b["artifact"]) for b in m.get("bindings") or []
                  if SPEC_FILE.search(str(b.get("artifact") or ""))]
    return found, violations


# "absorb" is the ledger's recorded word for a join before 2026-12-20; ledger rows are history, so it still reads.
JOIN_REASONS = ("join", "absorb")


def tier_violation(ticket, aid, rows):
    frozen, current = None, None
    for row in rows:
        if adm.effective(row) not in adm.STARTS:
            continue
        tier = (row.get("ceiling") or {}).get("review_tier")
        if tier is None:
            continue
        current = tier
        if frozen is None or (row["verb"] == "ruling" and row["reason"].strip().lower() in JOIN_REASONS):
            frozen = tier
    if current is None or adm.TIERS.index(current) <= adm.TIERS.index(frozen):
        return None
    return (f"VIOLATION scope-freeze: {ticket} ({aid}) review tier {frozen} -> {current}. "
            f"Restore the admitted tier or obtain a founder ruling and run: {adm.CMD} ruling --id {aid} "
            f'--verdict amend --review-tier {current} --reason join '
            '--quote "<founder words>" --changes "<joined scope>" (or CUT the scope to the spec\'s ## Cut section)')


def red_since(red):
    """The first day any red entry can have been red, or "" when one was never green."""
    return min((str((e.get("last_green") or {}).get("date") or "") for e in red), default="")


def scenario_tickets(entry):
    return {t for t in (entry.get("ticket"), *(entry.get("unblocks") or [])) if t}


def _prove_family(slug, programs, family):
    """Raise unless every manifest of the family is known and its bindings are readable. The gate does not ask
    this: old manifests still carry `lanes`/`claims`, and a hold is what must fail closed on them."""
    try:
        rows = pf.load_manifests(programs, strict=True)
    except (OSError, ValueError) as exc:
        raise CannotCheck(f"a program manifest is unreadable, so the folds are unknown: {exc}") from exc
    if family[slug].get("program") != slug:
        raise CannotCheck(f"manifest does not identify program {slug}")
    for s in {r["slug"] for r in rows if r["slug"] in family or r["absorbed_by"] in family}:
        if sum(r["slug"] == s for r in rows) > 1:
            raise CannotCheck(f"two manifests name program {s}")
    for s, m in family.items():
        if set(m) & {"lanes", "claims"}:
            raise CannotCheck(f"program manifest {s} has unmigrated bindings")
        if not isinstance(m.get("map") or {}, dict) or not isinstance(m.get("repos") or [], list) \
                or not all(isinstance(r, dict) for r in m.get("repos") or []):
            raise CannotCheck(f"program manifest {s}: invalid map or repos")
        try:
            st.validate_bindings(m.get("bindings", []))
        except st.SchemaError as exc:
            raise CannotCheck(f"program manifest {s}: {exc}") from exc


def _prove_links(entries):
    for e in entries:
        unblocks = e.get("unblocks") or []
        if not isinstance(unblocks, list) \
                or not all(isinstance(t, str) for t in (e.get("ticket") or "", e.get("map") or "", *unblocks)):
            raise CannotCheck(f"acceptance entry {e['id']}: ticket and map must be ticket ids, unblocks a list of them")


def parking_candidates(slug, programs=None):
    """Unbound tickets explicitly tied to an acceptance scenario outside the single active feature."""
    programs = adm.programs_dir(programs)
    family = load_family(slug, programs)
    _prove_family(slug, programs, family)
    entries, _ = load_registry(list(family.values()), proof=True)
    _prove_links(entries)
    mine = owned(entries, family)
    workers = worker_tickets(family)
    # A bound scenario ticket directly identifies its feature. With only indirect links,
    # require a single worker ticket so unrelated work cannot make the proof ambiguous.
    direct = any(e.get("ticket") in workers for e in mine)
    if (family[slug].get("absorbed_by") or not any(e["status"] == "red" for e in mine)
            or (not direct and len(workers) != 1)):
        raise CannotCheck("scope parking requires a red acceptance entry and exactly one feature in flight")
    active = [e for e in mine if workers & scenario_tickets(e)]
    if len(active) != 1:
        tickets = ", ".join(sorted(workers))
        raise CannotCheck(f"acceptance registry does not identify one scenario for active tickets: {tickets}")
    outside = set().union(*(scenario_tickets(e) for e in mine if e is not active[0]))
    bound = {b["ticket"] for m in family.values() for b in m.get("bindings") or []}
    return outside - scenario_tickets(active[0]) - bound - {_map_issue(m) for m in family.values()}


def check(slug, programs, now, registry=None):
    """-> (exit code, output lines)."""
    family = load_family(slug, programs)
    entries, read = load_registry(list(family.values()), registry)
    mine = owned(entries, family)
    flight = features(family, mine)
    specs, out = open_specs(family, programs, now)
    if not mine:
        if flight or specs:
            raise CannotCheck(f"{slug} has work in flight and no entry in the acceptance registry "
                              f"({', '.join(read)}): write its acceptance scenario first")
        return 0, [f"scope: OK {slug}: nothing in flight and no acceptance entry"]
    red = [e for e in mine if e["status"] == "red"]
    ids = ", ".join(e["id"] for e in red)
    if red and len(flight) > 1:
        out.append(f"VIOLATION wip: acceptance {ids} is red with {len(flight)} features in flight "
                   f"(limit 1): {', '.join(flight)}")
    product_red = [e for e in red if e.get("red_reason") != "harness"]
    since = red_since(product_red)
    started = {}
    allowed = set().union(*(scenario_tickets(e) for e in product_red))
    for ticket, ts, _ in specs if product_red else []:
        if ts[:10] >= since and ticket not in allowed:
            started[ticket] = max(started.get(ticket, ""), ts[:10])
    if started:
        newest = sorted(started, key=lambda t: (started[t], t), reverse=True)
        product_ids = ", ".join(e["id"] for e in product_red)
        out.append(f"VIOLATION spec-while-red: acceptance {product_ids} is red with {len(started)} open specs (newest first): "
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
