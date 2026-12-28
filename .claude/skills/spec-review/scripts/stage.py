#!/usr/bin/env python3
"""spec-review stage gates: the Bash steps the MAIN loop runs between Workflow stages.

A Workflow script has no shell, so nothing in it can run a command; before this file a haiku
"script-runner" agent ran each one. Now each gate here is ONE composite, idempotent command that does
the deterministic work (init, lane prompts, envelope checks, merge validation, falsifier plan, spend
ceiling, report brief) and prints ONE JSON object with the exact args of the next Workflow stage.

  why-gate       admission check, then the pre-flight Why gate: write the lane prompt (or record a skip); --check judges its envelope
  prepare        admission check again, init the run dir (+ delta re-review setup when --prior; a 3rd round
                 only re-checks a standing legal HARM; --joined makes it the ONE joined-scope delta round, outside the cap)
  finish-prepare lane prompts for the lanes that run this wave
  post-review    drift briefs, question coverage, spend gate -> review2 args
  synth-prep     required-lane check, envelope check, merge check
  falsify-prep   merge validation, spend gate, falsifier plan -> batches
  falsify-check  verdict coverage, then writes the synthesis-writer brief
  report-check   mechanical report check; writes lane-spend.json; archives the run dir; publishes the short verdict
  mark-applied   record which merged findings the fixing step applied
  spend          write lane-spend.json now
  quota-clear    resume a quota-stopped review after the limit reset (the gates refuse until then)

Run state lives in <run>/state.json (no other store). Exit 1 means the stage must fail.
"""
import argparse
import contextlib
import datetime
import difflib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lane_spend  # noqa: E402
import run_dir as rd  # noqa: E402
import validate_review_report as vrr  # noqa: E402

HARD = {
    "adr": "the adr-auditor found the spec changes an Accepted ADR/invariant with no founder-approval marker",
    "legal": "the legal-auditor found a HARM no falsifier refuted: someone who relied on what they were told would lose by this spec",
}


# ---------------------------------------------------------------------------
# state + small helpers
# ---------------------------------------------------------------------------
def load_state(run):
    return rd.read_json(Path(run) / "state.json", {}) or {}


def save_state(run, st):
    rd.write(Path(run) / "state.json", json.dumps(st, indent=1))


def load_plan(run):
    plan = rd.read_json(Path(run) / "plan.json")
    if not isinstance(plan, dict):
        raise rd.StageError("plan.json missing: run `run_dir.py plan` first")
    rd.refuse_foreign(run, plan)
    return plan


