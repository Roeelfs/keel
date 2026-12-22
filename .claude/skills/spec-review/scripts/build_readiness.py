#!/usr/bin/env python3
"""Build readiness: the executable implementation review that runs before any build dispatch.

Usage:
    python3 build_readiness.py <spec.md> [--root <repo root>] [--ship <name>] [--done]

Reads the `## Build readiness` section of the spec, else of its `<spec-without-.md>.review.md`:

    ## Build readiness
    Acceptance: `pytest tests/e2e/test_install.py` on the test org
    Last run: 2026-12-14 fail — first refusal: src/install.py:88 claim ref missing
    Order: the end-to-end path (walking skeleton) is built first, then hardening

    ### Gate walk
    | Site | Guard | Status |
    | src/install.py:88 | claim ref present | fail: 2 caller |
    | src/grant.py:12 | grant approved | run-only: stage 8 |

    ### Run stages
    | Stage | What runs | Why not earlier |
    | stage 8 | the attended install on the new Org | the Org exists only after the signup |

    ### Lifetimes
    | Lifetime A | Value A | Lifetime B | Value B | Status |
    | invite token | 7d | claim ref | 24h | ok |

    ### Environment
    | Need | Status |
    | INSTALL_FLAG on the test org | present |

Checks: a repo path named in Acceptance exists; the scenario ran at least once (pass, or fail at a
named first refusal); every Gate walk site is settled (below); no Lifetimes pair is a `conflict`; no
Environment need is `missing` (Lifetimes and Environment accept a `none: <why>` line instead of a
table); Order puts the end-to-end path first.

Gate walk statuses:
- `pass`: evidence shows the gate opens.
- `fail: <builder>`: evidence shows it refuses today, and this ship of the spec builds the fix (`scope <n>`,
  a numbered `## Scope` or `## User Stories` item, when the spec names no ships). A `fail` with no such builder blocks.
- `run-only: <stage>`: only the real run can prove it. The stage needs a complete `### Run stages` row, and
  at least one gate checked must not be run-only.
- `unknown`: nobody has settled it. Always blocks.

`--done` asks whether the ship is finished, not whether its build may start: the last run must be `pass`
and every Gate walk row must be `pass`, so a run-only gate blocks until its stage ran and the row says so.

Prints one JSON object: `{ship, done, checked: {<table>: <rows>}, skipped: [{table, row, ship}],
runOnly: [{row, stage}], toBuild: [{row, builder}], blockers: [{check, problem, next}]}`; `next` is the
command or step that clears the blocker. Exit 0 when `blockers` is empty, else 1.

The three tables may carry a `Ship` column (comma-separated ship names; empty, `-` or `all` means every
ship). `--ship X` skips the rows assigned only to other ships and checks everything else. Ship names come
from the spec's `## Ships` table, else from the Ship columns. An unknown `--ship`, a row naming an unknown
ship, and a ship with no Gate walk row left are blockers.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import ship_plan

LAST_RUN_RE = re.compile(r"^Last run:\s*(\d{4}-\d{2}-\d{2})\s+(pass|fail)\b(.*)$", re.MULTILINE | re.IGNORECASE)
REFUSAL_RE = re.compile(r"first refusal:\s*(\S.*)", re.IGNORECASE)
ORDER_RE = re.compile(r"end-to-end|end to end|walking skeleton|\be2e\b", re.IGNORECASE)
NONE_RE = re.compile(r"^none:\s*\S", re.MULTILINE | re.IGNORECASE)
TABLES = (
    ("Gate walk", "Site", ("pass", "fail: <builder>", "run-only: <stage>", "unknown"), "unknown", False),
    ("Lifetimes", "Lifetime A", ("ok", "conflict"), "conflict", True),
    ("Environment", "Need", ("present", "missing"), "missing", True),
)


def readiness_section(text):
    m = re.search(r"^##\s+Build readiness\s*$", text, re.MULTILINE | re.IGNORECASE)
    if not m:
        return None
    nxt = re.search(r"^##\s+\S", text[m.end():], re.MULTILINE)
    return text[m.end(): m.end() + nxt.start()] if nxt else text[m.end():]


def subsection(body, title):
    m = re.search(r"^###\s+" + re.escape(title) + r"\s*$", body, re.MULTILINE | re.IGNORECASE)
    if not m:
        return None
    nxt = re.search(r"^#{1,3}\s+\S", body[m.end():], re.MULTILINE)
    return body[m.end(): m.end() + nxt.start()] if nxt else body[m.end():]


def field(body, name):
    m = re.search(r"^" + re.escape(name) + r":\s*(.*)$", body, re.MULTILINE | re.IGNORECASE)
    return m.group(1).strip() if m else None


def rows(body):
    lines = [l.strip() for l in body.splitlines() if l.strip().startswith("|")]
    cells = [[c.strip().strip("*`").strip() for c in l.strip("|").split("|")] for l in lines]
    return [c for c in cells if not all(re.fullmatch(r":?-{3,}:?", x) for x in c if x)]


def ship_names(head, row):
    """Lower-cased ship names in a row's Ship cell; empty means the row applies to every ship."""
    i = next((i for i, h in enumerate(head) if h.lower() == "ship"), None)
    cell = row[i].lower() if i is not None and i < len(row) else ""
    names = {n.strip().strip("*`").strip() for n in cell.split(",")} - {""}
    return set() if names <= {"-", "—", "all"} or "all" in names else names


