#!/usr/bin/env python3
"""spec-review run-dir helper: the deterministic half of the Workflow pipeline.

A Workflow script has no filesystem access and no shell, so every file-shaped job (fill a prompt
template, validate an envelope, check the report) is a subcommand here, run by the MAIN loop with the
Bash tool between Workflow stages. No LLM agent exists just to run a command. Static lane data
(agent type, id prefix, question tags, prompt file) is read from lanes.json (plus the
optional per-repo override), resolved once by `plan` into <run>/manifest.json -- the one manifest.

Run-dir contract (all paths under <run>):
  inputs/      context.md gates.json root.txt learnings.txt prefilter.md
               session-decisions.raw.json (best effort)
  dossier.md questions.json decisions.json   written ONCE by the miners
  prompts/     FILLED prompt copies -- lanes read these, never prompts/<x>.md
  lanes/       <lane>.md          full findings, written by the lane
  envelopes/   <lane>.json        {lane, answered_questions, findings[]}
  falsifiers/  <id>.md <id>.json
  review-report.md

Every subcommand prints ONE JSON object on stdout; exit 1 means the stage must
fail (the JSON carries `errors`).
"""
import argparse
import copy
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
LANES_JSON = SKILL_DIR / "lanes.json"
OVERRIDE_REL = ".claude/spec-review.lanes.json"
RETUNABLE = ("model", "profiles")
LANE_KEYS = {"label", "agentType", "model", "prompt", "brief", "profiles", "gate", "idPrefix", "tags", "floor", "keepFrom", "fallback",
             "cynapOnly", "severities", "researchHandoffs", "reportEveryFinding"}
FRONTIER_LANE = "frontier-judge"
ADVERSARIAL_LANE = "adversarial-reviewer"
PROMPTS_DIR = SKILL_DIR / "prompts"
# Depth order for `keepFrom` and the path floor; hotfix sits outside the ladder.
TIER_ORDER = ("light", "standard", "critical")

SEVERITIES = ("CRITICAL", "MAJOR", "MINOR", "ELEVATE", "CAUTION")
FALSIFIED = ("CRITICAL", "MAJOR")
# Per-tier falsifier scope (budget.falsifier): which severities get a falsifier verdict.
# "uncorroborated": every CRITICAL, plus each MAJOR unit that only ONE lane raised (a MAJOR a second
# lane also raised is corroborated and skips the falsifier). "all" is every CRITICAL/MAJOR.
FALSIFIER_MODES = {"all": FALSIFIED, "uncorroborated": FALSIFIED, "critical": ("CRITICAL",), "off": ()}
# An unfilled placeholder is any of: {{NAME}}, <FOCUS...>, <ALL_CAPS_NAME>.
PLACEHOLDER_RES = (
    re.compile(r"\{\{[^}\n]*\}\}"),
    re.compile(r"<FOCUS[^>\n]*>"),
    re.compile(r"<[A-Z][A-Z0-9_]{3,}>"),
)


class StageError(Exception):
    pass


# --------------------------------------------------------------------------
# manifest + templates
# --------------------------------------------------------------------------
def load_manifest(run=None):
    """The run's resolved manifest (written by `plan`), else the shipped default lanes.json."""
    if run and (Path(run) / "manifest.json").is_file():
        m = json.loads((Path(run) / "manifest.json").read_text(encoding="utf-8"))
        refuse_foreign(run, m)
        return m
    return json.loads(LANES_JSON.read_text(encoding="utf-8"))


def foreign_lanes(m):
    """Lanes of a run manifest or plan that carry keys this pipeline does not define: the run was planned by another version."""
    known = LANE_KEYS | {"fableWhy"}
    return [e.get("label", "?") for e in m.get("lanes", m.get("run", [])) if set(e) - known]


def refuse_foreign(run, m):
    names = foreign_lanes(m)
    if names:
        raise StageError(f"{run} was planned by a different lane format ({', '.join(names[:3])}...): its lane files and envelopes "
                         "cannot be checked by this pipeline. Start a fresh review of the spec, without --prior")


def validate_manifest(m, prompts_dir=PROMPTS_DIR):
    """One schema for the shipped manifest and the override-merged one."""
    errors = []
    profiles, gates = m.get("profiles", []), m.get("gates", [])
    labels = [e.get("label") for e in m.get("lanes", [])]
    if len(labels) != len(set(labels)):
        errors.append("duplicate lane labels")
    prefixes = [e.get("idPrefix") for e in m.get("lanes", [])]
    for e in m.get("lanes", []):
        who = e.get("label", "?")
        if set(e) - LANE_KEYS:
            errors.append(f"{who}: unknown lane key(s) {sorted(set(e) - LANE_KEYS)}")
        if "security" in e.get("tags", []) and e.get("model") != "opus":
            errors.append(f"{who}: security work runs on opus, not {e.get('model')}")
        if not e.get("agentType") or not e.get("idPrefix"):
            errors.append(f"{who}: agentType and idPrefix are required")
        if not set(e.get("profiles", [])) <= set(profiles):
            errors.append(f"{who}: profiles must be a subset of {profiles}")
        if not isinstance(e.get("gate"), (str, list, type(None))) or set(lane_gates(e)) - set(gates):
            errors.append(f"{who}: unknown gate {e.get('gate')}")
        if e.get("keepFrom") is not None and e["keepFrom"] not in TIER_ORDER:
            errors.append(f"{who}: keepFrom must be one of {list(TIER_ORDER)}")
        if e.get("prompt"):
            if not (Path(prompts_dir) / e["prompt"]).is_file():
                errors.append(f"{who}: prompt file {e['prompt']} not found")
        elif not e.get("brief"):
            errors.append(f"{who}: needs a prompt file or an inline brief")
    if len(prefixes) != len(set(prefixes)):
        errors.append("duplicate idPrefix")
    for name, t in m.get("tiers", {}).items():
        if t.get("profile") not in profiles:
            errors.append(f"tier {name}: profile {t.get('profile')} is not declared")
        b = t.get("budget", {})
        if b.get("falsifier") not in FALSIFIER_MODES:
            errors.append(f"tier {name}: budget.falsifier must be one of {sorted(FALSIFIER_MODES)}")
        for k in ("maxLanes", "tokenCeiling"):
            if not isinstance(b.get(k), int) or b[k] < 0:
                errors.append(f"tier {name}: budget.{k} must be a non-negative integer")
    for e in (x for x in m.get("lanes", []) if x.get("floor")):
        missing = [p for p in profiles if p != "hotfix" and p not in e.get("profiles", [])]
        if missing:
            errors.append(f"{e['label']}: floor lane must run in every profile but hotfix (missing {missing})")
    for e in (x for x in m.get("lanes", []) if x.get("keepFrom") in TIER_ORDER):
        need = [m["tiers"][t]["profile"] for t in kept_tiers(e) if t in m.get("tiers", {})]
        missing = [p for p in need if p not in e.get("profiles", [])]
        if missing:
            errors.append(f"{e['label']}: keepFrom {e['keepFrom']} lane must run in profile(s) {missing}")
    for pf in m.get("pathFloors", []):
        try:
            re.compile(pf["pattern"])
        except (KeyError, TypeError, re.error) as ex:
            errors.append(f"pathFloors {pf!r}: needs a class and a valid regex pattern ({ex})")
    return errors


def lane_gates(e):
    """A lane's domain gate(s): null, one gate name, or a list (any one fired runs the lane)."""
    g = e.get("gate")
    return [g] if isinstance(g, str) else list(g or [])


def fired_gate(e, gates):
    """The first of the lane's gates that fired, else None."""
    return next((g for g in lane_gates(e) if (gates.get(g) or {}).get("run")), None)


def kept_tiers(e):
    """Tiers where a `keepFrom` lane is non-droppable: keepFrom and every tier above it."""
    k = e.get("keepFrom")
    return TIER_ORDER[TIER_ORDER.index(k):] if k in TIER_ORDER else ()


def merge_override(base, ov):
    """Apply <root>/.claude/spec-review.lanes.json over the default: add / disable / retune lanes,
    budget dials per tier. Returns (manifest, errors)."""
    m, errors = copy.deepcopy(base), []
    if not isinstance(ov, dict) or set(ov) - {"lanes", "tiers"}:
        return m, ["override must be an object with only 'lanes' and 'tiers'"]
    lanes, by = ov.get("lanes", {}), {e["label"]: e for e in m["lanes"]}
    if set(lanes) - {"add", "disable", "retune"}:
        errors.append("override.lanes accepts only add, disable, retune")
    for label in lanes.get("disable", []):
        e = by.get(label)
        if not e:
            errors.append(f"disable: unknown lane {label}")
        elif e.get("floor") or e.get("gate") or e.get("keepFrom"):
            errors.append(f"disable: {label} is non-droppable (floor, domain-gate or keepFrom lane)")
    m["lanes"] = [e for e in m["lanes"] if e["label"] not in lanes.get("disable", [])]
    for label, changes in lanes.get("retune", {}).items():
        e = by.get(label)
        if not e or label in lanes.get("disable", []):
            errors.append(f"retune: unknown or disabled lane {label}")
        elif set(changes) - set(RETUNABLE):
            errors.append(f"retune {label}: only {list(RETUNABLE)} may change")
        else:
            e.update(changes)
    for e in lanes.get("add", []):
        if e.get("label") in by:
            errors.append(f"add: lane {e.get('label')} already exists (use retune)")
        elif e.get("prompt") or e.get("floor"):
            errors.append(f"add {e.get('label')}: only non-floor lanes with an inline brief may be added")
        else:
            m["lanes"].append(e)
            by[e["label"]] = e
    for name, t in ov.get("tiers", {}).items():
        if name not in m["tiers"] or set(t) - {"budget"}:
            errors.append(f"tiers.{name}: unknown tier or non-budget key")
        else:
            m["tiers"][name]["budget"].update(t["budget"])
    return m, errors


def all_entries(manifest):
    return list(manifest["lanes"]) + list(manifest["support"])


INVESTIGATOR = "spec-drift-investigator"


def base_label(label):
    """spec-drift-investigator-DRIFT-1 -> spec-drift-investigator."""
    return INVESTIGATOR if label.startswith(INVESTIGATOR + "-") else label


def expand_labels(run, labels):
    """Add the second-wave drift investigators that actually wrote an envelope."""
    extra = sorted(p.stem for p in (Path(run) / "envelopes").glob(INVESTIGATOR + "-*.json"))
    return list(labels) + [x for x in extra if x not in labels]