def sub(fn, **kw):
    """Run a run_dir subcommand in-process and return (rc, its JSON object)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn(SimpleNamespace(**kw))
    line = [l for l in buf.getvalue().splitlines() if l.strip().startswith("{")]
    return rc, (json.loads(line[-1]) if line else {})


def hard_text(reasons):
    return "; ".join(HARD.get(r, f"gate lane defect ({r}): relaunch that lane, its verdict is not usable") for r in reasons)


def hard_action(reasons, rnd=1):
    """What clears the stop. A broken gate lane says it in its own reason text."""
    out = []
    if "adr" in reasons:
        out.append(f"adr: no fixes may be applied until the founder decides ({EXPLAIN_FIRST})")
    if "legal" in reasons:
        out.append(f"legal: still standing after the extra legal round, so the founder decides it as a product choice ({EXPLAIN_FIRST})"
                   if rnd > ROUND_CAP else
                   "legal: change the product or the words without waiting for the founder (new words count only for people who see them "
                   "before they are affected), record the fix with mark-applied, then re-check it in the next round")
    return "".join(f"; {x}" for x in out)


def hard_note(reasons, rnd=1):
    return f"HARD STOP: {hard_text(reasons)}{hard_action(reasons, rnd)}"


def protected(entry, plan):
    """Lanes a spend stop never drops: floor lanes and lanes whose gate fired."""
    return bool(entry.get("floor") or rd.fired_gate(entry, plan["gates"]))


def required(entry, plan):
    """Lanes a review cannot complete without: the protected ones, the frontier judge, every security lane,
    each lane kept at this tier (lanes.json `keepFrom`) and the adversarial reviewer at critical."""
    return bool(protected(entry, plan) or entry["label"] == rd.FRONTIER_LANE or "security" in entry.get("tags", [])
                or plan["tier"] in rd.kept_tiers(entry)
                or (plan["tier"] == "critical" and entry["label"] == rd.ADVERSARIAL_LANE))


def lane_meta(e, wiring_type=None):
    meta = {"label": e["label"], "agentType": wiring_type if (wiring_type and e["label"] == "runtime-wiring") else e["agentType"]}
    if e.get("model"):
        meta["model"] = e["model"]
    if e.get("fableWhy"):
        meta["fableWhy"] = e["fableWhy"]
    return meta


def lane_failures(run, labels):
    """{label: reason} for each lane whose envelope file is missing or malformed."""
    errors = {l: rd.read_envelope(run, l) for l in labels}
    return {l: err for l, (env, err) in errors.items() if env is None}


def has_envelope(run, label):
    return (Path(run) / "envelopes" / f"{label}.json").is_file()


# ---------------------------------------------------------------------------
# spend: log every run. Light uses pre-launch admission instead of the 1.5x optional-work stop.
# ---------------------------------------------------------------------------
def spend_gate(run, checkpoint, sid=None, wf_dirs=None):
    plan = load_plan(run)
    sid_file = Path(run) / "inputs" / "sid.txt"
    if not sid and sid_file.is_file():
        sid = sid_file.read_text(encoding="utf-8").strip()
    ceiling = plan["budget"]["tokenCeiling"]
    sp = lane_spend.run_spend(str(run), sid, ceiling, wf_dirs=wf_dirs)
    if plan["tier"] == "light":
        sp["stop"] = False
    prior = rd.read_json(Path(run) / "lane-spend.json", {}) or {}
    sp["checkpoints"] = (prior.get("checkpoints") or []) + [{"at": checkpoint, "total": sp["total"], "ratio": sp["ratio"]}]
    sp["stoppedLanes"] = prior.get("stoppedLanes", [])
    rd.write(Path(run) / "lane-spend.json", json.dumps(sp, indent=1))
    return sp


def note_stopped(run, labels):
    p = Path(run) / "lane-spend.json"
    sp = rd.read_json(p, {}) or {}
    sp["stoppedLanes"] = sorted(set(sp.get("stoppedLanes", [])) | set(labels))
    rd.write(p, json.dumps(sp, indent=1))


def light_budget(plan, at, kinds, spent=0):
    """Admit a complete launch using reserved tokens and spend already measured."""
    if plan["tier"] != "light":
        return
    budget = plan.get("budget") or {}
    ceiling = budget.get("tokenCeiling")
    reservations = rd.load_manifest().get("lightTokenReservations") or {}
    costs = [reservations.get(kind) for kind in kinds] if isinstance(reservations, dict) else [None]
    if (type(ceiling) is not int or ceiling <= 0 or budget.get("falsifier") != "off"
            or any(type(cost) is not int or cost <= 0 for cost in costs)):
        raise rd.StageError(f"LIGHT BUDGET REFUSED at {at}: missing or invalid token budget")
    reserved = sum(costs)
    if spent + reserved > ceiling:
        raise rd.StageError(f"LIGHT BUDGET REFUSED at {at}: {spent:,} spent + {reserved:,} reserved "
                            f"exceeds the {ceiling:,}-token ceiling")


def reservation(entry):
    """The lanes.json lightTokenReservations key a lane draws on: its model, or agentDefault when its agent type picks one."""
    return entry.get("model") or "agentDefault"


def light_review_budget(plan, at, labels=None, spent=0):
    if plan["tier"] != "light":
        return
    kinds = [reservation(e) for e in plan["run"] if labels is None or e["label"] in labels]
    light_budget(plan, at, [*kinds, "merge", "report"], spent)


def quota_gate(run, at, sid=None, wf_dirs=None):
    """The first session/weekly limit in a review (an agent's limit message) stops
    the whole review: sticky `quotaStopped` in state.json, no further lane, retry or stage. Returns the
    stop object, or None. `quota-clear` (after the reset) is the only way to resume."""
    st = load_state(run)
    since = st.get("quotaClearedAt", "")
    sid_file = Path(run) / "inputs" / "sid.txt"
    if not sid and sid_file.is_file():
        sid = sid_file.read_text(encoding="utf-8").strip()
    dirs = [Path(d) for d in wf_dirs] if wf_dirs else lane_spend.workflow_dirs(sid)
    hits = [h for h in lane_spend.quota_hits([f for d in dirs for f in d.glob("agent-*.jsonl")], marker=str(run)) if h["ts"] > since]
    if not (hits or st.get("quotaStopped")):
        return None
    prev = st.get("quotaStopped") or {}
    plan = rd.read_json(Path(run) / "plan.json")
    labels = [e["label"] for e in plan["run"]] if isinstance(plan, dict) else []
    not_run = [l for l in labels if not has_envelope(run, l)]
    stop = {"lanes": sorted({h["role"] for h in hits} | set(prev.get("lanes", []))),
            "message": hits[0]["text"] if hits else prev["message"], "at": prev.get("at", at),
            "notRun": [f"{l}: not run: quota" for l in not_run]}
    st["quotaStopped"] = stop
    save_state(run, st)
    note_stopped(run, not_run)
    p = Path(run) / "lane-spend.json"
    sp = rd.read_json(p, {}) or {}
    sp["quotaStopped"] = stop
    rd.write(p, json.dumps(sp, indent=1))
    return stop


def quota_emit(stop):
    line = (f"QUOTA STOP ({stop['message']}): launch NO further lane, retry or Workflow in this review; "
            f"resume only after the reset with `stage.py quota-clear --run <runDir>`, then rerun this gate")
    return rd.emit({"ok": False, "quotaStopped": True, "stop": line, "lanes": stop["lanes"],
                    "notRun": stop["notRun"], "errors": [line]}, False)


def cmd_quota_clear(a):
    st = load_state(a.run)
    st.pop("quotaStopped", None)
    st["quotaClearedAt"] = a.after or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    save_state(a.run, st)
    return rd.emit({"ok": True, "clearedAt": st["quotaClearedAt"]})


def spend_brief(sp):
    return {"total": sp["total"], "ceiling": sp["tokenCeiling"], "ratio": sp["ratio"], "warn": sp["warn"], "stop": sp["stop"]}


def spend_note(sp, at):
    if sp["stop"]:
        return f"SPEND STOP at {at}: {sp['total']} tokens = {sp['ratio']}x the {sp['tokenCeiling']} ceiling (>= {lane_spend.STOP_RATIO}x): optional lanes are not launched"
    if sp["warn"]:
        return f"SPEND WARNING at {at}: {sp['total']} tokens = {sp['ratio']}x the {sp['tokenCeiling']} ceiling"
    return None


def cmd_spend(a):
    sp = spend_gate(a.run, a.checkpoint or "manual", a.sid or None, [d for d in rd.csv(a.wf_dirs)] or None)
    return rd.emit({"ok": True, "spend": spend_brief(sp), "path": str(Path(a.run) / "lane-spend.json")})


# ---------------------------------------------------------------------------
# Fix verification: reuse the dossier and re-run the owners of applied fixes
# ---------------------------------------------------------------------------
def spec_sections(text):
    """[(heading, start_line, sha)] for each markdown section; text before the first heading is section ''."""
    import hashlib
    lines = text.splitlines()
    marks = [i for i, l in enumerate(lines) if re.match(r"^#{1,6}\s", l)]
    spans = [(0, "")] if (not marks or marks[0] > 0) else []
    spans += [(i, lines[i].lstrip("#").strip()) for i in marks]
    out = []
    for n, (start, title) in enumerate(spans):
        end = spans[n + 1][0] if n + 1 < len(spans) else len(lines)
        out.append((title, start + 1, hashlib.sha256("\n".join(lines[start:end]).encode()).hexdigest()))
    return out


def changed_sections(old_text, new_text):
    old = {}
    for title, _, sha in spec_sections(old_text):
        old.setdefault(title, []).append(sha)
    seen, changed = {}, []
    for title, line, sha in spec_sections(new_text):
        n = seen.get(title, 0)
        seen[title] = n + 1
        if n >= len(old.get(title, [])) or old[title][n] != sha:
            changed.append({"heading": title, "line": line})
    gone = [t for t in old if t not in {c for c, _, _ in spec_sections(new_text)}]
    return changed, gone


def spec_diff(run, prior, what):
    """Seed the run from the prior evidence and write inputs/spec.delta.diff -> (changed, removed, added, deleted)."""
    need = ["dossier.md", "questions.json", "plan.json", "inputs/spec.snapshot.md"]
    gone = [n for n in need if not (prior / n).is_file()]
    if gone:
        raise rd.StageError(f"prior run {prior} cannot seed a {what} (missing {gone}); restore the round-1 archive")
    load_plan(prior)
    for n in ("dossier.md", "questions.json", "decisions.json"):
        if (prior / n).is_file():
            shutil.copyfile(prior / n, run / n)
    old = (prior / "inputs" / "spec.snapshot.md").read_text(encoding="utf-8")
    new = (run / "inputs" / "spec.snapshot.md").read_text(encoding="utf-8")
    changed, removed = changed_sections(old, new)
    diff = "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), "prior", "current", n=2))
    rd.write(run / "inputs" / "spec.delta.diff", diff)
    body = [l for l in diff.splitlines() if l[:1] in "+-" and not l.startswith(("+++", "---"))]
    return changed, removed, sum(1 for l in body if l[0] == "+"), sum(1 for l in body if l[0] == "-")


LEGAL_OPEN = "inputs/legal-open.json"


def keep_legal(run, prior, plan, findings):
    """Save the legal findings a re-running legal lane must not lose. A HARM never leaves the review because the lane did."""
    if rd.standing_harms(prior) and rd.LEGAL_LANE not in {e["label"] for e in plan["run"]}:
        raise rd.StageError(f"{prior} has an unrefuted legal HARM and this plan does not run {rd.LEGAL_LANE}: fire gate legalSurface again")
    if findings:
        rd.write(Path(run) / LEGAL_OPEN, json.dumps([{**f, "carried_from": str(prior)} for f in findings], indent=1))


def restore_legal(run, rnd):
    """Put the saved findings back into the re-run legal envelope and lane file. Idempotent; an id the lane reused is renamed."""
    saved = rd.read_json(Path(run) / LEGAL_OPEN) or []
    env, _ = rd.read_envelope(run, rd.LEGAL_LANE)
    if not saved or env is None:
        return
    own = [f for f in env["findings"] if not f.get("carried_from")]
    taken = {f["id"] for f in own}
    kept = [{**f, "id": f"{f['id']}R{rnd - 1}" if f["id"] in taken else f["id"]} for f in saved]
    rd.write(Path(run) / "envelopes" / f"{rd.LEGAL_LANE}.json", json.dumps({**env, "findings": own + kept}, indent=1))
    path, head = rd.lane_file(run, rd.LEGAL_LANE), "\n## Still open from the prior round\n"
    text = path.read_text(encoding="utf-8").split(head)[0] if path.is_file() else ""
    rd.write(path, text + head + "".join(f"- {k['id']} [{k['severity']}] {k['title']} (full text: {f['id']} in {rd.lane_file(f['carried_from'], rd.LEGAL_LANE)})\n"
                                         for k, f in zip(kept, saved)))


def build_joined_delta(run, prior, plan):
    """D6 (founder 2026-12-20): scope joined into an open spec gets ONE delta-only round. Every planned lane
    reviews ONLY the joined delta (new gates may fire: the joined scope can bring them); only a legal HARM is carried."""
    run, prior = Path(run), Path(prior)
    changed, removed, added, deleted = spec_diff(run, prior, "joined-scope delta round")
    if not added + deleted:
        raise rd.StageError("joined-scope delta round: the spec is unchanged since the prior review; join the scope into the spec first")
    keep_legal(run, prior, plan, rd.standing_harms(prior))
    heads = "\n".join(f"- {c['heading'] or '(preamble)'} (line {c['line']})" for c in changed) or "- (no section text changed)"
    rd.write(run / "inputs" / "delta.md", (
        "\n## Joined-scope delta round (binding)\n"
        f"Scope was joined into this already-reviewed spec; the prior review is {prior}. Review ONLY the joined delta "
        f"in the unified diff {run}/inputs/spec.delta.diff and how it interacts with the spec around it. Do not re-audit "
        "unchanged sections: the prior round covered them.\n"
        f"Changed or new sections:\n{heads}\n"
        + (f"Removed sections: {', '.join(removed)}\n" if removed else "")))
    labels = [e["label"] for e in plan["run"]]
    return {"mode": "joined-delta", "editLines": added + deleted, "added": added, "deleted": deleted, "rerun": labels, "carried": [],
            "why": {l: "joined delta: review only the joined scope" for l in labels}, "changed": changed, "removed": removed}


def build_delta(run, prior, plan):
    """Verify applied fixes using the prior evidence and only the lanes that raised them. Round 3 is the legal lane alone."""
    run, prior = Path(run), Path(prior)
    rnd = review_round(prior)
    legal_only = rnd > ROUND_CAP
    changed, removed, added, deleted = spec_diff(run, prior, "fix verification")
    edit_lines = added + deleted
    prior_gates = (rd.read_json(prior / "plan.json", {}) or {}).get("gates") or {}
    new_gates = [g for g, v in plan["gates"].items() if v["run"] and not (prior_gates.get(g) or {}).get("run")]
    if new_gates:
        raise rd.StageError(f"round {rnd} verifies fixes only; restore the reviewed scope or resolve the new gates: {', '.join(new_gates)}")

    prior_units = (rd.read_json(prior / "merged.json", {}) or {}).get("units") or []
    verdicts = {}
    if prior_units and (prior / "falsifiers").is_dir():
        ids = [m for u in prior_units for m in u["members"]]
        verdicts, _, _ = rd.falsifier_counts(prior, ids)
    refuted = {i for i, v in verdicts.items() if v == "REFUTED"}
    applied_ids = {m for u in prior_units if u.get("applied") is True for m in u["members"]}
    assignments_prior = rd.read_json(prior / "assignments.json", {}) or {}
    rerun, carried, why = [], [], {}
    own_extra, legal_open = {}, []
    for e in plan["run"]:
        label = e["label"]
        env, _ = rd.read_envelope(prior, label)
        if legal_only and label != rd.LEGAL_LANE:
            why[label] = "carried forward: this round is legal only"
            carried += [label] if env else []
            continue
        if env is None:
            rerun.append(label)
            why[label] = "run in full: no valid envelope in the prior run"
            own_extra[label] = "### No prior review from this lane\nThis lane left no usable result in the prior round. Review the whole spec with your full checklist; the fix-only limit above does not apply to you."
            continue
        fixes = [f for f in env["findings"] if f["id"] in applied_ids]
        if fixes or legal_only:
            rerun.append(label)
            titles = ", ".join(f["id"] for f in fixes) or "none marked applied"
            why[label] = f"re-run: verify fixes for {titles}"
            own_extra[label] = "### Prior findings to verify\n" + ("\n".join(f"- {f['id']}: {f['title']}" for f in fixes) or "- none marked applied")
            if label == rd.LEGAL_LANE:
                legal_open = [f for f in env["findings"] if f["id"] not in refuted and f["id"] not in applied_ids]
                if legal_open:
                    own_extra[label] += ("\n### Still open, kept by the pipeline\nDo not repeat these or reuse their ids: "
                                         + ", ".join(f["id"] for f in legal_open))
            source = rd.lane_file(prior, label)
            if source.is_file():
                own_extra[label] += f"\nRead the original findings in {source}."
        else:
            carried.append(label)
            why[label] = "carried forward: no applied fix to verify"
    keep_legal(run, prior, plan, legal_open)
    for label in carried:
        env, _ = rd.read_envelope(prior, label)
        keep = [f for f in env["findings"] if f["id"] not in refuted and f["id"] not in applied_ids]
        rd.write(run / "envelopes" / f"{label}.json", json.dumps({**env, "findings": keep, "carried_from": str(prior)}, indent=1))
        src = rd.lane_file(prior, label)
        dst = rd.lane_file(run, label)
        if src.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
    assignments = rd.read_json(run / "assignments.json", {}) or {}
    assignments.update({l: assignments_prior[l] for l in carried if l in assignments_prior})
    rd.write(run / "assignments.json", json.dumps(assignments, indent=1))
    heads = "\n".join(f"- {c['heading'] or '(preamble)'} (line {c['line']})" for c in changed) or "- (no section text changed)"
    rd.write(run / "inputs" / "delta.md", (
        f"\n## Round {rnd} fix verification (binding)\n"
        f"Round {rnd - 1} evidence is in {prior}. Verify only the fixes listed for this lane against the diff. "
        "Report an incomplete fix or a regression caused by a fix. Skip the prompt's broader audit and discovery checklist.\n"
        + f"The unified diff is {run}/inputs/spec.delta.diff.\n"
        f"Changed or new sections:\n{heads}\n"
        + (f"Removed sections: {', '.join(removed)}\n" if removed else "")))
    for label, text in own_extra.items():
        rd.write(run / "inputs" / "delta-lanes" / f"{label}.md", text + "\n")
    return {"mode": "fix-verify", "editLines": edit_lines, "added": added, "deleted": deleted, "newGates": new_gates, "rerun": rerun, "carried": carried, "why": why, "changed": changed, "removed": removed, "refutedDropped": sorted(refuted), "appliedDropped": sorted(applied_ids)}


# ---------------------------------------------------------------------------
# why-gate: ONE Opus lane before any review lane; SIMPLIFY / WRONG-ROUTE stop the run
# ---------------------------------------------------------------------------
WHY_VERDICTS = ("PROCEED", "SIMPLIFY", "WRONG-ROUTE")
WHY_QUESTIONS = ("q1", "q2", "q3", "q4", "q5", "q6", "q7")
WHY_RECORD_MAX_LINES = 25
EXPLAIN_FIRST = ("explain first: open the message to the founder with what this spec is about in plain language (what it is, who it is for, "
                 "what changes when built), then say what happened and what you ask, assuming the spec was never read")
WHY_REQUIRED = f"grill the founder with a recommended answer BEFORE any review lane runs ({EXPLAIN_FIRST}), revise the spec or the route, then rerun `stage.py why-gate`"


DONE_SCENARIO_RE = re.compile(r"^\W*Done scenario:\s*(\S.*)$", re.M)
DONE_REQUIRED = ("context.md has no 'Done scenario:' line: add ONE executable acceptance scenario to the Why block "
                 "(the command or test path, the target environment/fixture, the expected terminal state), then rerun")


def done_scenario(run):
    """The Why block's `Done scenario:` line, or ''."""
    ctx = Path(run) / "inputs" / "context.md"
    m = DONE_SCENARIO_RE.search(ctx.read_text(encoding="utf-8")) if ctx.is_file() else None
    return m.group(1).strip() if m else ""


def done_scenario_errors(run):
    """S2: a standard/critical run needs a done scenario before any lane runs."""
    return [DONE_REQUIRED] if load_plan(run)["tier"] in ("standard", "critical") and not done_scenario(run) else []


ROUND_CAP = 2  # plus one legal-only round while a HARM stands
ROUND_CAP_REACHED = "This spec has used its two review rounds. Finish from round-2 fix verification and resolve any remaining blockers in the spec."
HARM_STANDS = ("A legal HARM still stands after the extra legal-only round: the stop stays and the founder decides it as a product choice "
               f"({EXPLAIN_FIRST}).")
JOINED_DELTA_USED = ("This spec has used its one joined-scope delta round. CUT further scope to the spec's `## Cut` section "
                     "(a later Outcome); never open a parallel ticket or a new spec for it.")


def joined_delta_used(prior):
    """True when the prior run, or any run it chains back to, was the spec's one joined-scope delta round."""
    seen = set()
    while prior and str(prior) not in seen:
        seen.add(str(prior))
        st = rd.read_json(Path(prior) / "state.json", {}) or {}
        if st.get("roundKind") == "joined-delta":
            return True
        prior = st.get("prior")
    return False


def review_round(prior):
    """S4: the round this re-review is, from the archived prior run (an archive with no counter is round 1, or 2 if it had a prior)."""
    st = rd.read_json(Path(prior) / "state.json", {}) or {}
    return int(st.get("round") or (2 if st.get("prior") else 1)) + 1


def why_path(run):
    return Path(run) / "inputs" / "why-gate.json"


def why_envelope_errors(env):
    if not isinstance(env, dict):
        return ["why-gate.json missing or not a JSON object: the lane wrote no envelope (relaunch Workflow stage why)"]
    errors = []
    if env.get("verdict") not in WHY_VERDICTS:
        errors.append(f"verdict must be one of {list(WHY_VERDICTS)}")
    answers = env.get("answers") if isinstance(env.get("answers"), dict) else {}
    errors += [f"answers.{q} is missing or empty" for q in WHY_QUESTIONS if not str(answers.get(q) or "").strip()]
    record = str(env.get("whyRecord") or "").strip()
    if env.get("verdict") == "PROCEED" and not record:
        errors.append("a PROCEED verdict needs a whyRecord (about 10 lines)")
    if len(record.splitlines()) > WHY_RECORD_MAX_LINES:
        errors.append(f"whyRecord is over {WHY_RECORD_MAX_LINES} lines")
    return errors


def why_skip_reason(run, a):
    if load_plan(run)["tier"] == "hotfix":
        return "tier hotfix (prod down, minutes matter)"
    if a.docs_only.strip():
        return f"docs-only spec: {a.docs_only.strip()}"
    return ""


def cmd_why_gate(a):
    run = Path(a.run)
    rec = rd.read_json(why_path(run)) or {}
    if a.check and (a.skip_pool or a.admission_override is not None):
        return rd.emit({"ok": False, "errors": ["--check takes neither --admission-override nor --skip-pool: rerun "
                                                "why-gate without --check to record an override"]}, False)
    if a.check:
        if load_state(run).get("admission") == "stopped":
            return rd.emit({"ok": False, "hardStop": True, "hardStopReasons": ["admission"], "errors": [STOPPED]}, False)
        env = rd.read_json(run / "why-gate.json")
        errors = why_envelope_errors(env)
        if errors:
            return rd.emit({"ok": False, "errors": errors}, False)
        lines = {q: " ".join(str(env["answers"][q]).split()) for q in WHY_QUESTIONS}
        if env["verdict"] != "PROCEED":
            rd.write(why_path(run), json.dumps({"status": "stop", "verdict": env["verdict"], "answers": lines}, indent=1))
            return rd.emit({"ok": False, "hardStop": True, "hardStopReasons": ["why-gate"], "verdict": env["verdict"],
                            "required": WHY_REQUIRED, "answers": lines}, False)
        record = env["whyRecord"].strip()
        rd.write(run / "inputs" / "why-record.md", "# Why record (pre-flight Why gate: PROCEED)\n\n" + record + "\n")
        ctx = run / "inputs" / "context.md"
        text = ctx.read_text(encoding="utf-8") if ctx.is_file() else ""
        if "## Why record" not in text:
            rd.write(ctx, text.rstrip() + "\n\n## Why record (Why gate: PROCEED)\n\n" + record + "\n")
        rd.write(why_path(run), json.dumps({"status": "pass", "verdict": "PROCEED", "answers": lines}, indent=1))
        return rd.emit({"ok": True, "whyGate": "pass", "verdict": "PROCEED", "answers": lines, "next": "prepare"})
    if a.admission_override is not None and not a.admission_override.strip():
        return rd.emit({"ok": False, "errors": ["--admission-override needs the founder's words"]}, False)
    if done_scenario_errors(run):
        return rd.emit({"ok": False, "errors": done_scenario_errors(run)}, False)
    if a.skip_pool and a.admission_override is None:
        return rd.emit({"ok": False, "errors": ["--skip-pool goes with --admission-override (pool spec §9)"]}, False)
    decision, lines, plan = admission_gate(run, a, "why-gate", a.admission_override)
    if decision == "refused" and receipts(run)[-1]["why"] == "override not needed":
        return rd.emit({"ok": False, "admission": decision, "output": lines}, False)
    if decision in ("stop", "refused"):
        return admission_stop(run, lines, decision)
    adm = {"admission": decision, "admissionOutput": lines}
    try:
        light_review_budget(plan, "why-gate")
    except rd.StageError as exc:
        return rd.emit({"ok": False, "errors": [str(exc)], **adm}, False)
    admission_clear(run)
    reason = why_skip_reason(run, a)
    if reason:
        first = rec.get("status") != "skipped"
        rd.write(why_path(run), json.dumps({"status": "skipped", "reason": reason}))
        return rd.emit({"ok": True, "whyGate": "skipped", "next": "prepare", **adm, **({"skipReason": reason} if first else {})})
    entry = rd.entry_by_label(rd.load_manifest(str(run)), "why-gate")
    body = rd.extract_body((rd.SKILL_DIR / "prompts" / entry["prompt"]).read_text(encoding="utf-8"))
    values = {"SPEC_PATH": a.spec, "PROJECT_ROOT": a.root, "CONTEXT_BLOCK": (run / "inputs" / "context.md").read_text(encoding="utf-8").strip()}
    contract = f"""

## Run contract (added by the pipeline script -- binding)

- Run dir: {run}
- Linear ticket: {a.ticket or "none given: say so under question 1"}
- Independence: you are a leaf agent -- spawn no sub-agents or Workflows.
- Delivery: write the envelope JSON above to {run}/why-gate.json, then reply with the same envelope via StructuredOutput.
"""
    rd.write(run / "prompts" / "why-gate.md", "ROLE: why-gate\n" + rd.fill(body, values) + contract)
    rd.write(why_path(run), json.dumps({"status": "pending"}))
    (run / "why-gate.json").unlink(missing_ok=True)
    return rd.emit({"ok": True, "whyGate": "pending", **adm, "workflow": {"stage": "why", "runDir": str(run), "skillDir": str(rd.SKILL_DIR), "spec": a.spec},
                    "next": f"run that Workflow stage, then `stage.py why-gate --run {run} --check`"})


# ---------------------------------------------------------------------------
# admission check (sessions-to-chips/specs/2026-11-30-spec-review-admission-check.md)
# ---------------------------------------------------------------------------
ADMIT_ENV = "SPEC_REVIEW_ADMIT_PY"
OVERRIDE_HINT = '"<the founder\'s words>"'


def admit_py():
    """The one cross-skill call (founder ruling 1): a subprocess with a JSON contract, never an import."""
    return Path(os.environ.get(ADMIT_ENV) or rd.SKILL_DIR.parent / "sessions-to-chips" / "scripts" / "admit.py")


def admit_call(path, verb, args):
    """-> (exit code, the one JSON object admit.py printed or None, first stderr line)."""
    p = subprocess.run([sys.executable, str(path), verb, "--json", *args], capture_output=True, text=True)
    obj = None
    for line in reversed(p.stdout.splitlines()):
        if line.strip().startswith("{"):
            with contextlib.suppress(ValueError):
                obj = json.loads(line)
            break
    return p.returncode, obj if isinstance(obj, dict) else None, (p.stderr.strip().splitlines() or [""])[0]


def receipts(run):
    path = Path(run) / "inputs" / "admission.jsonl"
    if not path.is_file():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def append_receipt(run, row):
    path = Path(run) / "inputs" / "admission.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")