def known_ships(spec_text, body):
    """Lower-cased names from the spec's `## Ships` table, else every name the Ship columns use."""
    _, ships = ship_plan.section(spec_text, "Ships")
    planned = {r["ship"].lower() for r in ship_plan.table(ships)[1]} - {"", "defer"} if ships else set()
    if planned:
        return planned
    tables = [rows(subsection(body, t[0]) or "") for t in TABLES]
    return {n for table in tables for row in table[1:] for n in ship_names(table[0], row)}


def builders(spec_text, ships):
    """What a `fail:` row may name: a ship, or `scope <n>` when the spec names no ships."""
    _, scope = ship_plan.section(spec_text, "Scope", "User Stories")
    return ships or {f"scope {n}" for n in re.findall(r"^\s*(\d+)\.\s", scope or "", re.MULTILINE)}


def run_stages(body):
    """Lower-cased stages whose `### Run stages` row says what runs and why nothing earlier can prove it."""
    return {r[0].lower() for r in rows(subsection(body, "Run stages") or "")[1:]
            if len(r) >= 3 and not any(c.lower() in ship_plan.EMPTY for c in r[:3])}


def acceptance_paths(value):
    paths = []
    for token in value.split():
        token = token.strip("`'\"(),;").split("::")[0]
        if "://" in token or "/" not in token:
            continue
        paths.append(token.rstrip("/.:"))
    return paths


def blocker(check, problem, nxt):
    return {"check": check, "problem": problem, "next": nxt}


def check_acceptance(body, root):
    value = field(body, "Acceptance")
    if not value:
        return [blocker("acceptance", "no `Acceptance:` line",
                        "add `Acceptance: <command or test path>` naming the done-scenario test")]
    paths = acceptance_paths(value)
    if not paths:
        return [blocker("acceptance", f"`Acceptance: {value}` names no repo path",
                        "name the acceptance test file (repo-relative) in the Acceptance line")]
    return [blocker("acceptance", f"acceptance path `{p}` does not exist under {root}",
                    f"write the failing acceptance test at {p} first, then rerun build_readiness.py")
            for p in paths if not (root / p).exists()]


def check_last_run(body, done):
    m = LAST_RUN_RE.search(body)
    if not m:
        return [blocker("last-run", "no `Last run: <YYYY-MM-DD> pass|fail` line: the scenario never ran",
                        "run the Acceptance command once and record `Last run: <date> pass` or "
                        "`Last run: <date> fail — first refusal: <file:line or error>`")]
    if done and m.group(2).lower() == "fail":
        return [blocker("last-run", "the last run failed, so the ship is not done",
                        "rerun the Acceptance command to a pass and record `Last run: <date> pass`")]
    if m.group(2).lower() == "fail" and not REFUSAL_RE.search(m.group(3)):
        return [blocker("last-run", "the last run failed with no named first refusal",
                        "rerun the Acceptance command and record where it first refuses: "
                        "`first refusal: <file:line or error text>`")]
    return []


def check_gate(name, value, scope):
    """Blockers for a `fail` or `run-only` Gate walk row; an accepted one is listed in the receipt."""
    status, _, target = (part.strip() for part in value.partition(":"))
    if status == "fail":
        known, receipt, field_name = scope["builders"], scope["toBuild"], "builder"
        nxt = (f"write `fail: <builder>` for what builds it, one of: {', '.join(sorted(known)) or 'none named yet'}; "
               f"if nothing in this spec does, fix `{name}` first and mark it pass")
    else:
        known, receipt, field_name = scope["stages"], scope["runOnly"], "stage"
        nxt = ("write `run-only: <stage>` and give that stage a `### Run stages` row "
               "(| Stage | What runs | Why not earlier |) with every cell filled")
    if target not in known:
        return [blocker("gate walk", f"Site `{name}` is `{status}` and names no known {field_name}"
                        + (f": `{target}`" if target else ""), nxt)]
    receipt.append({"row": name, field_name: target})
    if scope["done"]:
        proof = f"run {target}" if field_name == "stage" else f"finish {target} and rerun the scenario"
        return [blocker("gate walk", f"Site `{name}` is still `{value}`, so the ship is not done",
                        f"{proof}, then record pass with its evidence, or what it found")]
    return []