def entry_by_label(manifest, label):
    label = base_label(label)
    for e in all_entries(manifest):
        if e["label"] == label:
            return e
    raise StageError(f"unknown lane label: {label}")


def extract_body(template_text):
    """Body of the first fenced `prompt: |` block, dedented two spaces."""
    lines = template_text.splitlines()
    start = next((i for i, l in enumerate(lines) if l.strip() == "prompt: |"), None)
    if start is None:
        raise StageError("template has no `prompt: |` block")
    body = []
    for l in lines[start + 1:]:
        if l == "```":
            break
        body.append(l[2:] if l.startswith("  ") else l)
    return "\n".join(body).strip("\n")


def find_placeholders(text):
    found = []
    for rx in PLACEHOLDER_RES:
        found.extend(rx.findall(text))
    return found


def fill(body, values):
    out = body
    for key, val in values.items():
        out = out.replace("{{" + key + "}}", val)
    return out


def role_line(template_text, label):
    first = template_text.splitlines()[0] if template_text else ""
    if first.strip() != f"ROLE: {label}":
        raise StageError(f"template for {label} must start with 'ROLE: {label}' (got {first!r})")


# --------------------------------------------------------------------------
# small io helpers
# --------------------------------------------------------------------------
def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write(path, text):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def emit(obj, ok=True):
    print(json.dumps(obj, separators=(",", ":")))
    return 0 if ok else 1


def run_cmd(cmd, cwd=None, timeout=60):
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, "", str(e)


def csv(value):
    return [x for x in (value or "").split(",") if x]


def lane_file(run, label):
    return Path(run) / "lanes" / f"{label}.md"


# --------------------------------------------------------------------------
# run contract appended to every filled lane prompt
# --------------------------------------------------------------------------
def learnings_paths(skill_dir=SKILL_DIR, home=None):
    home = Path(home or os.path.expanduser("~"))
    out = []
    committed = Path(skill_dir) / "LEARNINGS.md"
    if committed.is_file():
        out.append(str(committed))
    overlay = home / ".claude" / "skills-overlay" / "spec-review" / "LEARNINGS.md"
    if overlay.is_file():
        out.append(str(overlay))
    return out


# Findings cap per lane at a tier, overriding a brief's minimum row count. Measured on a light run
# (spec-review-state-page-v2): the edge-case miner wrote 53 rows against an 18-row floor, a 27k-char
# lane file it emitted three times, and the synthesis writer read it all back.
LANE_FINDING_CAP = {"light": 12}


def lane_cost_rules(run):
    """The cost block every review lane gets: each turn re-reads the whole context, so a lane's spend is
    turns x context. Light adds a findings cap."""
    plan = read_json(Path(run) / "plan.json")
    tier = plan.get("tier") if isinstance(plan, dict) else None
    cap = LANE_FINDING_CAP.get(tier)
    lines = ["- Cost (every turn re-reads your whole context, so spend is turns x context):",
             "  read source files by line range (offset/limit) around the lines a finding cites, never a whole file over 300 lines;",
             "  put independent reads in ONE turn; run a live command (gh, a renderer, a script) only when a finding needs a value no file gives.",
             "  Write each deliverable file ONCE. If a Write is denied or times out, retry it once with Write; never re-emit the file through a Bash heredoc."]
    if cap:
        lines.append(f"- Tier {tier} findings cap: at most {cap} findings in your file, CRITICAL and MAJOR first, MINOR only if room is left."
                     " This overrides any minimum row count above; skip N/A rows.")
    return "\n".join(lines)


def run_contract(run, entry, questions, label=None, ids_note=None):
    cost = lane_cost_rules(run)
    run = str(run)
    qlines = "\n".join(f"  - {q['id']} [{q.get('lane', '')}]: {q['text']}" for q in questions) or "  (none assigned)"
    prefix = entry.get("idPrefix", "F")
    label = label or entry["label"]
    ids_note = ids_note or (f"Use the ids your format defines (EC-N, Sec-N, Obs-N, LE-N, DRIFT-N); otherwise {prefix}-1, {prefix}-2, ... in file order.")
    severities = entry.get("severities", "CRITICAL|MAJOR|MINOR")
    handoffs = (', "research_handoffs": [{"id": "' + prefix + '-H1", "question": "<one narrow question for the investigation lane>"}]'
                if entry.get("researchHandoffs") else "")
    return f"""

## Run contract (added by the pipeline script -- binding, overrides any conflicting instruction above)

- Run dir: {run}
- Shared inputs, mined once, READ-ONLY (never edit): {run}/dossier.md (ground-truth dossier),
  {run}/decisions.json (design decisions, if the file exists), {run}/inputs/context.md (the "why" block),
  {run}/inputs/prefilter.md (merge-base pin + open PRs). Read the dossier before you start; it replaces any
  "dossier content" placeholder above.
- Assigned review questions -- answer EVERY one, citing its Q-id in your findings file:
{qlines}
- Independence: you read no other lane's output. You are a leaf agent -- spawn no sub-agents or Workflows.
{cost}
- Delivery:
  1. Write your COMPLETE output, in the format your brief above specifies, to {run}/lanes/{label}.md.
  2. Write {run}/envelopes/{label}.json: {{"lane": "{label}", "verdict": "<one word or ''>",
     "answered_questions": ["Q1", ...], "findings": [{{"id": "...", "severity": "{severities}", "title": "<one line>", "cites": ["<path:line>", ...]}}]{handoffs}}}.
     One entry per finding in your file -- including every CRITICAL and MAJOR. {ids_note}
  3. Your final reply is that same envelope via StructuredOutput (ids, severities, one-line titles; no finding bodies).
"""


# --------------------------------------------------------------------------
# questions
# --------------------------------------------------------------------------
def lane_values(run, spec, root):
    """Placeholder values every lane brief may use."""
    return {
        "SPEC_PATH": spec, "PROJECT_ROOT": root,
        "ARCH_LENS_PATH": str(SKILL_DIR.parent / "improve-codebase-architecture" / "SKILL.md"),
        "LEARNINGS_LIST": f"{run}/inputs/learnings.txt",
        "DOSSIER_CONTENT": f"(shared file -- read {run}/dossier.md in full; design decisions in {run}/decisions.json if present)",
        "CONTEXT_BLOCK": (Path(run) / "inputs" / "context.md").read_text(encoding="utf-8").strip(),
        "GOAL": f"see the Goal line of {run}/inputs/context.md", "TRIGGER": f"see the Trigger line of {run}/inputs/context.md",
        "TARGET_OUTCOME": f"see the Target outcome line of {run}/inputs/context.md",
        "OUT_OF_SCOPE": f"see the Scope boundaries line of {run}/inputs/context.md",
    }


def load_questions(run):
    qs = read_json(Path(run) / "questions.json")
    if not isinstance(qs, list) or not qs:
        raise StageError("questions.json missing, unparsable or empty")
    seen = set()
    for q in qs:
        if not isinstance(q, dict) or not q.get("id") or not q.get("text"):
            raise StageError(f"malformed question entry: {q!r}")
        if q["id"] in seen:
            raise StageError(f"duplicate question id {q['id']}")
        seen.add(q["id"])
    return qs


def assign_questions(questions, lane_entries):
    """{label: [question]} -- a question goes to every running lane whose tags
    include its tag; with none, to every running fallback lane."""
    out = {e["label"]: [] for e in lane_entries}
    fallbacks = [e for e in lane_entries if e.get("fallback")]
    for q in questions:
        owners = [e for e in lane_entries if q.get("lane") in e.get("tags", [])] or fallbacks
        if not owners:
            raise StageError(f"question {q['id']} [{q.get('lane')}] has no owning or fallback lane in the run set")
        for e in owners:
            out[e["label"]].append(q)
    return out


# --------------------------------------------------------------------------
# subcommands
# --------------------------------------------------------------------------
DOSSIER_QUESTION_TAGS = ("completeness", "codebase", "architecture", "provider-fit", "edge-case", "security",
                         "observability", "drift", "live-evidence", "adversarial", "system1")
DECISION_KEYS = ("decisions", "rejected_alternatives", "corrections", "scope_boundaries", "open_concerns", "requirements", "gaps")
MIN_DOSSIER = 1500


def questions_error(qs):
    if not isinstance(qs, list) or not 8 <= len(qs) <= 15:
        return "questions.json must be a JSON array of 8-15 objects"
    seen = set()
    for q in qs:
        if not isinstance(q, dict) or not q.get("id") or not q.get("text") or q.get("lane") not in DOSSIER_QUESTION_TAGS:
            return f"malformed question {q!r}"
        if q["id"] in seen:
            return f"duplicate question id {q['id']}"
        seen.add(q["id"])
    return None


def miner_error(run, label):
    """Why a miner's files cannot feed the review lanes, else None. Graded by the files, never the miner's reply."""
    run = Path(run)
    if label == "design-decisions-extractor":
        obj = read_json(run / "decisions.json")
        ok = isinstance(obj, dict) and any(isinstance(obj.get(k), list) for k in DECISION_KEYS)
        return None if ok else "decisions.json is missing or has no decisions array"
    dossier = run / "dossier.md"
    if not dossier.is_file() or dossier.stat().st_size < MIN_DOSSIER:
        return f"dossier.md is missing or under {MIN_DOSSIER} bytes"
    return questions_error(read_json(run / "questions.json"))