def spec_file(a):
    p = Path(a.spec)
    return p if p.is_absolute() or not a.root else Path(a.root) / p


def admission_key(run, a, checkpoint):
    """why-gate: --ticket (else spec:<path>) and --track. prepare: the latest receipt's key, else its own flags."""
    prev = (receipts(run) or [{}])[-1].get("key")
    if checkpoint == "prepare" and prev:
        return prev
    ticket = (a.ticket or "").strip()
    if not ticket:
        spec = spec_file(a).resolve()
        with contextlib.suppress(ValueError):
            spec = spec.relative_to(Path(a.root or ".").resolve())
        ticket = f"spec:{spec}"
    return {"ticket": ticket, "kind": "review", "track": a.track or "none"}


def filing(run, a, plan):
    """§4a: what / why-now / smallest-cut / est-lanes, from the plan as framed (before any ceiling)."""
    text = spec_file(a).read_text(encoding="utf-8") if spec_file(a).is_file() else ""
    h1 = next((l[2:].strip() for l in text.splitlines() if l.startswith("# ")), a.spec)
    ctx = Path(run) / "inputs" / "context.md"
    trig = re.search(r"^\W*Trigger:\s*(.+)$", ctx.read_text(encoding="utf-8"), re.M) if ctx.is_file() else None
    framed = rd.read_json(Path(run) / rd.PRE_CEILING) or plan
    return ["--what", f"spec review: {h1}"[:200], "--why-now", (trig.group(1).strip() if trig else f"spec review of {a.spec}")[:200],
            "--smallest-cut", f"spec review at tier {framed['tier']}, {framed['planned']} lanes", "--est-lanes", str(framed["planned"])]