def check_table(body, title, key, allowed, bad, none_ok, scope):
    sub = subsection(body, title)
    if sub is None:
        return [blocker(title.lower(), f"no `### {title}` subsection",
                        f"add `### {title}` with its table" + (" or a `none: <why>` line" if none_ok else ""))]
    table = rows(sub)
    if not table:
        if none_ok and NONE_RE.search(sub):
            return []
        return [blocker(title.lower(), f"`### {title}` has no rows",
                        f"fill the `### {title}` table" + (" or write `none: <why>`" if none_ok else ""))]
    head = [h.lower() for h in table[0]]
    status = next((i for i, h in enumerate(head) if h == "status"), None)
    if status is None:
        return [blocker(title.lower(), f"`### {title}` table has no Status column",
                        f"add a Status column ({'|'.join(allowed)})")]
    out = []
    scope["checked"][title] = 0
    for row in table[1:]:
        name = row[0] if row else "?"
        if scope["ship"] is not None:
            ships = ship_names(table[0], row)
            unknown = sorted(ships - scope["known"])
            if unknown:
                out.append(blocker(title.lower(), f"{key} `{name}` names unknown ship `{', '.join(unknown)}`",
                                   f"use a ship name from: {', '.join(sorted(scope['known']))}"))
            elif ships and scope["ship"].lower() not in ships:
                scope["skipped"].append({"table": title, "row": name, "ship": ", ".join(sorted(ships))})
                continue
        scope["checked"][title] += 1
        value = row[status].lower() if status < len(row) else ""
        if title == "Gate walk" and value.partition(":")[0].strip() in ("fail", "run-only"):
            out += check_gate(name, value, scope)
        elif value not in allowed:
            out.append(blocker(title.lower(), f"{key} `{name}` has status `{value or 'empty'}`",
                               f"set its status to one of {'|'.join(allowed)}"))
        elif value == bad:
            nxt = {"unknown": f"walk the guard at `{name}` (read it or run the scenario to it) and record what it shows",
                   "conflict": f"reconcile `{name}` against its pair in the spec, then mark it ok",
                   "missing": f"provision `{name}` (flag, fixture or credential) and mark it present"}[bad]
            out.append(blocker(title.lower(), f"{key} `{name}` is `{bad}`", nxt))
    if len(table) == 1:
        out.append(blocker(title.lower(), f"`### {title}` has a header and no rows", f"fill the `### {title}` table"))
    elif not none_ok and not scope["checked"][title]:
        out.append(blocker(title.lower(), f"`### {title}` has no row for ship `{scope['ship']}`: nothing was checked",
                           f"add the guard sites on this ship's path to `### {title}`"))
    elif title == "Gate walk" and len(scope["runOnly"]) == scope["checked"][title]:
        out.append(blocker("gate walk", "every row is run-only: nothing was proven before the run",
                           "prove at least the first gate on the path with a read-only probe"))
    return out


def check_order(body):
    value = field(body, "Order")
    if not value or not ORDER_RE.search(value):
        return [blocker("order", "no `Order:` line putting the end-to-end path first",
                        "add `Order: the end-to-end path (walking skeleton) is built first`")]
    return []


def check(text, root, scope):
    body = readiness_section(text)
    if body is None:
        return [blocker("section", "no `## Build readiness` section in the spec or its .review.md",
                        "add `## Build readiness` (format: reference.md#build-readiness-the-executable-implementation-review)")]
    out = check_acceptance(body, root) + check_last_run(body, scope["done"])
    for args in TABLES:
        out += check_table(body, *args, scope)
    return out + check_order(body)


def report(text, spec_text, root, ship=None, done=False):
    """The blockers, with the receipt of what was checked, skipped and left for the build or the run."""
    body = readiness_section(text) or ""
    known = known_ships(spec_text, body)
    scope = {"ship": None if ship is None else ship.strip(), "done": done, "known": known, "stages": run_stages(body),
             "builders": builders(spec_text, known), "checked": {}, "skipped": [], "runOnly": [], "toBuild": []}
    if ship is None or scope["ship"].lower() in known:
        blockers = check(text, root, scope)
    else:
        blockers = [blocker("ship", f"unknown ship `{ship}`",
                            f"pass one of: {', '.join(sorted(known))}" if known else
                            "name the ships in the spec's `## Ships` table or a Ship column, or drop --ship")]
    return {**{k: scope[k] for k in ("ship", "done", "checked", "skipped", "runOnly", "toBuild")}, "blockers": blockers}


def default_root(spec):
    try:
        top = subprocess.run(["git", "-C", str(spec.parent), "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, check=True).stdout.strip()
        return Path(top)
    except (OSError, subprocess.CalledProcessError):
        return spec.parent


def source_text(spec):
    text = spec.read_text()
    if readiness_section(text) is None:
        review = spec.with_name(spec.name[:-3] + ".review.md" if spec.name.endswith(".md") else spec.name + ".review.md")
        if review.is_file():
            return review.read_text()
    return text


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("spec")
    ap.add_argument("--root")
    ap.add_argument("--ship")
    ap.add_argument("--done", action="store_true", help="is the ship finished, rather than ready to build")
    a = ap.parse_args(argv)
    spec = Path(a.spec).resolve()
    if not spec.is_file():
        print(json.dumps({"blockers": [blocker("spec", f"{spec} is not a file", "pass the spec path")]}, indent=2))
        return 1
    root = Path(a.root).resolve() if a.root else default_root(spec)
    result = report(source_text(spec), spec.read_text(), root, a.ship, a.done)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 1 if result["blockers"] else 0


if __name__ == "__main__":
    sys.exit(main())