def cmd_init(a):
    run = Path(a.run)
    errors = []
    for d in ("lanes", "prompts", "envelopes", "falsifiers", "inputs"):
        (run / d).mkdir(parents=True, exist_ok=True)
    ctx = run / "inputs" / "context.md"
    if not ctx.is_file() or not ctx.read_text(encoding="utf-8").strip():
        errors.append("inputs/context.md missing or empty")
    gates = read_json(run / "inputs" / "gates.json")
    if not isinstance(gates, dict):
        plan_gates = (read_json(run / "plan.json") or {}).get("gates")
        if isinstance(plan_gates, dict):
            gates = plan_gates
            write(run / "inputs" / "gates.json", json.dumps(gates))
        else:
            errors.append("inputs/gates.json missing and no plan.json to take the gates from")
    if errors:
        return emit({"ok": False, "errors": errors}, False)

    write(run / "inputs" / "root.txt", a.root)
    write(run / "inputs" / "sid.txt", a.sid or "")
    spec_abs = Path(a.spec) if os.path.isabs(a.spec) else Path(a.root) / a.spec
    write(run / "inputs" / "spec.snapshot.md", spec_abs.read_text(encoding="utf-8") if spec_abs.is_file() else "")
    learnings = learnings_paths(a.skill_dir)
    write(run / "inputs" / "learnings.txt", "\n".join(learnings))

    decisions_ok = False
    note = "skipped (no sid)"
    if a.sid:
        sessions = [Path(a.root) / ".claude/skills/claude-sessions/sessions.py",
                    Path(os.path.expanduser("~/.claude/skills/claude-sessions/sessions.py"))]
        script = next((p for p in sessions if p.is_file()), None)
        raw = run / "inputs" / "session-decisions.raw.json"
        if script is not None:
            rc, _, err = run_cmd(["python3", str(script), "extract-decisions", "--sid", a.sid, "--output", str(raw)], cwd=a.root, timeout=120)
            decisions_ok = rc == 0 and raw.is_file() and raw.stat().st_size > 2
            note = "ok" if decisions_ok else f"skipped (extract-decisions rc={rc}: {err[:120]})"
        else:
            note = "skipped (claude-sessions skill not found)"

    pre = ["# Mechanical pre-filter (script, inline, cheap)"]
    rc, out, err = run_cmd(["git", "-C", a.root, "fetch", "origin"], timeout=90)
    pre.append(f"- git fetch origin: {'ok' if rc == 0 else 'FAILED: ' + err[:120]}")
    rc, out, _ = run_cmd(["git", "-C", a.root, "merge-base", "origin/main", "HEAD"])
    pre.append(f"- merge-base origin/main HEAD: {out if rc == 0 else 'unavailable'}")
    rc, out, err = run_cmd(["gh", "pr", "list", "--state", "open", "--limit", "30", "--json", "number,title,headRefName"], cwd=a.root, timeout=60)
    pre.append(f"- open PRs (<=30): {out[:3000] if rc == 0 else 'unavailable: ' + err[:100]}")
    write(run / "inputs" / "prefilter.md", "\n".join(pre) + "\n")

    manifest = load_manifest(a.run)
    context = ctx.read_text(encoding="utf-8").strip()
    miners = ["context-dossier-miner"] + (["design-decisions-extractor"] if decisions_ok else [])
    for label in miners:
        e = entry_by_label(manifest, label)
        tpl = (PROMPTS_DIR / e["prompt"]).read_text(encoding="utf-8")
        role_line(tpl, label)
        values = {"SPEC_PATH": a.spec, "PROJECT_ROOT": a.root, "CONTEXT_BLOCK": context,
                  "DECISIONS_JSON_PATH": str(run / "inputs" / "session-decisions.raw.json"), "RUNTIME": a.runtime}
        body = fill(extract_body(tpl), values)
        if label == "context-dossier-miner":
            contract = f"""

## Run contract (added by the pipeline script -- binding)
- Also read {run}/inputs/prefilter.md (merge-base pin + open PRs) and treat it as resolved ground truth.
- Write your full dossier (the "Output format" section above, including its generated questions) to {run}/dossier.md.
- Write {run}/questions.json: a JSON array of 8-15 objects {{"id": "Q1", "lane": "<tag>", "text": "<question>"}}, where <tag> is exactly one of
  {", ".join(DOSSIER_QUESTION_TAGS)}.
- If the tracker cannot be reached, write "Tracker lineage: UNREACHABLE (<why>)" in the dossier; never guess a ticket body.
- Final reply: StructuredOutput with ok and the question count. You are a leaf agent -- spawn no sub-agents or Workflows.
"""
        else:
            contract = f"""

## Run contract (added by the pipeline script -- binding)
- Write your result to {run}/decisions.json as ONE JSON object with array-valued keys decisions, rejected_alternatives,
  corrections, scope_boundaries, open_concerns, requirements, gaps; each item {{"text": "...", "evidence": "..."}}.
  This replaces the markdown output format above; the content rules are unchanged.
- Final reply: StructuredOutput with ok. You are a leaf agent -- spawn no sub-agents or Workflows.
"""
        text = f"ROLE: {label}\n{body}{contract}"
        left = find_placeholders(text)
        if left:
            errors.append(f"{label}: unfilled placeholders {sorted(set(left))}")
        write(run / "prompts" / f"{label}.md", text)
    if errors:
        return emit({"ok": False, "errors": errors}, False)
    return emit({"ok": True, "decisions": decisions_ok, "decisionsNote": note, "miners": miners, "learnings": learnings})


def delta_block(run, label):
    """On a delta re-review, inputs/delta.md names the changed spec sections; each re-run lane's brief gets it."""
    p = Path(run) / "inputs" / "delta.md"
    if not p.is_file():
        return ""
    extra = Path(run) / "inputs" / "delta-lanes" / f"{label}.md"
    own = extra.read_text(encoding="utf-8") if extra.is_file() else ""
    return "\n" + p.read_text(encoding="utf-8").rstrip() + "\n" + (own.rstrip() + "\n" if own else "")


def cmd_lanes(a):
    run = Path(a.run)
    manifest = load_manifest(a.run)
    errors = []
    try:
        dossier = run / "dossier.md"
        if not dossier.is_file() or dossier.stat().st_size < 200:
            raise StageError("dossier.md missing or under 200 bytes -- the miner did not deliver")
        questions = load_questions(run)
        labels = csv(a.lanes)
        entries = [entry_by_label(manifest, l) for l in labels]
        assign_path = run / "assignments.json"
        assignments = read_json(assign_path, {}) if assign_path.is_file() else {}
        if (read_json(run / "state.json") or {}).get("prior"):
            assignments.update({e["label"]: [] for e in entries})
        else:
            fresh = assign_questions(questions, entries)
            assignments.update({k: [q["id"] for q in v] for k, v in fresh.items()})
        write(assign_path, json.dumps(assignments, indent=1))
        by_id = {q["id"]: q for q in questions}
        root = (run / "inputs" / "root.txt").read_text(encoding="utf-8").strip()
        spec = a.spec
        for e in entries:
            label = e["label"]
            qs = [by_id[i] for i in assignments.get(label, []) if i in by_id]
            if e.get("prompt"):
                tpl = (PROMPTS_DIR / e["prompt"]).read_text(encoding="utf-8")
                role_line(tpl, label)
                body = fill(extract_body(tpl), lane_values(run, spec, root))
            else:
                body = (e["brief"].replace("{{SPEC_PATH}}", spec).replace("{{PROJECT_ROOT}}", root)
                        .replace("{{ADR_MODE}}", ADR_GATE_MODE if adr_gate_fired(run) else ADR_ADVISORY_MODE))
            text = f"ROLE: {label}\n{body}" + run_contract(run, e, qs) + delta_block(run, label)
            left = find_placeholders(text)
            if left:
                errors.append(f"{label}: unfilled placeholders {sorted(set(left))}")
            write(run / "prompts" / f"{label}.md", text)
    except StageError as e:
        errors.append(str(e))
        return emit({"ok": False, "errors": errors}, False)
    if errors:
        return emit({"ok": False, "errors": errors}, False)
    return emit({"ok": True, "lanes": labels,
                 "assignments": {k: v for k, v in assignments.items() if k in labels}})


def cmd_drift_briefs(a):
    run = Path(a.run)
    manifest = load_manifest(a.run)
    scout = read_json(run / "envelopes" / "spec-drift-scout.json", {})
    items = scout.get("drift_investigations") or []
    if not items:
        return emit({"ok": True, "briefs": [], "dropped": 0})
    e = entry_by_label(manifest, INVESTIGATOR)
    tpl = (PROMPTS_DIR / e["prompt"]).read_text(encoding="utf-8")
    role_line(tpl, INVESTIGATOR)
    body = extract_body(tpl)
    root = (run / "inputs" / "root.txt").read_text(encoding="utf-8").strip()
    briefs, errors = [], []
    for it in items[:5]:
        did = str(it.get("drift_id", "")).strip()
        if not did:
            errors.append(f"drift_investigations entry without drift_id: {it!r}")
            continue
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", did)
        label = f"{INVESTIGATOR}-{safe}"
        scout_file = run / "lanes" / "spec-drift-scout.md"
        values = {"SPEC_PATH": a.spec, "PROJECT_ROOT": root, "DRIFT_ID": did,
                  "SCOUT_FINDING": f"the {did} row in {scout_file} (read that row only)",
                  "TARGETED_PATHS": f"the paths/worktrees/specs named in the {did} row of {scout_file}",
                  "NARROW_QUESTION": str(it.get("narrow_question") or f"resolve {did} as the scout's row asks")}
        note = f"Use ids DI-1, DI-2, ... in file order (the scout already owns the {did} id)."
        text = f"ROLE: {INVESTIGATOR}\n" + fill(body, values) + run_contract(run, e, [], label=label, ids_note=note)
        left = find_placeholders(text)
        if left:
            errors.append(f"{label}: unfilled placeholders {sorted(set(left))}")
        write(run / "prompts" / f"{label}.md", text)
        briefs.append(label)
    if errors:
        return emit({"ok": False, "errors": errors}, False)
    return emit({"ok": True, "briefs": briefs, "dropped": max(0, len(items) - 5)})


def envelope_error(env):
    if not isinstance(env, dict):
        return "missing or unparsable"
    if not isinstance(env.get("answered_questions"), list) or not isinstance(env.get("findings"), list):
        return "answered_questions/findings missing"
    for f in env["findings"]:
        if not isinstance(f, dict) or not f.get("id") or f.get("severity") not in SEVERITIES or not f.get("title"):
            return f"malformed finding {f!r}"
    return None


def read_envelope(run, label):
    env = read_json(Path(run) / "envelopes" / f"{label}.json")
    err = envelope_error(env)
    return (None, err) if err else (env, None)


def cmd_check_envelopes(a):
    run = Path(a.run)
    assignments = read_json(run / "assignments.json", {})
    missing, invalid, unanswered, ids = [], [], {}, {}
    findings = {}
    for label in expand_labels(run, csv(a.lanes)):
        env, err = read_envelope(run, label)
        if env is None:
            (missing if err.startswith("missing or") else invalid).append(f"{label}: {err}")
            continue
        for f in env["findings"]:
            if f["id"] in ids:
                invalid.append(f"{label}: finding id {f['id']} already used by {ids[f['id']]}")
            ids[f["id"]] = label
        findings[label] = [{"id": f["id"], "severity": f["severity"]} for f in env["findings"]]
        gap = [q for q in assignments.get(label, []) if q not in env["answered_questions"]]
        if gap:
            unanswered[label] = gap
    ok = not (invalid or unanswered)
    return emit({"ok": ok, "missing": missing, "invalid": invalid, "unanswered": unanswered,
                 "errors": invalid + [f"{k}: unanswered {v}" for k, v in unanswered.items()],
                 "criticalMajor": {l: [f["id"] for f in fs if f["severity"] in FALSIFIED] for l, fs in findings.items()}}, ok)