def rerun_cmd(run, a, checkpoint):
    flags = {"why-gate": ("spec", "root", "ticket", "track", "sid", "docs_only"),
             "prepare": ("spec", "root", "ticket", "track", "sid", "runtime", "skill_dir", "prior")}[checkpoint]
    parts = [f"python3 {HERE / 'stage.py'} {checkpoint} --run {run}"]
    parts += [f"--{f.replace('_', '-')} {json.dumps(getattr(a, f))}" for f in flags if getattr(a, f, "")]
    parts += ["--joined"] if checkpoint == "prepare" and getattr(a, "joined", False) else []
    return " ".join(parts)


def _n(k, word):
    return f"{k} {word}{'' if k == 1 else 's'}"


def joined_lines(v, override):
    """Pool spec 2026-12-01 §6: a joined review waits with its pool item, or names the start that covers it."""
    j = v.get("joined") or {}
    if j.get("started"):
        return [f"admission: {v['id']} joined into {j.get('into')}, started by {j.get('decided_by')}; "
                f"owner {j.get('owner') or 'not named'}, cut ticket {j.get('cut_ticket') or 'not named'}",
                f"founder override: {override}"]
    counts = (f"; {_n(j['reasons'], 'reason')}, {_n(j['tracks'], 'track')}, {_n(j['customers'], 'customer')}"
              if j.get("reasons") is not None else "")
    lines = [f"admission: {v['id']} joined into {j.get('into')} ({j.get('label')}{counts}): {v.get('reason')}",
             f"this review waits with {j.get('into')}"]
    if v.get("requester"):
        lines.append(f"appeal: python3 {admit_py()} appeal --id {v['id']} --text \"…\"")
    return lines + [f"founder override: {override}"]


def stop_lines(v, run, a):
    """§4: what a stopped review prints, and who acts next."""
    override = f"{rerun_cmd(run, a, 'why-gate')} --admission-override {OVERRIDE_HINT}"
    s, verdict = v["state"], v.get("verdict")
    if s == "joined":
        return joined_lines(v, override)
    if s in ("parked", "killed") or (s == "ruled" and verdict in ("park", "kill")):
        lines = [f"admission: {v['id']} {s if s != 'ruled' else 'ruled: ' + verdict} by {v.get('decided_by')}: {v.get('reason')}"]
        lines += [f"revisit when: {v['revisit_when']}"] if v.get("revisit_when") else []
        if s != "ruled" and v.get("requester"):
            return lines + [f"appeal: python3 {admit_py()} appeal --id {v['id']} --text \"…\""]
        return lines + [f"founder override: {override}"]
    if s == "timed-out":
        return [f"timed out at {v.get('deadline')}: the founder holds it (Needs you on the index)", override, EXPLAIN_FIRST]
    if s == "appealed":
        return ["appealed: the founder holds it", override, EXPLAIN_FIRST]
    return [f"admission: {v['id']} pending ({'filed' if v.get('filed') == 'new' else 'joined' if v.get('filed') else 'already requested'})",
            str(v.get("doorbell") or ""), f"deadline {v.get('deadline')}: the Overseer decides at its next role load, then the founder at the deadline",
            f"rerun when the verdict lands: {rerun_cmd(run, a, 'why-gate' if a.checkpoint == 'why-gate' else 'prepare')}"]


def admits(v):
    return v["state"] in ("admitted", "amended") or (v["state"] == "ruled" and v.get("verdict") in ("admit", "amend"))


def admission_gate(run, a, checkpoint, override=None):
    """Read (and file or join) the review's admission, act on it, append one receipt.
    -> (decision, printed lines, the plan to use). decision: proceed | stop | skipped | override | refused."""
    run, a.checkpoint = Path(run), checkpoint
    plan, key = load_plan(run), admission_key(run, a, checkpoint)
    path, requester = admit_py(), os.environ.get("CLAUDE_SESSION_ID", "") or a.sid or ""
    spec = spec_file(a)
    prev = (receipts(run) or [{}])[-1]
    row = {"checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "checkpoint": checkpoint,
           "run_dir": str(run), "admit_py": str(path), "programs_dir": None, "ledger_rows": None, "bad_rows": None,
           "source_error": None, "key": key, "requester": requester, "id": None, "state": None, "verdict": None,
           "decided_by": None, "decision_ts": None, "filed": None, "changes": None, "ceiling": None, "ceiling_result": None,
           "spec_sha": hashlib.sha256(spec.read_bytes()).hexdigest() if spec.is_file() else None}

    def done(decision, why, lines, ceiling=None, clamp=False):
        nonlocal plan
        if clamp:
            plan = rd.apply_ceiling(run, ceiling, spec, row["id"])
            row["ceiling_result"] = plan.get("ceiling")
            c = plan.get("ceiling")
            admitted_tier = (ceiling or {}).get("review_tier")
            if row.get("subject_kind") == "spec" and admitted_tier in rd.TIER_ORDER and plan["tier"] in rd.TIER_ORDER:
                if rd.TIER_ORDER.index(plan["tier"]) > rd.TIER_ORDER.index(admitted_tier):
                    decision = "stop"
                    why = f"scope freeze: review tier {admitted_tier} -> {plan['tier']}"
                    lines.append(f'{why}. Restore the admitted scope or obtain a founder ruling and run: '
                                 f'python3 {path} ruling --id {row["id"]} --verdict amend --review-tier {plan["tier"]} '
                                 '--reason <absorb-or-split> --quote "<founder words>" --changes "<approved scope>"')
                    lines.append(EXPLAIN_FIRST)
            if c:
                lines.append(f"ceiling: tier {c['tier_before']} -> {c['tier_after']}, lanes {c['lanes_before']} -> {c['lanes_after']}"
                             + (f"; added {', '.join(c['added'])}" if c.get("added") else "")
                             + (f"; falsifier batches max {plan['budget']['falsifiersMax']}" if "falsifiersMax" in plan["budget"] else "")
                             + (f"; held by the floor ({c['floor_reason']})" if c.get("floor_reason") else "")
                             + (f"; {c['note']}" if c.get("note") else "") + (f"; {c['lanes_note']}" if c.get("lanes_note") else ""))
        append_receipt(run, dict(row, decision=decision, why=why))
        return decision, lines, plan

    if not path.is_file():
        return done("skipped", f"no admission layer at {path}", [f"admission: skipped (no admission layer at {path})"])
    # An override only reads (--no-file): its one write is the ruling, so a refused ruling leaves the ledger unchanged.
    rc, v, err = admit_call(path, "gate", ["--session", requester, "--ticket", key["ticket"], "--track", key["track"],
                                           "--kind", "review", *filing(run, a, plan),
                                           *(["--no-file"] if override is not None else [])])
    if v is None:
        why = f"refused: admit.py gate failed: {rc} {err}".rstrip()
        return done("refused", why, [why])
    row.update({k: v.get(k) for k in ("programs_dir", "ledger_rows", "bad_rows", "id", "state", "verdict", "decided_by",
                                      "decision_ts", "filed", "changes", "ceiling", "subject_kind")})
    if not v.get("ok"):
        row["source_error"] = v.get("source")
        return done("refused", v["output"][0], list(v["output"]))
    if v["source"] == "no_overseer":
        if override is not None:
            return done("refused", "override not needed", ["refused: override not needed (no Overseer program: the review proceeds)"])
        return done("skipped", "no Overseer program on this machine", ["admission: skipped (no Overseer program on this machine)"])
    if override is not None:
        if admits(v):
            return done("refused", "override not needed", [f"refused: override not needed ({v['id']} {v['state']}: the review proceeds)"])
        reason = "spec-review override" + (f"; census id {v['id']} keeps its own verdict" if v["rule"] == "standing" else "")
        target = ["--id", v["id"]] if v["rule"] == "id" else ["--new", "--ticket", key["ticket"], "--track", key["track"], "--kind", "review"]
        skip = getattr(a, "skip_pool", "") or None
        rc, out, err = admit_call(path, "ruling", ["--session", requester, "--verdict", "admit", "--quote", override, "--reason", reason,
                                                   *target, *(["--skip-pool", skip] if skip else [])])
        lines = (out or {}).get("output") or [f"refused: admit.py ruling failed: {rc} {err}"]
        if not (out or {}).get("ok"):
            return done("refused", lines[0], lines)
        row.update(id=lines[0].split()[0], state="ruled", verdict="admit", decided_by="founder", ceiling=None, changes=None,
                   decision_ts=row["checked_at"], override_of=v["id"], skip_pool=skip)
        return done("override", reason, [f"admission: founder override recorded as {row['id']} (ruling: admit"
                                         + (f", skip: {skip})" if skip else ")")], None, True)
    if admits(v):
        lines = ([f"admission: {v['id']} standing ruling ({v.get('rank')})", f"founder: \"{v.get('quote')}\""] if v["rule"] == "standing"
                 else [f"admission: {v['id']} {v['state']} by {v.get('decided_by')}"])
        if v.get("changes"):
            lines.append(f"{v['changes']} -- apply these to the spec before the review lanes run")
        if prev.get("decision_ts") and prev.get("decision_ts") != v.get("decision_ts") and v.get("changes"):
            lines.append(f"the verdict changed since {prev.get('checkpoint')}: reread the changes above")
        if v.get("ceiling"):
            lines.append(f"ceiling as decided: {json.dumps(v['ceiling'], sort_keys=True)}")
        return done("proceed", f"{v['id']} {v['state']}", lines, v.get("ceiling"), True)
    return done("stop", f"{v['id']} {v['state']}", stop_lines(v, run, a))


def admission_stop(run, lines, decision):
    """A stop or refusal is final for the run's later stages until a check proceeds (§2)."""
    st = load_state(run)
    st["admission"] = "stopped"
    save_state(run, st)
    (Path(run) / "prompts" / "why-gate.md").unlink(missing_ok=True)
    return rd.emit({"ok": False, "hardStop": True, "hardStopReasons": ["admission"], "admission": decision, "output": lines}, False)


def admission_clear(run):
    st = load_state(run)
    if st.pop("admission", None):
        save_state(run, st)


STOPPED = "the admission check stopped this run: rerun `stage.py why-gate` (or `prepare`) once the verdict lands"


# ---------------------------------------------------------------------------
# prepare / finish-prepare
# ---------------------------------------------------------------------------
def cmd_prepare(a):
    a.skill_dir = a.skill_dir or str(rd.SKILL_DIR)
    a.runtime = a.runtime or "claude"
    plan = load_plan(a.run)
    if done_scenario_errors(a.run):
        return rd.emit({"ok": False, "errors": done_scenario_errors(a.run)}, False)
    archived = latest_spec_review(a)
    joined = bool(getattr(a, "joined", False))
    if joined:  # D6: the joined-scope delta round is exempt from ROUND_CAP, but a spec gets only one
        a.prior = a.prior or (str(archived) if archived else None)
        if not a.prior:
            return rd.emit({"ok": False, "errors": ["--joined needs the spec's prior review (--prior <run>): a delta round reviews scope joined into an already-reviewed spec"]}, False)
        if joined_delta_used(a.prior) or (archived and joined_delta_used(archived)):
            return rd.emit({"ok": False, "hardStop": True, "hardStopReasons": ["joined-delta-used"],
                            "required": JOINED_DELTA_USED}, False)
    elif archived and review_round(archived) > ROUND_CAP:
        a.prior = str(archived)
    elif archived and not a.prior:
        return rd.emit({"ok": False, "errors": [f"spec already reviewed; rerun prepare with --prior {archived}"]}, False)
    rnd = (review_round(a.prior) - (1 if joined else 0)) if a.prior else 1  # a delta round does not count toward the cap
    if rnd > ROUND_CAP and not joined:
        harm = bool(rd.standing_harms(a.prior))
        if not harm or rnd > ROUND_CAP + 1:
            return rd.emit({"ok": False, "hardStop": True, "hardStopReasons": ["round-cap"] + ["legal"] * harm, "round": rnd,
                            "required": HARM_STANDS if harm else ROUND_CAP_REACHED}, False)
    gate = rd.read_json(why_path(a.run)) or {}
    if gate.get("status") not in ("pass", "skipped") and not a.prior:
        return rd.emit({"ok": False, "hardStop": True, "hardStopReasons": ["why-gate"], "verdict": gate.get("verdict", ""),
                        "required": WHY_REQUIRED if gate.get("status") == "stop" else "run `stage.py why-gate` (then its Workflow stage and `--check`) before prepare"}, False)
    decision, lines, plan = admission_gate(a.run, a, "prepare")
    if decision in ("stop", "refused"):
        return admission_stop(a.run, lines, decision)
    if not a.prior:
        light_review_budget(plan, "prepare")
    rc, init = sub(rd.cmd_init, run=a.run, spec=a.spec, root=a.root, sid=a.sid, runtime=a.runtime, skill_dir=a.skill_dir)
    if rc:
        return rd.emit(init, False)
    st = {"lanes": [], "miners": [] if a.prior else init["miners"], "carried": [], "prior": a.prior or None, "reviewPath": None, "prepare": "ok", "round": rnd,
          "specPath": str(spec_file(a).resolve()), **({"roundKind": "joined-delta"} if joined else {})}
    last = receipts(a.run)[-1]
    notes = [f"admission: {decision} {last['id']} {last['state']}", *lines, f"decisions mining: {init['decisionsNote']}",
             f"lane plan: tier {plan['tier']}, {plan['planned']} lanes from {', '.join(plan['files'])}"
             + (f"; over budget (advisory): {'; '.join(plan['overBudget'])}" if plan["overBudget"] else "")]
    if not a.prior and (foreign := spec_archives(a)[1]):
        notes.append(f"{len(foreign)} archived review(s) of this spec used another lane format and cannot seed fix verification: this is a fresh full round 1 ({foreign[-1]})")
    out = {"ok": True, "decisions": init["decisions"], "notes": notes}
    if a.prior:
        d = (build_joined_delta if joined else build_delta)(a.run, a.prior, plan)
        st.update({"rerun": d["rerun"], "carried": d["carried"], "why": d["why"], "reMode": d["mode"],
                   "specDelta": {"added": d["added"], "deleted": d["deleted"]}})
        notes.append(f"review round {rnd}{' + joined delta (outside the round cap)' if joined else ''}; spec delta +{d['added']}/-{d['deleted']} lines")
        notes.append(f"{d['mode']} re-review of {a.prior} ({d['editLines']} changed lines): re-run {len(d['rerun'])} lane(s), carried {len(d['carried'])}; changed sections: {len(d['changed'])}")
        out.update({"next": "finish-prepare", "delta": {k: d[k] for k in ("mode", "rerun", "carried", "why")}})
    else:
        out.update({"next": "prepare", "prepareArgs": miner_args(a.run, init["miners"])})
    save_state(a.run, st)
    return rd.emit(out)


def miner_args(run, miners):
    return {"stage": "prepare", "miners": miners, "turnCaps": rd.load_manifest(str(run)).get("agentTurnCaps", {})}


def cmd_finish_prepare(a):
    run = Path(a.run)
    plan, st = load_plan(run), load_state(run)
    if st.get("admission") == "stopped" or st.get("prepare") != "ok":
        return rd.emit({"ok": False, "hardStop": True, "hardStopReasons": ["admission"],
                        "errors": [STOPPED if st.get("admission") == "stopped" else "no successful `stage.py prepare` in state.json: run it first"]}, False)
    bad = {m: err for m in st.get("miners", []) if (err := rd.miner_error(run, m))}
    if "context-dossier-miner" in bad:
        return rd.emit({"ok": False, "errors": [f"{m}: {err}" for m, err in bad.items()], "relaunch": miner_args(run, list(bad)),
                        "next": "run Workflow with `relaunch`, then rerun finish-prepare"}, False)
    labels = st.get("rerun", [e["label"] for e in plan["run"]])
    if plan["tier"] == "light":
        light_review_budget(plan, "finish-prepare", labels)
        sp = spend_gate(run, "pre-review")
        light_review_budget(plan, "finish-prepare", labels, sp["total"])
    rc, lanes = sub(rd.cmd_lanes, run=a.run, spec=a.spec, lanes=",".join(labels))
    if rc:
        return rd.emit(lanes, False)
    st["lanes"] = lanes["lanes"]
    save_state(run, st)
    by = {e["label"]: e for e in plan["run"]}
    notes = [f"{l}: {st['why'][l]}" for l in st.get("carried", []) if l in st.get("why", {})]
    notes += [f"{m}: {err}; reviewers lose the decisions cross-check (non-blocking)" for m, err in bad.items()]
    return rd.emit({"ok": True, "carried": st.get("carried", []),
                    "reviewLanes": [lane_meta(by[l], a.wiring_type) for l in lanes["lanes"]],
                    "skipped": [f"{s['label']}: {s['reason']}" for s in plan["skipped"]], "notes": notes})