def falsifier_severities(run):
    """Severities the run's tier sends to the falsifier wave (plan.json budget.falsifier)."""
    plan = read_json(Path(run) / "plan.json")
    return FALSIFIER_MODES[plan["budget"]["falsifier"]] if isinstance(plan, dict) else FALSIFIED


def all_critical_major(run, labels, scoped=False):
    """Every CRITICAL/MAJOR envelope finding; scoped=True keeps only the tier's falsifier scope, without the
    findings an earlier round already judged (a carried envelope, or one carried finding in a re-run envelope)."""
    severities = falsifier_severities(run) if scoped else FALSIFIED
    out = []
    for label in labels:
        env, _ = read_envelope(run, label)
        if env and not (scoped and env.get("carried_from")):
            out += [{"lane": label, **f} for f in env["findings"] if f["severity"] in severities and not (scoped and f.get("carried_from"))]
    return out


SEV_RANK = {"CRITICAL": 2, "MAJOR": 1}


def finding_index(findings):
    """Compact id list handed to the finding-merger (ids, lanes, severities, titles)."""
    return [{"id": f["id"], "lane": f["lane"], "severity": f["severity"], "title": f["title"],
             **({"cites": f["cites"]} if f.get("cites") else {})} for f in findings]


def validate_merged(merged, findings):
    """Normalize the merger's clusters into F-1..F-N units. Every CRITICAL/MAJOR id must be a
    member of exactly one cluster; severity is the max of the members'. Returns (units, errors)."""
    want = {f["id"]: f for f in findings}
    if not isinstance(merged, list) or not merged:
        return [], ["merged.json must be a non-empty JSON list of clusters"]
    seen, units, errors = {}, [], []
    for n, c in enumerate(merged, 1):
        uid = f"F-{n}"
        members = c.get("members") if isinstance(c, dict) else None
        if not isinstance(members, list) or not members:
            errors.append(f"{uid}: members must be a non-empty list of envelope ids")
            continue
        valid = []
        for m in members:
            m = str(m)
            if m not in want:
                errors.append(f"{uid}: member {m} is not a CRITICAL/MAJOR envelope id")
            elif m in seen:
                errors.append(f"{uid}: member {m} is already in {seen[m]}")
            else:
                seen[m] = uid
                valid.append(m)
        if not valid:
            continue
        units.append({"id": uid,
                      "severity": max((want[m]["severity"] for m in valid), key=SEV_RANK.get),
                      "title": str(c.get("title") or want[valid[0]]["title"]),
                      "seam": str(c.get("seam") or ""),
                      "members": valid,
                      "lanes": sorted({want[m]["lane"] for m in valid}),
                      # null until the fixing step records whether the finding changed the spec (mark-applied)
                      "applied": None,
                      "cites": [str(x) for x in (c.get("cites") or [])]})
    missing = [i for i in want if i not in seen]
    if missing:
        errors.append(f"CRITICAL/MAJOR ids in no cluster: {missing}")
    return units, errors


def falsifier_mode(run):
    plan = read_json(Path(run) / "plan.json")
    return plan["budget"]["falsifier"] if isinstance(plan, dict) else "all"


def unit_falsify(unit, mode):
    """Does this merged unit get a falsifier verdict? uncorroborated: every CRITICAL, and each MAJOR
    unit only ONE lane raised; a MAJOR a second lane also raised is corroborated and skips it.
    critical: CRITICAL units only. off: none (the units still exist, so mark-applied can record them)."""
    if mode == "off":
        return False
    if mode == "critical":
        return unit["severity"] == "CRITICAL"
    if mode == "uncorroborated":
        return unit["severity"] == "CRITICAL" or len(unit.get("lanes") or []) < 2
    return True


def falsified_ids(run, labels):
    """Envelope ids that get a falsifier verdict: the mode's universe, narrowed (after the merge) to
    the members of units with falsify true."""
    universe = all_critical_major(run, labels, scoped=True)
    units = load_units(run)
    if units is None:
        return [f["id"] for f in universe]
    keep = {m for u in units if u.get("falsify", True) for m in u["members"]}
    return [f["id"] for f in universe if f["id"] in keep]


def load_units(run):
    data = read_json(Path(run) / "merged.json")
    return data.get("units") if isinstance(data, dict) else None