# ---------------------------------------------------------------------------
# post-review
# ---------------------------------------------------------------------------
def cmd_post_review(a):
    run = Path(a.run)
    plan, st = load_plan(run), load_state(run)
    stop = quota_gate(run, "post-review")
    if stop:
        return quota_emit(stop)
    by = {e["label"]: e for e in plan["run"]}
    restore_legal(run, int(st.get("round") or 1))
    why = lane_failures(run, st["lanes"])
    present = [l for l in st["lanes"] if l not in why]
    # One relaunch each; after that a lane the review can complete without is reported FAILED, a required one still blocks.
    failed = [l for l in why if required(by[l], plan) or l not in st.get("relaunched", [])]
    if failed:
        if plan["tier"] == "light":
            sp = spend_gate(run, "pre-review-relaunch")
            light_review_budget(plan, "review relaunch", failed, sp["total"])
        st["relaunched"] = sorted({*st.get("relaunched", []), *failed})
        save_state(run, st)
        return rd.emit({"ok": False, "failed": failed, "errors": [f"{l}: FAILED ({why[l]})" for l in failed],
                        "relaunch": {"stage": "review", "lanes": [lane_meta(by[l]) for l in failed]},
                        "next": "run Workflow with `relaunch`, then rerun post-review"}, False)
    notes = [f"{l}: FAILED after a relaunch ({err}); the report lists it as FAILED" for l, err in why.items()]
    if not st.get("prior") and "spec-drift-scout" in present and "driftBriefs" not in st:
        rc, d = sub(rd.cmd_drift_briefs, run=a.run, spec=a.spec)
        if rc:
            return rd.emit(d, False)
        st["driftBriefs"], st["driftDropped"] = d["briefs"], d["dropped"]
        if d["dropped"]:
            notes.append(f"drift investigators: {d['dropped']} candidate(s) beyond the cap of 5 were not investigated (user decision needed)")
    briefs = st.get("driftBriefs", [])
    lanes = present + st["carried"] + [b for b in briefs if has_envelope(run, b)]
    rc, chk = sub(rd.cmd_check_envelopes, run=a.run, lanes=",".join(lanes))
    unanswered, invalid = chk.get("unanswered", {}), chk.get("invalid", [])
    sp = spend_gate(run, "post-review")
    note = spend_note(sp, "post-review")
    if note:
        notes.append(note)
    todo_briefs = [b for b in briefs if not has_envelope(run, b)]
    dropped = []
    if plan["tier"] == "light" and not a.final and (todo_briefs or unanswered):
        kinds = ["opus"] * len(todo_briefs) + [reservation(by[l]) for l in unanswered]
        light_budget(plan, "review repair", [*kinds, "merge", "report"], sp["total"])
    elif sp["stop"]:
        dropped = [b for b in todo_briefs]
        todo_briefs = []
        for l in list(unanswered):
            if not protected(by[l], plan):
                dropped.append(l)
        notes.append("not launched at the ceiling stop: " + (", ".join(dropped) or "nothing pending"))
        note_stopped(run, dropped)
    repair = [{**lane_meta(by[l]), "questions": qs} for l, qs in unanswered.items() if l not in dropped]
    pending = bool(todo_briefs or repair)
    if a.final and (invalid or [l for l in unanswered if l not in dropped]):
        return rd.emit({"ok": False, "errors": chk.get("errors", []), "notes": notes}, False)
    if a.final:
        notes += [f"{b}: FAILED (drift investigator left no envelope); its candidate stays uninvestigated" for b in todo_briefs]
    st["dropped"] = sorted({*st.get("dropped", []), *dropped})
    save_state(run, st)
    out = {"ok": True, "needReview2": pending and not a.final, "briefs": todo_briefs, "repair": repair, "dropped": dropped,
           "notes": notes + [f"envelope missing: {m}" for m in chk.get("missing", [])], "spend": spend_brief(sp)}
    if repair or todo_briefs:
        out["review2Args"] = {"stage": "review2", "briefs": [{"label": b} for b in todo_briefs], "repair": repair}
    if not pending or a.final:
        rc, s = sub(rd.cmd_summary, run=a.run, lanes=",".join(lanes), planned=",".join(by), before_verdicts=True)
        out.update({"counts": s.get("raw"), "hardStop": s.get("hardStop", False), "hardStopReasons": s.get("hardStopReasons", [])})
        if s.get("hardStop"):
            out["notes"].append(hard_note(s["hardStopReasons"], int(st.get("round") or 1)))
    return rd.emit(out)


# ---------------------------------------------------------------------------
# synth-prep: required lanes, envelope check, merge check
# ---------------------------------------------------------------------------
def cmd_synth_prep(a):
    run = Path(a.run)
    plan, st = load_plan(run), load_state(run)
    stop = quota_gate(run, "synth-prep")
    if stop:
        return quota_emit(stop)
    planned = [e["label"] for e in plan["run"]]
    why = lane_failures(run, planned)
    lost = [e for e in plan["run"] if e["label"] in why and required(e, plan)]
    if lost:
        return rd.emit({"ok": False, "failed": [e["label"] for e in lost],
                        "errors": [f"{e['label']}: required lane has no usable result ({why[e['label']]}); the review is incomplete" for e in lost],
                        "relaunch": {"stage": "review", "lanes": [lane_meta(e) for e in lost]},
                        "next": "run Workflow with `relaunch`, then rerun post-review and synth-prep"}, False)
    notes = [f"{l}: FAILED ({err})" for l, err in why.items()]
    sp = spend_gate(run, "synth-prep")
    sn = spend_note(sp, "synth-prep")
    if sn:
        notes.append(sn)
    ok = [l for l in planned if l not in why]
    rc, chk = sub(rd.cmd_check_envelopes, run=a.run, lanes=",".join(ok))
    gaps = chk.get("unanswered", {})
    notes += [f"{l}: assigned question(s) left unanswered at the ceiling stop: {', '.join(qs)}" for l, qs in gaps.items() if l in st.get("dropped", [])]
    broken = chk.get("invalid", []) + [f"{l}: unanswered {qs}" for l, qs in gaps.items() if l not in st.get("dropped", [])]
    if broken:
        return rd.emit({"ok": False, "errors": [f"envelope contract failed: {'; '.join(broken)}"], "notes": notes}, False)
    st["synth"] = {"ok": ok, "failed": list(why), "notes": notes}
    save_state(run, st)
    rc, mc = sub(rd.cmd_merge_check, run=a.run, lanes=",".join(ok))
    if not mc.get("ok"):
        light_budget(plan, "finding merge", ["merge", "report"], sp["total"])
    out = {"ok": True, "lanesOk": ok, "failedLanes": list(why), "notes": notes, "spend": spend_brief(sp), "mergeNeeded": not mc.get("ok"),
           "mergeArgs": {"stage": "merge", "ok": ok, "indexPath": mc.get("indexPath") or str(run / "merge-index.txt"), "totalIds": mc.get("totalIds", 0)}}
    if mc.get("ok"):
        out["notes"].append(f"merge: {mc['totalIds']} CRITICAL/MAJOR ids -> {mc['clusters']} F-N units")
    return rd.emit(out)


# ---------------------------------------------------------------------------
# falsify-prep / falsify-check
# ---------------------------------------------------------------------------
def cmd_falsify_prep(a):
    run = Path(a.run)
    plan, st = load_plan(run), load_state(run)
    stop = quota_gate(run, "falsify-prep")
    if stop:
        return quota_emit(stop)
    light_budget(plan, "falsifier plan", [])
    ok = st["synth"]["ok"]
    rc, mc = sub(rd.cmd_merge_check, run=a.run, lanes=",".join(ok))
    if not mc.get("ok"):
        st["mergeAttempts"] = st.get("mergeAttempts", 0) + 1
        save_state(run, st)
        if st["mergeAttempts"] > 2:
            return rd.emit({"ok": False, "errors": [f"finding merge failed validation after 2 repairs: {'; '.join(mc.get('errors', []))}"]}, False)
        if plan["tier"] == "light":
            sp = spend_gate(run, "pre-merge-repair")
            light_budget(plan, "finding merge repair", ["merge", "report"], sp["total"])
        return rd.emit({"ok": True, "mergeNeeded": True, "mergeArgs": {"stage": "merge", "ok": ok, "indexPath": mc.get("indexPath") or str(run / "merge-index.txt"),
                                                                       "totalIds": mc.get("totalIds", 0), "repairErrors": mc.get("errors", [])}})
    notes = [f"merge: {mc['totalIds']} CRITICAL/MAJOR ids -> {mc['clusters']} F-N units"]
    sp = spend_gate(run, "falsify-prep")
    sn = spend_note(sp, "falsify-prep")
    if sn:
        notes.append(sn)
    units = (rd.read_json(run / "merged.json", {}) or {}).get("units") or []
    skipped = []
    if sp["stop"]:
        for u in units:
            if u.get("falsify") and u["severity"] != "CRITICAL":
                u["falsify"], u["stopSkipped"] = False, True
                skipped.append(u["id"])
        if skipped:
            rd.write(run / "merged.json", json.dumps({"units": units}, indent=1))
            note_stopped(run, [f"falsify:{i}" for i in skipped])
            notes.append(f"MAJOR unit(s) {', '.join(skipped)} not falsified at the ceiling stop (CRITICAL falsification is exempt)")
    mode = rd.falsifier_mode(run)
    corroborated = [u["id"] for u in units if not u.get("falsify") and not u.get("stopSkipped")] if mode == "uncorroborated" else []
    if corroborated:
        notes.append(f"{len(corroborated)} MAJOR unit(s) corroborated by a second lane skip the falsifier: {', '.join(corroborated)}")
    rc, fp = sub(rd.cmd_falsify_plan, run=a.run, lanes=",".join(ok), spec=a.spec, max_batches=str(a.max_batches or 6), dry=False)
    if rc:
        return rd.emit(fp, False)
    notes.append(f"falsifier plan: {fp['totalUnits']} units ({fp['totalIds']} ids) in {len(fp['plan'])} batches")
    if fp["unfalsified"]:
        named = rd.unfalsified_units(rd.load_units(run))
        notes.append("falsifiers_max 0: UNFALSIFIED (not confirmed): " + ", ".join(f"{u['id']} [{u['severity']}]" for u in named))
    st["falsifyBatches"] = fp["plan"]
    st["falsifyIds"] = fp["totalIds"]
    save_state(run, st)
    return rd.emit({"ok": True, "mergeNeeded": False, "falsifyNeeded": bool(fp["plan"]), "unfalsified": fp["unfalsified"], "notes": notes, "spend": spend_brief(sp),
                    "falsifyArgs": {"stage": "falsify", "batches": [{"batch": b["batch"], "prompt": b["prompt"]} for b in fp["plan"]]}})