def plan_batches(units, max_batches=6):
    """Pack merged units into <= max_batches batches, keeping a seam together while it fits.
    CRITICAL units are placed first, so they lead every batch. Every unit lands in exactly one batch."""
    if max_batches < 1:
        raise StageError("max-batches must be >= 1")
    cap = -(-len(units) // max_batches) if units else 0
    batches = [{"ids": [], "seams": []} for _ in range(max_batches)]
    for u in sorted(units, key=lambda u: (-SEV_RANK.get(u.get("severity"), 0), u["seam"], u["id"])):
        home = next((b for b in batches if u["seam"] and u["seam"] in b["seams"] and len(b["ids"]) < max(2, cap * 3 // 2)), None)
        target = home or min(batches, key=lambda b: (len(b["ids"]), batches.index(b)))
        target["ids"].append(u["id"])
        if u["seam"] and u["seam"] not in target["seams"]:
            target["seams"].append(u["seam"])
    out = [b for b in batches if b["ids"]]
    flat = [i for b in out for i in b["ids"]]
    if sorted(flat) != sorted(u["id"] for u in units):
        raise StageError("batch plan does not cover every unit exactly once")
    return out


def cmd_merge_check(a):
    run = Path(a.run)
    # The merge covers EVERY CRITICAL/MAJOR id, whatever the tier's falsifier scope: the F-N units are
    # what the report names and what mark-applied records. Scoping it to the falsifier made a light
    # run (falsifier off) write zero units over real findings, so every mark-applied id was refused.
    # The tier decides only each unit's falsify flag (unit_falsify).
    findings = all_critical_major(run, expand_labels(run, csv(a.lanes)))
    if not findings:
        write(run / "merged.json", json.dumps({"units": []}))
        return emit({"ok": True, "totalIds": 0, "clusters": 0})
    raw = read_json(run / "merged.raw.json")
    if raw is None:
        # The index goes to a file, never stdout: a 60+ id one-line JSON gets mangled when relayed
        # through a relay model, which made the whole stage fail.
        idx = run / "merge-index.txt"
        write(idx, "\n".join(
            f"- {f['id']} [{f['lane']}, {f['severity']}] {f['title']}"
            + (f" (cites {', '.join(f['cites'])})" if f.get("cites") else "")
            for f in finding_index(findings)) + "\n")
        return emit({"ok": False, "errors": ["merged.raw.json missing"], "totalIds": len(findings), "indexPath": str(idx)}, False)
    units, errors = validate_merged(raw, findings)
    if errors:
        return emit({"ok": False, "errors": errors, "totalIds": len(findings)}, False)
    mode = falsifier_mode(run)
    fresh = {f["id"] for f in all_critical_major(run, expand_labels(run, csv(a.lanes)), scoped=True)}
    units = [{**u, "falsify": not fresh.isdisjoint(u["members"]) and unit_falsify(u, mode)} for u in units]
    write(run / "merged.json", json.dumps({"units": units}, indent=1))
    return emit({"ok": True, "totalIds": len(findings), "clusters": len(units)})


def unfalsified_units(units):
    """Units the admission's falsifier cap left with no verdict, CRITICAL first."""
    return sorted((u for u in units or [] if u.get("capSkipped")), key=lambda u: -SEV_RANK[u["severity"]])


def owed_unfalsified(run, labels):
    """Ids of units the tier's falsifier scope covers that no falsifier was planned for, with no recorded
    reason: the cap, or the spend stop (which never exempts a CRITICAL)."""
    mode = falsifier_mode(run)
    fresh = {f["id"] for f in all_critical_major(run, labels, scoped=True)}
    return [u["id"] for u in load_units(run) or []
            if not u.get("falsify", True) and unit_falsify(u, mode) and not fresh.isdisjoint(u["members"])
            and not u.get("capSkipped") and not (u.get("stopSkipped") and u["severity"] != "CRITICAL")]


def falsifier_line(run, dispatched, universe, refuted):
    """The text after '### Falsifier wave: ', with the aside that says why nothing was dispatched."""
    aside = " (falsifiers_max 0)" if unfalsified_units(load_units(run)) else " (0 owed)" if universe and not dispatched else ""
    return f"{dispatched} dispatched over {universe} CRITICAL/MAJOR{aside} — {refuted} REFUTED, {dispatched - refuted} SURVIVES."


def _one_line(title):
    """A unit title as it can sit in a report line or table cell."""
    return " ".join(str(title).replace("|", "/").split())


def unfalsified_line(u):
    return f"UNFALSIFIED [{u['severity']}] {u['id']} (merges {', '.join(u['members'])}): {_one_line(u['title'])}"


def is_words(u):
    """A merged unit holding only the legal lane's WORDS findings: owed work outside the must-fix cap."""
    return u["severity"] == "MAJOR" and u.get("lanes") == [LEGAL_LANE]


def unfalsified_obligation(u):
    return f"{'WORDS: ' if is_words(u) else ''}UNFALSIFIED: {_one_line(u['title'])}"


def unfalsified_errors(text, capped):
    """A unit with no falsifier verdict has exactly two shapes in the report: its status line, and
    `| ids | obligation | proof | owner | close-by |` rows under Carried obligations. Any other line naming
    one of its ids is refused, so no wording can present it as judged."""
    import validate_review_report as vrr

    has = lambda i, s: re.search(r"(?<![A-Za-z0-9-])" + re.escape(i) + r"(?![A-Za-z0-9])", s, re.I)
    cell = lambda c: c.strip().strip("*`").strip()
    carried = vrr.carried_block(text) or ""
    rows = [(l.strip(), [cell(c) for c in l.strip().strip("|").split("|")]) for l in carried.splitlines() if l.strip().startswith("|")]
    outside = [l.strip() for l in (text.replace(carried, "\n", 1) if carried else text).splitlines()]
    status = {unfalsified_line(u) for u in capped}
    noted = vrr.section_block(text, "Noted, not owed") or ""
    errors = []
    for u in capped:
        ids = (u["id"], *u["members"])
        if unfalsified_line(u) not in [l.removeprefix("- ") for l in outside]:
            errors.append(f"{u['id']} was never falsified (falsifiers_max): the report needs the line '{unfalsified_line(u)}'")
        for line in outside:
            if line.removeprefix("- ") not in status and any(has(i, line) for i in ids):
                errors.append(f"{u['id']} is UNFALSIFIED: only its status line and its Carried obligations row may name {', '.join(ids)}, not {line!r}")
        if unfalsified_line(u) in [l.strip().removeprefix("- ") for l in noted.splitlines()]:
            continue
        errors += [f"{i} is UNFALSIFIED and has no Carried obligations row" for i in ids if not any(has(i, r[0]) for _, r in rows)]
        want = cell(unfalsified_obligation(u))
        for line, row in rows:
            if any(has(i, line) for i in ids) and (len(row) < 2 or row[1] != want):
                errors.append(f"{u['id']} is UNFALSIFIED: its Carried obligations row must read '{want}' in the Obligation column")
    return list(dict.fromkeys(errors))


def cmd_falsify_plan(a):
    run = Path(a.run)
    a.lanes = ",".join(expand_labels(run, csv(a.lanes)))
    manifest = load_manifest(a.run)
    root = (run / "inputs" / "root.txt").read_text(encoding="utf-8").strip()
    e = entry_by_label(manifest, "finding-falsifier")
    tpl = (PROMPTS_DIR / e["prompt"]).read_text(encoding="utf-8")
    role_line(tpl, "finding-falsifier")
    body = extract_body(tpl)
    findings = all_critical_major(run, csv(a.lanes))
    units = load_units(run)
    if units is None:
        raise StageError("merged.json missing: run merge-check before falsify-plan")
    lane_of = {f["id"]: f["lane"] for f in findings}
    max_batches = int(a.max_batches or 6)
    cap = ((read_json(run / "plan.json") or {}).get("budget") or {}).get("falsifiersMax")
    if cap is not None:
        # A batch has no size limit, so a cap packs every unit into fewer batches. Only 0 leaves any out.
        max_batches = min(max_batches, cap)
        if cap == 0:
            units = [{**u, "falsify": False, "capSkipped": True} if u.get("falsify", True) or u.get("stopSkipped") else u for u in units]
            if not a.dry:
                write(run / "merged.json", json.dumps({"units": units}, indent=1))
    unfalsified = [u["id"] for u in unfalsified_units(units)]
    units = [u for u in units if u.get("falsify", True)]
    by_unit = {u["id"]: u for u in units}
    batches = plan_batches(units, max_batches) if units else []
    plan, errors = [], []
    for n, b in enumerate(batches, 1):
        items = []
        for uid in b["ids"]:
            u = by_unit[uid]
            where = "; ".join(f"{m} in {lane_file(run, lane_of[m])}" for m in u["members"])
            cites = f" cites: {', '.join(u['cites'])}." if u["cites"] else ""
            items.append(f"    - {uid} [{u['severity']}] {u['title']}  (merges {where}.{cites})")
        values = {"LANE": "several -- see the batch list", "SEVERITY": "per item below",
                  "FINDING_TEXT": f"a BATCH of {len(b['ids'])} merged findings, each judged separately:\n" + "\n".join(items),
                  "CITED_EVIDENCE": "as cited in each member finding inside its lane file",
                  "PROPOSED_FIX": "as proposed in each member finding inside its lane file",
                  "SPEC_PATH": a.spec, "PROJECT_ROOT": root}
        text = "ROLE: finding-falsifier\n" + fill(body, values) + f"""

## Run contract (added by the pipeline script -- binding)
- This is batch {n} of {len(batches)}: {len(b['ids'])} merged findings (F-N), grouped by seam. Each F-N merges one or more lane findings that describe the same defect. Try to defeat EACH F-N separately and give EACH its own verdict; never skip one.
- Read ONLY the member findings named above in their lane files, never another lane's output.
- Write your full reasoning to {run}/falsifiers/batch-{n}.md, and ONE file per F-N, {run}/falsifiers/<F-N>.json:
  {{"id": "<F-N>", "verdict": "REFUTED|SURVIVES|SURVIVES-BUT-FIX-REJECTED|NEEDS-LIVE-EVIDENCE", "evidence": "<one line>"}}.
- A unit's verdict applies to every member. When ONE member is wrong while the unit's defect stands (or the reverse), ALSO write {run}/falsifiers/<member id, any char outside A-Za-z0-9_.- replaced by _>.json with that member's own verdict; it overrides the unit for that member. Judge members separately whenever they make different claims.
- Final reply: {{"verdicts": [that object for every F-N in the batch, plus every member override]}} via StructuredOutput. You are a leaf agent -- spawn no sub-agents or Workflows.
"""
        left = find_placeholders(text)
        if left:
            errors.append(f"batch {n}: unfilled placeholders {sorted(set(left))}")
        path = run / "prompts" / f"falsifier-batch-{n}.md"
        if not a.dry:
            write(path, text)
        plan.append({"batch": n, "ids": b["ids"], "seams": b["seams"], "prompt": str(path)})
    if errors:
        return emit({"ok": False, "errors": errors}, False)
    return emit({"ok": True, "totalUnits": len(units), "totalIds": sum(len(u["members"]) for u in units), "plan": plan,
                 "unfalsified": unfalsified})


def falsifier_counts(run, expected_ids):
    """Verdict per original id, read from its merged unit's verdict file (F-N fans out to members)."""
    unit_of = {m: u["id"] for u in (load_units(run) or []) for m in u["members"]}
    safe = lambda x: re.sub(r"[^A-Za-z0-9_.-]", "_", x)
    verdicts = {}
    for i in expected_ids:
        # A member-level file overrides its unit's verdict, so one refutable member inside a
        # surviving unit is not masked by the fan-out.
        own = read_json(Path(run) / "falsifiers" / f"{safe(i)}.json") if i in unit_of else None
        v = own or read_json(Path(run) / "falsifiers" / f"{safe(unit_of.get(i, i))}.json")
        verdicts[i] = (v or {}).get("verdict", "MISSING")
    refuted = sum(1 for v in verdicts.values() if v == "REFUTED")
    return verdicts, refuted, unit_of


# Lanes whose verdict can stop the review: label -> reason.
LEGAL_LANE = "legal-auditor"
GATE_LANES = {"adr-auditor": "adr", LEGAL_LANE: "legal"}
ADR_GATE_MODE = "Mode: GATE (gate adrTouched fired: the spec changes a one-way-door ADR or numbered invariant)."
ADR_ADVISORY_MODE = ("Mode: ADVISORY (light profile; gate adrTouched did not fire). Never a HARD STOP and never CRITICAL: record "
                     "every ADR or invariant conflict as a MAJOR advisory for the report's Noted, not owed section, and set "
                     "founder_approval_needed false. If you find the spec does change a one-way-door ADR or numbered invariant, "
                     "say so as a MAJOR finding titled 'adrTouched should have fired' so the review is re-planned.")


def adr_gate_fired(run):
    """The adr-auditor hard-stop tripwire is tied to gate adrTouched (a one-way-door change). With no plan.json the
    lane runs as a gate (fail closed); in the light profile with the gate unfired it is advisory only."""
    plan = read_json(Path(run) / "plan.json") if (Path(run) / "plan.json").is_file() else None
    if not isinstance(plan, dict) or not isinstance(plan.get("gates"), dict):
        return True
    return bool((plan["gates"].get("adrTouched") or {}).get("run"))


def standing_harms(run):
    """The legal lane's HARM findings (CRITICAL, .claude/agents/legal-auditor.md) that no falsifier REFUTED."""
    env, _ = read_envelope(run, LEGAL_LANE)
    harms = [f for f in (env or {"findings": []})["findings"] if f["severity"] == "CRITICAL"]
    verdicts = falsifier_counts(run, [f["id"] for f in harms])[0]
    return [f for f in harms if verdicts[f["id"]] != "REFUTED"]


def hard_stop_reasons(run, planned, before_verdicts=False):
    """Why the review must stop. A planned gate lane with no usable envelope is a reason, never a silent pass.
    `legal` is an unrefuted HARM, so it is undecided (and unreported) before the falsifier verdicts exist."""
    reasons = []
    for label, reason in GATE_LANES.items():
        if label not in planned or (label == "adr-auditor" and not adr_gate_fired(run)):
            continue  # an advisory adr-auditor (light, adrTouched unfired) never stops the review
        env, _ = read_envelope(run, label)
        if env is None:
            reasons.append(f"{label}-envelope-missing")
            continue
        if label == LEGAL_LANE:
            stops = not before_verdicts and standing_harms(run)
        else:
            stops = env.get("founder_approval_needed") and not env.get("founder_approval_marker_present")
        if stops:
            reasons.append(reason)
        # A legal verdict that read no source checked nothing; only the no-register receipt may do that.
        if label == LEGAL_LANE and env.get("register_found") is not False and not env.get("sources_read"):
            reasons.append(f"{label}-read-no-sources")
    return reasons


def cmd_summary(a):
    run = Path(a.run)
    labels = expand_labels(run, csv(a.lanes))
    cm = all_critical_major(run, labels)
    verdicts, refuted, unit_of = falsifier_counts(run, falsified_ids(run, labels))
    raw = {"CRITICAL": 0, "MAJOR": 0, "MINOR": 0}
    surviving = {"CRITICAL": 0, "MAJOR": 0}
    for label in labels:
        env, _ = read_envelope(run, label)
        for f in (env or {"findings": []})["findings"]:
            if f["severity"] in raw:
                raw[f["severity"]] += 1
    for f in cm:
        if verdicts.get(f["id"]) != "REFUTED":
            surviving[f["severity"]] += 1
    reasons = hard_stop_reasons(run, set(csv(a.planned)) or set(labels), getattr(a, "before_verdicts", False))
    missing = sorted({unit_of.get(i, i) for i, v in verdicts.items() if v == "MISSING"})
    return emit({"ok": True, "raw": raw, "surviving": surviving, "falsifierDispatched": sum(1 for v in verdicts.values() if v != "MISSING"),
                 "refuted": refuted, "missingVerdicts": missing, "hardStop": bool(reasons), "hardStopReasons": reasons})


LEDGER_ENV = "SPEC_REVIEW_LEDGER"


def cmd_ledger(a):
    """Append one per-run falsifier row (B10) to a persistent jsonl, so verdict counts outlive /tmp.

    The path is always the caller's: `--path`, else $SPEC_REVIEW_LEDGER. This script never names
    a machine location itself, because it ships in a public repo. Re-running a finished run
    appends nothing (an identical row is skipped), so a retried Synthesize stage cannot double-count.
    """
    path = a.path or os.environ.get(LEDGER_ENV, "")
    if not path:
        return emit({"ok": False, "errors": [f"no ledger path: pass --path or set ${LEDGER_ENV}"]}, False)
    run = Path(a.run)
    labels = expand_labels(run, csv(a.lanes))
    verdicts, _, _ = falsifier_counts(run, falsified_ids(run, labels))
    tally = lambda word: sum(1 for v in verdicts.values() if v == word)
    row = {"date": datetime.date.today().isoformat(), "spec": a.spec or run.name,
           "dispatched": sum(1 for v in verdicts.values() if v != "MISSING"),
           "refuted": tally("REFUTED"), "survives": tally("SURVIVES"),
           "fix_rejected": tally("SURVIVES-BUT-FIX-REJECTED"), "needs_live": tally("NEEDS-LIVE-EVIDENCE")}
    line = json.dumps(row, separators=(",", ":"), sort_keys=True)
    target = Path(path).expanduser()
    existing = target.read_text(encoding="utf-8").splitlines() if target.is_file() else []
    if line not in existing:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    return emit({"ok": True, "row": row, "path": str(target), "appended": line not in existing})


def legal_report_errors(run, labels, text):
    """Every LEGAL finding (MINOR) is on the founder's list; every surviving WORDS finding (MAJOR) is owed work in
    Carried obligations; and only WORDS findings use the `WORDS:` rows that sit outside the must-fix cap."""
    import validate_review_report as vrr

    env = read_envelope(run, LEGAL_LANE)[0] if LEGAL_LANE in labels else None
    findings = (env or {"findings": []})["findings"]
    has = lambda i, s: re.search(r"(?<![A-Za-z0-9-])" + re.escape(i) + r"(?![A-Za-z0-9])", s)
    legal = vrr.section_block(text, vrr.LEGAL_TITLE) or ""
    rows = [" | ".join(r) for r in vrr.carried_rows(vrr.carried_block(text) or "")[1]]
    words = [f["id"] for f in findings if f["severity"] == "MAJOR"]
    verdicts = falsifier_counts(run, words)[0]
    errors = [f"LEGAL item {f['id']} is missing from '### {vrr.LEGAL_TITLE}'"
              for f in findings if f["severity"] == "MINOR" and not has(f["id"], legal)]
    errors += [f"WORDS finding {i} is owed work: it needs a '## Carried obligations' row whose Obligation starts 'WORDS:'"
               for i in words if verdicts[i] != "REFUTED" and not any(has(i, r) for r in rows)]
    allowed = {*words, *(u["id"] for u in load_units(run) or [] if is_words(u))}
    for r in vrr.carried_rows(vrr.carried_block(text) or "")[1]:
        if vrr.words_row(r) and (stray := sorted(set(vrr.row_ids(r)) - allowed)):
            errors.append(f"carried row '{r[0]}' is marked WORDS but {', '.join(stray)} is not a WORDS finding of the legal lane alone: "
                          "drop the 'WORDS:' mark, it counts toward the must-fix cap")
    return errors


def cmd_check_report(a):
    run = Path(a.run)
    sys.path.insert(0, str(SKILL_DIR / "scripts"))
    import validate_review_report as vrr

    report = run / "review-report.md"
    errors = []
    if not report.is_file():
        return emit({"ok": False, "errors": ["review-report.md missing"]}, False)
    text = report.read_text(encoding="utf-8")
    if len(text) < 500:
        errors.append("review-report.md is under 500 chars -- synthesis did not write the report")
    ok, failures, _ = vrr.validate(text)
    errors += [f"validator: {f}" for f in failures]
    labels = expand_labels(run, csv(a.lanes))
    cm = all_critical_major(run, labels)
    for f in cm:
        if not re.search(r"(?<![A-Za-z0-9-])" + re.escape(f["id"]) + r"(?![A-Za-z0-9])", text):
            errors.append(f"envelope {f['severity']} id {f['id']} (lane {f['lane']}) is missing from review-report.md")
    manifest = load_manifest(a.run)
    for label in labels:
        if not entry_by_label(manifest, label).get("reportEveryFinding"):
            continue
        env, _ = read_envelope(run, label)
        ids = [f["id"] for f in (env or {}).get("findings", [])] + [h.get("id") for h in (env or {}).get("research_handoffs", []) if isinstance(h, dict)]
        for i in ids:
            if i and not re.search(r"(?<![A-Za-z0-9-])" + re.escape(i) + r"(?![A-Za-z0-9])", text):
                errors.append(f"lane {label} reports every finding and hand-off: id {i} is missing from review-report.md")
    rnd = int((read_json(run / "state.json") or {}).get("round") or 1)
    if rnd >= 2 and not re.search(r"^#+\s*Review round:\s*" + str(rnd) + r"\b", text, re.M):
        errors.append(f"this is review round {rnd}: the header needs '### Review round: {rnd}' and the '### Spec delta:' line")
    leftovers = find_placeholders(text)
    if leftovers:
        errors.append(f"review-report.md has unfilled placeholders {sorted(set(leftovers))}")
    for label in csv(a.manifest):
        lines = [l for l in text.splitlines() if re.search(r"(?<![A-Za-z0-9-])" + re.escape(label) + r"(?![A-Za-z0-9-])", l)]
        if not lines:
            errors.append(f"lane manifest: {label} is not listed in review-report.md")
    for label in csv(a.skipped):
        if not any("SKIPPED (gate:" in l for l in text.splitlines() if label in l):
            errors.append(f"lane manifest: {label} must appear as 'SKIPPED (gate: <reason>)'")
    if rnd == 1 and read_envelope(run, FRONTIER_LANE)[0] is None:
        errors.append(f"{FRONTIER_LANE} produced no valid envelope")
    universe = all_critical_major(run, labels, scoped=True)
    verdicts, refuted, _ = falsifier_counts(run, falsified_ids(run, labels))
    n, m = len(verdicts), len(universe)
    line = f"{n} dispatched over {m} CRITICAL/MAJOR"
    if not re.search(re.escape(line) + r"[^\n]*?\b" + str(refuted) + r"\s+REFUTED,\s*" + str(n - refuted) + r"\s+SURVIVES", text, re.I):
        errors.append(f"falsifier line must read '{falsifier_line(run, n, m, refuted)}'")
    if "(0 owed)" in text and "(0 owed)" not in falsifier_line(run, n, m, refuted):
        errors.append("falsifier line declares (0 owed) but the run owed falsifier verdicts")
    owed = owed_unfalsified(run, labels)
    if owed:
        errors.append(f"falsifier owed but never planned for {', '.join(owed)} (scope {falsifier_mode(run)}): run falsify-prep again")
    capped = unfalsified_units(load_units(run))
    if "(falsifiers_max 0)" in text and (read_json(run / "plan.json") or {}).get("budget", {}).get("falsifiersMax") != 0:
        errors.append("falsifier line declares (falsifiers_max 0) but the run's plan has no such cap")
    errors += unfalsified_errors(text, capped)
    errors += legal_report_errors(run, labels, text)
    miss = [i for i, v in verdicts.items() if v == "MISSING"]
    if miss:
        errors.append(f"falsifier verdict files missing for {miss}")
    return emit({"ok": not errors, "errors": errors, "falsifierLine": falsifier_line(run, n, m, refuted)}, not errors)


# --------------------------------------------------------------------------
# plan: tier + gates + lanePlan -> the one resolved manifest and lane plan
# --------------------------------------------------------------------------
SLIM = ("label", "agentType", "model", "idPrefix", "reportEveryFinding", "gate", "profiles", "fableWhy", "floor", "tags", "keepFrom")

# 2026-11-29 (founder): "fable 5.2 on spec review and in general need a very good reason to activate".
# A Fable lane is never in a tier's default set: it runs only when lanePlan.add names it at tier
# critical with a reason of FABLE_WHY_MIN_LEN+ chars that says why Opus 5.6 (the frontier judge) is not
# enough. The reason rides the dispatch as its `Fable-why:` line, which the harness model gate
# (agent-prompt-normalizer.py, same length and Opus rule) requires on every Fable call.
FABLE_WHY_MIN_LEN = 80


def fable_add_errors(lanes, tier, add, why):
    errors = []
    for label in add:
        if lanes.get(label, {}).get("model") != "fable":
            continue
        reason = str(why.get(label) or "")
        if tier != "critical":
            errors.append(f"lanePlan: {label} (Fable) runs only at tier critical")
        if len(reason) < FABLE_WHY_MIN_LEN or "opus" not in reason.lower():
            errors.append(f"lanePlan: {label} (Fable) needs a very good reason: lanePlan.reasons.{label} must be "
                          f"{FABLE_WHY_MIN_LEN}+ chars and say why Opus 5.6 as the frontier judge cannot settle this spec")
    return errors


FLOOR_GATES = ("security", "cutover")
# D3 (founder 2026-12-20): `light` is the default tier. Only these gates or a frame.floorDomain floor a spec
# above `light`; any other fired gate adds its lane at `light`. adrTouched fires only when the spec changes an
# ADR on the repo's one-way-door list. legalSurface forces its lane at every tier and floors nothing.
LIGHT_FLOOR_GATES = FLOOR_GATES + ("adrTouched",)
# A floorDomain naming one of these floors the spec at `critical` (as before D3); any other floorDomain at `standard`.
CRITICAL_FLOOR_DOMAINS = re.compile(r"money|billing|credit|payment|ledger|tenan|org[-_ ]?scope|security|auth|credential|"
                                    r"personal[-_ ]?data|pii|erasure|privacy", re.I)

# A fired gate must quote what it matched: a path, file:line, backticked token or a snake_case/camelCase identifier.
GATE_EVIDENCE = re.compile(r"`[^`\s]+`|[\w.-]{2,}/[\w./-]{2,}|\b[\w-]+\.(?:tsx?|jsx?|mjs|py|sh|json|md|sql|ya?ml|tf)\b|\w:\d+\b|\b[a-z]+_[a-z0-9_]+\b|\b[a-z]+[A-Z]\w*\b")


def gate_evidence_errors(gates):
    return [f"gates.{g}.reason must quote the evidence that fired it (a path, file:line, `identifier` or snake_case/camelCase name); got: {v['reason']!r}"
            for g, v in gates.items() if v.get("run") and not GATE_EVIDENCE.search(v["reason"])]


def tier_rule_errors(m, tier, gates, scope, cynap):
    """Depth rules R2-R4: `critical` is for a spec in a cynap repo that touches a floor domain
    (security/money/tenancy/cutover/access/personal data/architecture). Everything else tops out at
    `standard`; a fired floor gate still adds its lane at any tier."""
    if tier != "critical":
        return []
    if scope.get("harnessOnly"):
        return ["tier critical refused (R2): a tooling/harness-only spec runs at standard; a fired gate still adds its lane"]
    floor = any(gates[g]["run"] for g in FLOOR_GATES if g in gates) or bool(scope.get("floorDomain"))
    if not floor:
        why = "R4" if cynap else "R3: not a cynap repo"
        return [f"tier critical refused ({why}): no security/money/tenancy/cutover floor domain (set frame.floorDomain, or fire a floor gate); use standard"]
    return []


def skip_reason(e, gates, profile, tier):
    names = lane_gates(e)
    if names:
        rs = [(gates[n].get("reason") or "").strip() for n in names]
        rs = [r for r in rs if r.lower() not in ("", "none", "n/a", "na")]
        return f"gate: {'/'.join(names)} not fired" + (f" ({'; '.join(rs)})" if rs else "")
    return f"gate: not in tier {tier} (profile {profile})"


SPEC_PATH_RE = re.compile(r"[\w.@-]+(?:/[\w.@-]+)+/?|\b[\w-]+\.(?:py|tsx?|jsx?|mjs|go|rs|sql|tf|ya?ml|json|sh)\b")


def spec_paths(text):
    """Every path-like token a spec names (URLs excluded)."""
    return sorted({p.strip("./") or p for p in SPEC_PATH_RE.findall(re.sub(r"https?://\S+", " ", text))})


def path_floor_errors(m, tier, paths, scope):
    """R5: a spec naming a floor-class path (lanes.json `pathFloors`) cannot run below critical unless
    frame.pathFloorReasons.<class> gives a reason that names one of the hit paths."""
    if tier not in ("standard", "light") or scope.get("harnessOnly"):
        return []
    hits = {}
    for pf in m.get("pathFloors", []):
        hit = [p for p in paths if re.search(pf["pattern"], p, re.I)]
        if hit:
            hits[pf["class"]] = hit
    waivers = scope.get("pathFloorReasons") or {}
    return [f"tier {tier} refused (R5): the spec names {pf_class} path(s) {hit[:5]}; run critical (set frame.floorDomain), "
            f"or set frame.pathFloorReasons.{pf_class} to a reason that names the path"
            for pf_class, hit in hits.items() if not any(p in str(waivers.get(pf_class, "")) for p in hit)]


def plan_lanes(m, tier, gates, lane_plan, scope=None):
    """The gate rule (a lane runs when its profile lists it OR its domain gate fired), then the
    LLM's lanePlan add/drop validated against the manifest. Returns (plan, errors)."""
    scope = scope or {}
    cynap = scope.get("repo", m["cynapRepos"][0]) in m["cynapRepos"]
    errors = []
    if tier not in m["tiers"]:
        return None, [f"lanePlan.tier must be one of {sorted(m['tiers'])}"]
    profile = m["tiers"][tier]["profile"]
    for g in m["gates"]:
        if not isinstance(gates.get(g), dict) or not isinstance(gates[g].get("run"), bool) or not gates[g].get("reason"):
            errors.append(f"gates.{g} must be {{run: boolean, reason: string}}")
    errors += gate_evidence_errors(gates) if not errors else []
    if errors:
        return None, errors
    errors += tier_rule_errors(m, tier, gates, scope, cynap)
    errors += path_floor_errors(m, tier, scope.get("specPaths") or [], scope)
    floor_gates = [g for g in LIGHT_FLOOR_GATES if g in m["gates"] and gates[g]["run"]]
    if tier == "light" and (floor_gates or scope.get("floorDomain")):
        why = f"gate(s) {floor_gates} fired" if floor_gates else f"floorDomain {scope['floorDomain']}"
        errors.append(f"tier light is below the floor: {why} (a one-way-door ADR, security, cutover or floor domain forces standard or critical)")
    add, drop, why = lane_plan.get("add", []), lane_plan.get("drop", []), lane_plan.get("reasons", {})
    lanes = {e["label"]: e for e in m["lanes"]}
    runtime_path = str(scope.get("runtimePath") or "").strip()
    for label in add + drop:
        if label not in lanes:
            errors.append(f"lanePlan: unknown lane label {label}")
        if not why.get(label):
            errors.append(f"lanePlan: {label} needs a reason in lanePlan.reasons")
    for label in why:
        if label not in lanes:
            errors.append(f"lanePlan.reasons: unknown lane label {label}")
    errors += fable_add_errors(lanes, tier, add, why)
    run, skipped, reasons = [], [], {}
    for e in lanes.values():
        g = fired_gate(e, gates)
        label = e["label"]
        census = tier == "light" and runtime_path and e.get("keepFrom")
        if e.get("cynapOnly") and not cynap:
            skipped.append({"label": label, "reason": f"gate: cynap-only lane, repo {scope.get('repo')} is not a cynap repo"})
        elif label in drop:
            if tier == "critical":
                errors.append(f"lanePlan: {label} cannot be dropped at tier critical (only add)")
            elif e.get("floor") or g:
                errors.append(f"lanePlan: {label} is non-droppable (floor lane or its gate fired)")
            elif tier in kept_tiers(e) or census:
                errors.append(f"lanePlan: {label} is non-droppable at tier {tier} (keepFrom {e['keepFrom']}; light keeps it when frame.runtimePath is set)")
            elif not (profile in e["profiles"] or label in add):
                errors.append(f"lanePlan: drop {label} is not in tier {tier}'s set")
            skipped.append({"label": label, "reason": f"gate: lanePlan drop: {why.get(label, '')}"})
        elif profile in e["profiles"] or g or label in add or census:
            run.append(e)
            reasons[label] = why.get(label) or (f"gate {g} fired: {gates[g]['reason']}" if g and profile not in e["profiles"]
                                                else f"runtime path touched: {runtime_path}" if census and profile not in e["profiles"]
                                                else f"tier {tier} default set")
        else:
            skipped.append({"label": label, "reason": skip_reason(e, gates, profile, tier)})
    if not errors and not any(e["label"] == FRONTIER_LANE for e in run):
        errors.append(f"{FRONTIER_LANE} is non-droppable in every tier")
    if errors:
        return None, errors
    budget = m["tiers"][tier]["budget"]
    over = [f"{len(run)} lanes planned over maxLanes {budget['maxLanes']}"] if len(run) > budget["maxLanes"] else []
    slim = lambda e: {k: e[k] for k in SLIM if k in e}
    run = [{**e, "fableWhy": reasons[e["label"]]} if e.get("model") == "fable" else e for e in run]
    return {"tier": tier, "profile": profile, "gates": gates, "budget": budget, "overBudget": over,
            "planned": len(run), "laneReasons": reasons,
            "run": [slim(e) for e in run], "skipped": skipped}, []


# ---------------------------------------------------------------------------
# admission ceiling (spec sessions-to-chips/specs/2026-11-30-spec-review-admission-check.md §5): only lowers,
# never below the floor, and always from the saved original plan, so clamps never compound
# ---------------------------------------------------------------------------
PRE_CEILING = "plan.pre-ceiling.json"


def _recount(plan):
    run, budget = plan["run"], plan["budget"]
    over = [f"{len(run)} lanes planned over maxLanes {budget['maxLanes']}"] if len(run) > budget["maxLanes"] else []
    return {**plan, "planned": len(run), "overBudget": over,
            "laneReasons": {l: r for l, r in plan["laneReasons"].items() if l in {e["label"] for e in run}}}


def _floor(m, gates, scope):
    """-> (floor tier, the gate or path class that set it)."""
    hits = re.findall(r"the spec names ([\w-]+) path", " ".join(path_floor_errors(m, "standard", scope.get("specPaths") or [], scope)))
    if hits:
        return "critical", f"path class {', '.join(hits)}"
    domain = str(scope.get("floorDomain") or "")
    if domain and CRITICAL_FLOOR_DOMAINS.search(domain):
        return "critical", f"floorDomain {domain}"
    fired = [g for g in LIGHT_FLOOR_GATES if (gates.get(g) or {}).get("run")]
    if fired:
        return "standard", f"gate {', '.join(fired)} fired"
    return ("standard", f"floorDomain {domain}") if domain else ("light", None)


def default_tier(m, gates, scope):
    """D3: no lanePlan.tier -> the floor. `critical` where R2/R3 refuse it (tooling/harness-only, not a cynap repo)
    tops out at `standard`, the highest tier those repos may run."""
    floor = _floor(m, gates, scope)[0]
    cynap = scope.get("repo", m["cynapRepos"][0]) in m["cynapRepos"]
    return "standard" if floor == "critical" and (scope.get("harnessOnly") or not cynap) else floor


def _replan(m, tier, gates, lane_plan, scope, dropped):
    """plan_lanes at the lower tier; an add or drop that tier refuses is removed, its reason recorded."""
    add, drop = list(lane_plan.get("add", [])), list(lane_plan.get("drop", []))
    while True:
        plan, errors = plan_lanes(m, tier, gates, {**lane_plan, "tier": tier, "add": add, "drop": drop}, scope)
        if not errors:
            return plan, add
        hit = False
        for err in errors:
            mm = re.match(r"lanePlan: (?:drop )?([\w-]+)", err)
            label = mm.group(1) if mm else None
            for kind, labels in (("add", add), ("drop", drop)):
                if label in labels:
                    labels.remove(label)
                    dropped.append({"label": label, "reason": f"lanePlan {kind} {'refused' if kind == 'add' else 'ignored'} at tier {tier}: {err}"})
                    hit = True
        if not hit:
            raise StageError(f"admission ceiling: re-plan at tier {tier} failed: {'; '.join(errors)}")


def _require_legal(m, plan, rec, from_id):
    """`legal_lane: true`: the plan runs the legal auditor, whatever its gate, tier, repo or lanePlan said."""
    if any(e["label"] == LEGAL_LANE for e in plan["run"]):
        return plan
    entry = next(e for e in m["lanes"] if e["label"] == LEGAL_LANE)
    rec["added"] = [LEGAL_LANE]
    rec["dropped"] = [d for d in rec["dropped"] if d["label"] != LEGAL_LANE]
    return _recount({**plan, "run": plan["run"] + [{k: entry[k] for k in SLIM if k in entry}],
                     "skipped": [s for s in plan["skipped"] if s["label"] != LEGAL_LANE],
                     "laneReasons": {**plan["laneReasons"], LEGAL_LANE: "admission ceiling legal_lane" + (f" ({from_id})" if from_id else "")}})


def apply_ceiling(run, ceiling, spec=None, from_id=None):
    """Apply an admission ceiling to the run's plan and write plan.json: `review_tier` and `lanes_max` lower it,
    `legal_lane` keeps the legal auditor in it, ceiling.required names the lanes
    are protected in the initial review, `falsifiers_max` caps the falsifier batches (budget.falsifiersMax).
    The other ceiling keys are only printed. No ceiling restores the original. -> the plan prepare must use."""
    run = Path(run)
    pre = read_json(run / PRE_CEILING)
    if not isinstance(pre, dict):
        pre = read_json(run / "plan.json")
        if not isinstance(pre, dict):
            raise StageError("plan.json missing: run `run_dir.py plan` first")
        if not ceiling:
            return pre
        write(run / PRE_CEILING, json.dumps(pre, indent=1))
    if not ceiling:
        write(run / "plan.json", json.dumps(pre, indent=1))
        return pre
    tier, gates = pre["tier"], pre["gates"]
    rec = {"from_id": from_id, "tier_before": tier, "tier_after": tier, "lanes_before": pre["planned"],
           "lanes_after": pre["planned"], "floor_reason": None, "dropped": []}
    plan = pre
    m = load_manifest(run)
    legal = bool(ceiling.get("legal_lane"))
    if tier in TIER_ORDER:
        spec = Path(spec or pre.get("spec") or "")
        scope = {**(pre.get("scope") or {}), "specPaths": spec_paths(spec.read_text(encoding="utf-8", errors="replace")) if spec.is_file() else []}
        floor, why = _floor(m, gates, scope)
        idx = TIER_ORDER.index
        want = ceiling.get("review_tier", tier)
        new = TIER_ORDER[max(idx(floor), min(idx(tier), idx(want)))]
        if idx(want) < idx(floor) and idx(want) < idx(tier):
            rec["floor_reason"] = f"floor {floor}: {why}"
        add = list((pre.get("lanePlan") or {}).get("add", []))
        if new != tier:
            plan, add = _replan(m, new, gates, pre.get("lanePlan") or {}, scope, rec["dropped"])
            plan = {**plan, **{k: pre[k] for k in ("files", "scope", "lanePlan", "spec") if k in pre}}
            kept = {e["label"] for e in plan["run"]}
            rec["dropped"] += [{"label": e["label"], "reason": f"tier {tier} -> {new}"} for e in pre["run"] if e["label"] not in kept]
        if legal:
            plan = _require_legal(m, plan, rec, from_id)
        if legal:
            rec["required"] = [LEGAL_LANE]
        if new == "critical" and any(e["label"] == ADVERSARIAL_LANE for e in plan["run"]):
            rec["required"] = rec.get("required", []) + [ADVERSARIAL_LANE]
        cap = ceiling.get("lanes_max")
        if cap is not None and plan["planned"] > cap:
            by = {e["label"]: e for e in m["lanes"]}
            runtime = str(scope.get("runtimePath") or "").strip()

            def held(label):
                e = by.get(label, {})
                return bool(label == FRONTIER_LANE or label in rec.get("required", ()) or e.get("floor") or fired_gate(e, gates) or new in kept_tiers(e)
                            or (new == "light" and runtime and e.get("keepFrom")))
            labels = [e["label"] for e in plan["run"]]
            order = list(dict.fromkeys([l for l in reversed(add) if l in labels] + [e["label"] for e in reversed(m["lanes"]) if e["label"] in labels and e["label"] not in add]))
            cut = []
            for label in order:
                if len(labels) - len(cut) <= cap:
                    break
                if not held(label):
                    cut.append(label)
            if len(labels) - len(cut) > cap:
                rec["lanes_note"] = f"the protected lanes alone exceed lanes_max {cap}: they all run"
            reason = f"gate: admission ceiling lanes_max {cap}" + (f" ({from_id})" if from_id else "")
            plan = {**plan, "run": [e for e in plan["run"] if e["label"] not in cut],
                    "skipped": plan["skipped"] + [{"label": l, "reason": reason} for l in cut]}
            rec["dropped"] += [{"label": l, "reason": reason} for l in cut]
        plan = _recount(plan)
    else:
        rec["note"] = f"tier {tier} is outside the ladder: never clamped"
        if legal:
            plan = _require_legal(m, plan, rec, from_id)
            rec["required"] = [LEGAL_LANE]
    rec.update(tier_after=plan["tier"], lanes_after=plan["planned"])
    if ceiling.get("falsifiers_max") is not None:
        plan = {**plan, "budget": {**plan["budget"], "falsifiersMax": ceiling["falsifiers_max"]}}
    plan = {**plan, "ceiling": rec}
    write(run / "plan.json", json.dumps(plan, indent=1))
    return plan


ONE_WAY_DOORS_LINE = re.compile(r"One-way doors:\**\s*`?([^`\s]+)`?")
ONE_WAY_DOORS_DEFAULT = "docs/agents/one-way-doors.md"


def one_way_doors_errors(root):
    """Fail closed: a repo with docs/adr/ but no one-way-door list would plan zero hard stops, silently. The list's
    path comes from the instructions file's `One-way doors: <path>` line, else docs/agents/one-way-doors.md."""
    if not (root / "docs" / "adr").is_dir():
        return []
    rel = ONE_WAY_DOORS_DEFAULT
    for name in ("AGENTS.md", "CLAUDE.md"):
        f = root / name
        mm = ONE_WAY_DOORS_LINE.search(f.read_text(encoding="utf-8", errors="replace")) if f.is_file() else None
        if mm:
            rel = mm.group(1)
            break
    if (root / rel).is_file():
        return []
    return [f"{root} has docs/adr/ but no one-way-door list at {rel}: add the list (one row per one-way-door ADR, plus a "
            "numbered PLATFORM-INVARIANTS row if numbered invariants are one-way doors), or point AGENTS.md's "
            "`One-way doors: <path>` line at it; planning without it would plan zero ADR hard stops"]


def cmd_plan(a):
    run, root = Path(a.run), Path(a.root)
    frame = read_json(Path(a.input))
    if not isinstance(frame, dict) or not isinstance(frame.get("lanePlan"), dict) or not isinstance(frame.get("gates"), dict):
        return emit({"ok": False, "errors": ["--input must be a JSON object with 'gates' and 'lanePlan'"]}, False)
    manifest, files, errors = load_manifest(), [str(LANES_JSON)], []
    override = root / OVERRIDE_REL
    if override.is_file():
        files.append(str(override))
        ov = read_json(override)
        manifest, errors = merge_override(manifest, ov)
    errors += validate_manifest(manifest)
    if errors:
        return emit({"ok": False, "errors": errors, "files": files}, False)
    if not isinstance(frame.get("repo"), str) or not frame["repo"]:
        return emit({"ok": False, "errors": ["frame.repo (the repo name the spec belongs to) is required"], "files": files}, False)
    if doors := one_way_doors_errors(root):
        return emit({"ok": False, "errors": doors, "files": files}, False)
    spec = Path(a.spec) if a.spec else None
    if not spec or not spec.is_file():
        return emit({"ok": False, "errors": [f"--spec must name the spec file (got {a.spec!r}): the path floor reads its named paths"], "files": files}, False)
    scope = {"repo": frame["repo"], "harnessOnly": bool(frame.get("harnessOnly")), "floorDomain": str(frame.get("floorDomain") or ""),
             "runtimePath": str(frame.get("runtimePath") or ""), "pathFloorReasons": frame.get("pathFloorReasons") or {},
             "specPaths": spec_paths(spec.read_text(encoding="utf-8", errors="replace"))}
    tier = frame["lanePlan"].get("tier") or default_tier(manifest, frame["gates"], scope)  # D3: default light, raised only by a floor
    plan, errors = plan_lanes(manifest, tier, frame["gates"], {**frame["lanePlan"], "tier": tier}, scope)
    if errors:
        return emit({"ok": False, "errors": errors, "files": files}, False)
    plan["files"], plan["scope"] = files, {k: v for k, v in scope.items() if k != "specPaths"}
    plan["lanePlan"], plan["spec"] = {**frame["lanePlan"], "tier": tier}, str(spec)
    write(run / "manifest.json", json.dumps(manifest, indent=1))
    write(run / "plan.json", json.dumps(plan, indent=1))
    (run / PRE_CEILING).unlink(missing_ok=True)  # a fresh plan is the new original; a ceiling re-applies to it
    return emit({"ok": True, "tier": plan["tier"], "profile": plan["profile"], "files": files, "planned": plan["planned"],
                 "budget": plan["budget"], "overBudget": plan["overBudget"],
                 "lanes": plan["laneReasons"], "skipped": plan["skipped"]})


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, *flags):
        p = sub.add_parser(name)
        p.add_argument("--run", required=True)
        for f in flags:
            p.add_argument(f"--{f}", default="")
        p.set_defaults(fn=fn)
        return p

    add("plan", cmd_plan, "root", "input", "spec")
    add("init", cmd_init, "spec", "root", "sid", "runtime", "skill-dir")
    add("lanes", cmd_lanes, "spec", "lanes")
    add("check-envelopes", cmd_check_envelopes, "lanes")
    add("drift-briefs", cmd_drift_briefs, "spec")
    add("merge-check", cmd_merge_check, "lanes")
    p = add("falsify-plan", cmd_falsify_plan, "lanes", "spec", "max-batches")
    p.add_argument("--dry", action="store_true", help="print the plan without writing prompts")
    add("summary", cmd_summary, "lanes", "planned")
    add("ledger", cmd_ledger, "lanes", "spec", "path")
    add("check-report", cmd_check_report, "lanes", "manifest", "skipped")
    a = ap.parse_args(argv)
    a.skill_dir = getattr(a, "skill_dir", "") or str(SKILL_DIR)
    a.runtime = getattr(a, "runtime", "") or "claude"
    try:
        load_manifest(getattr(a, "run", None))  # refuses a run dir planned by another lane format, for every command
        return a.fn(a)
    except StageError as e:
        return emit({"ok": False, "errors": [str(e)]}, False)


if __name__ == "__main__":
    sys.exit(main())