def completion_rules(run, P, st, labels):
    """S1-S7 writer lines: done scenario, review round and spec delta, cut list, primitive map."""
    out = [f'- The report opens, right after the title, with "### {vrr.ABOUT_TITLE}": exactly three lines, '
           + ", ".join(f'"- {label}: <plain sentence>"' for label in vrr.ABOUT_LINES)
           + ". Write them for a founder who has never seen the spec or the ticket: no finding or ticket ids, no file paths, no code or internal names, and no unexplained term.",
           "- Anything handed to the founder must make sense without the spec: each Founder decisions owed row uses | D-ID | Decision | In plain words | Recommended answer | Blocks |, "
           "where In plain words says what the question is about, what each choice changes and for whom, with no ids, paths or code names. "
           "Each Consensus and Single-Lane finding, HARD STOP banner and Founder override line says in its first sentence what goes wrong and for whom, before any mechanism."]
    done = done_scenario(run)
    if P["tier"] in ("standard", "critical"):
        out.append(f"- Header, right under the Spec line (which follows the opening section): ### Done scenario: {done}")
    out.append('- "### Cut from this spec" (mandatory, before Follow-on dispositions): scope this spec should remove to reach the smallest working feature; one line each "- <item to cut> -> <existing tracker id | dropped>"; at least one line.')
    out.append("- Carried obligations names at most 5 distinct must-fix finding ids, each blocking the acceptance path or breaking a one-way-door rule; a 6th+ needs a 'Founder override: <reason>' line; everything else (ADR advisories included) goes under Noted, not owed.")
    if rd.LEGAL_LANE in labels:
        out.append(f"- {rd.LEGAL_LANE} findings are HARM (CRITICAL), WORDS (MAJOR) or LEGAL (MINOR), and never go under Noted, not owed. "
                   "Every surviving WORDS finding is owed work outside the cap of 5: its own Carried obligations row, ID cell with its F-N and LEG ids, "
                   "Obligation cell starting 'WORDS: ' then the page, the old sentence and the exact new sentence (and, when the change is material, "
                   "that notice goes out first), Scope NOW, no Repro needed. A unit another lane also raised is an ordinary must-fix row. "
                   f"Print every LEGAL finding with its id under '### {vrr.LEGAL_TITLE}', plus each WORDS sentence that gives customers less, described there without its id; omit the section when both are empty.")
    rnd = int(st.get("round") or 1)
    joined = st.get("roundKind") == "joined-delta"
    out.append(f"- Header, under the Done scenario line (or the Spec line): ### Review round: {rnd}" + (" (joined delta)" if joined else ""))
    delta = st.get("specDelta")
    if (rnd >= 2 or joined) and delta:
        a_, d_ = delta["added"], delta["deleted"]
        out.append(f"- Under it: ### Spec delta: +{a_}/-{d_} lines, <N> NOW items added (N = NOW Carried obligations rows whose ids are new this round)."
                   + (f" {a_} > 2x{d_}: when N is 0, end the line with ' — scope-growth' and add a Founder decisions owed row 'scope-growth: keep or cut the +{a_} lines' recommending the cut to the done scenario." if a_ > 2 * d_ else ""))
    if st.get("prior"):
        out.append(f"- For fix verification, read the prior report at {st['prior']}/review-report.md. Preserve its acceptance criteria, proofs and in-force rulings, updated only where a fix changes them.")
    if "primitive-reuse-auditor" in labels:
        out.append('- "### Primitive map" reproduces the primitive-reuse-auditor\'s map as | Capability | Existing primitive (file:line) | Verdict | Reason if NEW | (Verdict REUSE, EXTEND or NEW; NEW rows state why no existing primitive can express it).')
    return out


def report_prompt(run, plan, st, sp, a):
    synth = st["synth"]
    P = plan
    carried = set(st.get("carried", []))
    gone = set(synth["failed"])
    rows = []
    for e in P["run"]:
        status = ("FAILED (no usable result)" if e["label"] in gone
                  else f"carried forward (inputs unchanged; prior run {st['prior']})" if e["label"] in carried else "run")
        rows.append(f"| {e['label']} | {status} | {e['agentType']}{' / ' + e['model'] if e.get('model') else ''} |")
    rows += [f"| {s['label']} | SKIPPED ({s['reason']}) | - |" for s in P["skipped"]]
    ran = [e for e in P["run"] if e["label"] not in gone]
    mode = P["budget"]["falsifier"]
    labels = [e["label"] for e in ran]
    spend_line = (f"- spend: {sp['total']} tokens = {sp['ratio']}x the {sp['tokenCeiling']} ceiling"
                  + ("; CEILING REACHED" if sp["warn"] else "") + ("; STOP LAUNCHING NEW LANES (>= 1.5x): not launched: " + (", ".join(rd.read_json(Path(run) / 'lane-spend.json', {}).get('stoppedLanes', [])) or "nothing pending") if sp["stop"] else ""))
    plan_block = [
        f"### Lane plan: tier {P['tier']} (profile {P['profile']}) — planned {P['planned']} lanes, ran {len(ran)}; advisory budget: max {P['budget']['maxLanes']} lanes, token ceiling {P['budget']['tokenCeiling']}, falsifier scope {mode}. Manifest files: {', '.join(P['files'])}.",
        *[f"- over budget (advisory): {w}" for w in P["overBudget"]],
        spend_line,
        *[f"- {e['label']}: {P['laneReasons'][e['label']]}" for e in P["run"]],
    ]
    scope = {"all": "every CRITICAL/MAJOR", "uncorroborated": "every CRITICAL plus each MAJOR unit only one lane raised (a MAJOR a second lane also raised is corroborated and skips the falsifier)",
             "critical": "CRITICAL only", "off": "none"}[mode]
    rc, summ = sub(rd.cmd_summary, run=str(run), lanes=",".join(synth["ok"]), planned=",".join(labels))
    universe = len(rd.all_critical_major(run, rd.expand_labels(run, synth["ok"]), scoped=True))
    n = summ["falsifierDispatched"]
    capped = rd.unfalsified_units(rd.load_units(run))
    fals_line = rd.falsifier_line(run, n, universe, summ["refuted"])
    manifest_labels = [e["label"] for e in P["run"]] + [s["label"] for s in P["skipped"]]
    skipped_labels = [s["label"] for s in P["skipped"]]
    st["manifestLabels"], st["skippedLabels"] = manifest_labels, skipped_labels
    lines = [
        "ROLE: synthesis-writer",
        f"You write the final spec-review report. Write it to {run}/review-report.md following the template {rd.SKILL_DIR}/report-template.md exactly (section order, one canonical Falsifier wave line, F-N ids assigned once). Do not read the spec's design discussion; read evidence only.",
        f"Spec: {a.spec}. Tier: {P['tier']} (profile {P['profile']}). Run dir: {run}. Investigation brief: {a.investigation or 'none (no investigation Workflow ran)'}.",
        f"Inputs: every {run}/envelopes/*.json (ids + severities per lane); full findings in {run}/lanes/*.md; the merged units in {run}/merged.json (use its F-N ids and member lists as the report's F-N ids); falsifier verdicts per F-N in {run}/falsifiers/F-*.json (+ batch-*.md reasoning; a unit's verdict is every member's verdict)"
        + ("." if sp["stop"] else f"; ground truth in {run}/dossier.md and {run}/decisions.json; LEARNINGS paths (read the parts that apply; never edit): {run}/inputs/learnings.txt lists them."),
        "Cost (every turn re-reads your whole context): Read each input file ONCE with Read, never several files through one Bash cat (an oversized output is persisted and read again). "
        "Do not read this skill's scripts, validators or tests: the hard rules below are the whole contract, and report-check validates the report after you."
        + (" SPEND STOP is in force: read the envelopes, merged.json, falsifier verdicts and lane files only; skip the dossier, decisions and LEARNINGS." if sp["stop"] else ""),
        "Hard rules the pipeline checks mechanically after you finish:",
        f"- EVERY CRITICAL/MAJOR id in ANY envelope appears in review-report.md, each on a line carrying its verdict word (REFUTED or SURVIVES from its falsifier verdict; SURVIVES-BUT-FIX-REJECTED and NEEDS-LIVE-EVIDENCE count as SURVIVES with the note). Keep each lane's own ids (EC-N, Sec-N, Obs-N, LE-N, DRIFT-N, COMP-N ...). Consensus and single-lane entries get an F-N id AND list the lane ids they merge.",
        "- Right after the Profile line reproduce this block VERBATIM (it carries the planned-vs-actual lane count, the spend against the ceiling and the per-lane reasons):", *plan_block,
        f"- Falsifier scope at this tier is {mode} ({scope}). A CRITICAL/MAJOR id outside that scope was not falsified: its report line carries the verdict word SURVIVES with the note \"(not falsified at tier {P['tier']}: <corroborated by lane X | outside scope | ceiling stop>)\".",
        f"- The falsifier line is exactly: ### Falsifier wave: {fals_line}",
        "- Read the Fix policy in " + str(rd.SKILL_DIR / "SKILL.md") + " before classifying findings.",
        "- REFUTED findings go to the Resolved section with the refuting evidence; an unrefuted CRITICAL keeps its severity (no downgrade without a REFUTED verdict).",
        '- Apply SKILL.md Step 5c. Put unsupported or out-of-scope observations in "### Noted, not owed" with their ids, verdicts and reasons. For an unresolved claim on the acceptance path or an in-force rule, name an Unknowns probe before build.',
        '- "### Carried obligations" uses | ID | Obligation | Scope | Proof | Repro | Owner | Close-by | for owed CRITICAL/MAJOR findings and UX acceptance. Use Scope NOW. Cite the failing acceptance test or probe and file:line, or "in-force rule: <citation and conflict>" with file:line. See the template for proof rows, tier requirements and the NOW cap.',
        '- "### Follow-on dispositions" uses | # | Candidate | Class | Evidence | Disposition | with IN, PROBE or NOTED. Use "no candidates: <classes checked>" for an empty census. Record Unknowns and Founder decisions owed using the template.',
        *completion_rules(run, P, st, labels),
        "- Lanes marked 'carried forward' retain their prior evidence and verdicts. Preserve the prior proof obligations for applied fixes in the final report.",
        '- The Lane manifest section reproduces this table verbatim (a lane with status FAILED keeps that status, and its verdict line says "FAILED: no result"):',
        "| Lane | Status | Agent / model |", "|---|---|---|", *rows,
    ]
    if capped:
        lines.append("- The admission ceiling falsifiers_max 0 left the findings below with NO falsifier verdict. This OVERRIDES every rule above and the template for their ids: "
                     "copy each status line verbatim under a '### Unfalsified findings' heading for owed units or '### Noted, not owed' for the others. Give owed units their own Carried obligations row (never shared with another finding) "
                     "whose ID cell lists all its ids and whose Obligation cell is copied verbatim. Their ids appear NOWHERE else in the report: "
                     "no finding table, consensus list, lane section, summary, decision or follow-on row.")
        for u in capped:
            lines += [rd.unfalsified_line(u), f"  Carried row: | {', '.join([u['id'], *u['members']])} | {rd.unfalsified_obligation(u)} | NOW | <proof> | <repro> | <owner> | <YYYY-MM-DD> |"]
    if summ["hardStop"]:
        lines.append(f"- HARD STOP: right after the '{vrr.ABOUT_TITLE}' section, before the Spec line, put a bold HARD STOP banner: {hard_text(summ['hardStopReasons'])}{hard_action(summ['hardStopReasons'], int(st.get('round') or 1))}.")
    every = [e["label"] for e in P["run"] if e.get("reportEveryFinding")]
    if every:
        lines.append(f"- EVERY finding id of ANY severity and EVERY research_handoffs id in the envelopes of {', '.join(every)} appears in review-report.md, in that lane's own template section. Its ELEVATE items are a decision surface, never auto-applied; its hand-offs are listed for the main loop to send to the investigation skill.")
    lines += ["- No placeholder text may remain: no double-brace tokens, no angle-bracket FOCUS tokens, no ALL_CAPS angle-bracket tokens.", "Reply via StructuredOutput with the path only."]
    return "\n".join(lines), summ


def cmd_falsify_check(a):
    run = Path(a.run)
    plan, st = load_plan(run), load_state(run)
    stop = quota_gate(run, "falsify-check")
    if stop:
        return quota_emit(stop)
    if plan["tier"] == "light":
        sp = spend_gate(run, "falsify-check")
        light_budget(plan, "report writer", ["report"], sp["total"])
    ok = st["synth"]["ok"]
    rc, s = sub(rd.cmd_summary, run=a.run, lanes=",".join(ok), planned=",".join(e["label"] for e in plan["run"]))
    notes = []
    if s["missingVerdicts"]:
        if st.get("falsifyRetried"):
            return rd.emit({"ok": False, "errors": [f"falsifier verdict missing for {s['missingVerdicts']}"]}, False)
        st["falsifyRetried"] = True
        save_state(run, st)
        redo = [b for b in st["falsifyBatches"] if any(i in s["missingVerdicts"] for i in b["ids"])]
        return rd.emit({"ok": True, "redo": True, "falsifyArgs": {"stage": "falsify", "batches": [{"batch": b["batch"], "prompt": b["prompt"]} for b in redo]},
                        "notes": [f"falsifier retry for batch(es) {', '.join(str(b['batch']) for b in redo)}: missing {', '.join(s['missingVerdicts'])}"]})
    total = len(rd.falsified_ids(run, rd.expand_labels(run, ok)))
    if s["falsifierDispatched"] != total:
        return rd.emit({"ok": False, "errors": [f"verdicts-per-id mismatch ({s['falsifierDispatched']} ids with verdicts vs {total})"]}, False)
    notes.append(f"falsifier wave: {len(st.get('falsifyBatches', []))} batches, {total} ids, {s['refuted']} ids REFUTED")
    unfalsified = [u["id"] for u in rd.unfalsified_units(rd.load_units(run))]
    if unfalsified:
        notes.append(f"falsifiers_max 0: UNFALSIFIED (not confirmed): {', '.join(unfalsified)}")
    if plan["tier"] != "light":
        sp = spend_gate(run, "falsify-check")
    st["reviewPath"] = a.review_path or None
    brief, summ = report_prompt(run, plan, st, sp, a)
    brief_path = run / "prompts" / "synthesis-writer.md"
    rd.write(brief_path, brief + "\n")
    save_state(run, st)
    if summ["hardStop"]:
        notes.append(f"HARD STOP surfaced in review-report.md ({', '.join(summ['hardStopReasons'])}){hard_action(summ['hardStopReasons'], int(st.get('round') or 1))}")
    report_args = {"stage": "report", "briefPath": str(brief_path), "turnCaps": rd.load_manifest(str(run)).get("agentTurnCaps", {})}
    if plan["tier"] == "light":
        report_args["singleAttempt"] = True
    return rd.emit({"ok": True, "redo": False, "reportArgs": report_args, "counts": {"raw": s["raw"], "surviving": s["surviving"], "refuted": s["refuted"], "falsifierDispatched": total, "unfalsified": unfalsified},
                    "hardStop": s["hardStop"], "hardStopReasons": s["hardStopReasons"], "notes": notes, "spend": spend_brief(sp)})


# ---------------------------------------------------------------------------
# archive: a run dir lives in a session scratchpad, which a later session cannot read. Without a durable
# copy a re-review after fixes cannot pass --prior and pays for a full review again.
# ---------------------------------------------------------------------------
ARCHIVE_ENV = "SPEC_REVIEW_ARCHIVE"


def archive_base():
    return Path(os.environ.get(ARCHIVE_ENV) or Path.home() / ".claude" / "spec-review" / "runs")


def spec_archives(a):
    """Archived runs of this spec: (usable as a prior round, planned by another lane format)."""
    spec = spec_file(a).resolve()
    archive = archive_base().resolve() / spec.stem
    matches = []
    for path in archive.glob("*/state.json"):
        state = load_state(path.parent)
        review = state.get("reviewPath")
        if state.get("specPath") == str(spec) or (review and Path(review).resolve() == spec.with_suffix(".review.md")):
            matches.append(path.parent)
    foreign = [m for m in matches if rd.foreign_lanes(rd.read_json(m / "plan.json", {}) or {})]
    return [m for m in matches if m not in foreign], foreign


def latest_spec_review(a):
    """Find a completed review of this spec so omitting or backdating --prior cannot reset its rounds."""
    return max(spec_archives(a)[0], key=review_round, default=None)


def archive_run(run, review_path):
    """Copy the whole run dir to <base>/<spec stem>/<run name> and return that path (the next --prior)."""
    run = Path(run).resolve()
    name = Path(review_path).name if review_path else ""
    spec = load_state(run).get("specPath")
    stem = Path(spec).stem if spec else (name.removesuffix(".review.md") if name.endswith(".review.md") else Path(name).stem or "unnamed")
    dest = archive_base().resolve() / stem / run.name
    if dest != run:
        shutil.copytree(run, dest, dirs_exist_ok=True)
    return dest


def cmd_report_check(a):
    run = Path(a.run)
    st = load_state(run)
    flags = SimpleNamespace(run=a.run, lanes=",".join(st["synth"]["ok"]), manifest=",".join(st["manifestLabels"]),
                            skipped=",".join(st["skippedLabels"]))
    rc, out = sub(rd.cmd_check_report, **vars(flags))
    if rc == 0:
        sp = spend_gate(run, "final")
        out["spend"] = spend_brief(sp)
        out["spendPath"] = str(run / "lane-spend.json")
        note = spend_note(sp, "final")
        if note:
            out["spendNote"] = note
        st["archivePath"] = str(archive_run(run, st.get("reviewPath")))
        if st.get("reviewPath"):  # D3: commit a short verdict; the full report stays in the archive
            full = Path(st["archivePath"]) / "review-report.md"
            rd.write(st["reviewPath"], vrr.verdict(full.read_text(encoding="utf-8"), full))
        save_state(run, st)
        rd.write(Path(st["archivePath"]) / "state.json", json.dumps(st, indent=1))
        out["archivePath"] = st["archivePath"]
        out["about"] = vrr.section_block((run / "review-report.md").read_text(encoding="utf-8"), vrr.ABOUT_TITLE).strip()
        out["notes"] = out.get("notes", []) + [f"run archived: a re-review after fixes passes `--prior {st['archivePath']}`"]
    return rd.emit(out, rc == 0)


# ---------------------------------------------------------------------------
# mark-applied
# ---------------------------------------------------------------------------
def cmd_mark_applied(a):
    p = Path(a.run) / "merged.json"
    data = rd.read_json(p)
    if not isinstance(data, dict):
        return rd.emit({"ok": False, "errors": ["merged.json missing: no review has merged findings in this run dir"]}, False)
    want = set(rd.csv(a.ids))
    status = a.status.lower() not in ("false", "no", "0")
    known = {u["id"] for u in data["units"]}
    if want - known:
        return rd.emit({"ok": False, "errors": [f"unknown merged finding id(s) {sorted(want - known)}"]}, False)
    for u in data["units"]:
        if u["id"] in want:
            u["applied"] = status
    rd.write(p, json.dumps(data, indent=1))
    archived = (load_state(a.run) or {}).get("archivePath")
    if archived and Path(archived).is_dir():
        rd.write(Path(archived) / "merged.json", json.dumps(data, indent=1))
    tally = {"applied": 0, "notApplied": 0, "unmarked": 0}
    for u in data["units"]:
        tally["unmarked" if u.get("applied") is None else "applied" if u["applied"] else "notApplied"] += 1
    return rd.emit({"ok": True, **tally})


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub_ = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, *flags, **bools):
        p = sub_.add_parser(name)
        p.add_argument("--run", required=True)
        for f in flags:
            p.add_argument(f"--{f}", default="")
        for b in bools:
            p.add_argument(f"--{b}", action="store_true")
        p.set_defaults(fn=fn)
        return p

    why = add("why-gate", cmd_why_gate, "spec", "root", "ticket", "track", "sid", "docs-only", check=True)
    why.add_argument("--admission-override", default=None)
    why.add_argument("--skip-pool", default="", choices=("customer-broken", "money"))
    add("prepare", cmd_prepare, "spec", "root", "ticket", "track", "sid", "runtime", "skill-dir", "prior", joined=True)
    add("finish-prepare", cmd_finish_prepare, "spec", "wiring-type")
    add("post-review", cmd_post_review, "spec", final=True)
    add("synth-prep", cmd_synth_prep, "spec")
    add("falsify-prep", cmd_falsify_prep, "spec", "max-batches")
    add("falsify-check", cmd_falsify_check, "spec", "investigation", "review-path")
    add("report-check", cmd_report_check)
    add("mark-applied", cmd_mark_applied, "ids", "status")
    add("quota-clear", cmd_quota_clear, "after")
    add("spend", cmd_spend, "checkpoint", "sid", "wf-dirs")
    a = ap.parse_args(argv)
    if hasattr(a, "status") and not a.status:
        a.status = "true"
    try:
        return a.fn(a)
    except rd.StageError as e:
        return rd.emit({"ok": False, "errors": [str(e)]}, False)


if __name__ == "__main__":
    sys.exit(main())
