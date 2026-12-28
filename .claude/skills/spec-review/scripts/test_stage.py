#!/usr/bin/env python3
"""Tests for stage.py: the Bash gates the main loop runs between Workflow stages (prepare, miner
and lane relaunch, delta re-review, uncorroborated falsifier scope, spend ceiling, applied flag)."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lane_spend  # noqa: E402
import run_dir  # noqa: E402
import stage  # noqa: E402

# The admission check must never reach a real admit.py or programs dir from this suite: an absent admit.py fails
# open (receipt `skipped`), and the programs dir is a throwaway. test_admission_gate.py sets both per test.
os.environ["SPEC_REVIEW_ADMIT_PY"] = str(HERE / "no-admit-py-in-this-suite")
os.environ["WORK_STATE_PROGRAMS"] = tempfile.mkdtemp(prefix="stage-test-programs-")

MANIFEST = run_dir.load_manifest()
SPEC_V1 = "# Title\n\n## 1. Intro\nintro text\n\n## 2. Design\nthe design\n\n## 3. Rollout\nroll out\n"
SPEC_V2 = SPEC_V1.replace("the design", "the NEW design")
QUESTIONS = [{"id": f"Q{i}", "lane": tag, "text": f"question {i}?"} for i, tag in
             enumerate(["completeness", "codebase", "edge-case", "edge-case", "security", "observability", "architecture", "adversarial"], 1)]
LIVE = {"liveSurface": "edits apps/backend/src/x.ts:12"}
LIVE_Q = {"id": "Q9", "lane": "live-evidence", "text": "question 9?"}
SYS1_Q = {"id": "Q10", "lane": "system1", "text": "question 10?"}
GOOD_DOSSIER = "# Dossier\n" + "ground-truth fact line\n" * 100


def call(mod, *argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = mod.main(list(argv))
    return rc, json.loads(buf.getvalue().strip().splitlines()[-1])


def rcall(*argv):
    return call(run_dir, *argv)


def scall(*argv):
    return call(stage, *argv)


def gates(**fired):
    return {g: {"run": g in fired, "reason": (fired[g] + " (apps/x/y.ts:1)") if g in fired else "n/a"} for g in MANIFEST["gates"]}


CONTEXT = ("Goal: g\nTrigger: t\nTarget outcome: o\nScope boundaries: s\nSmallest working feature: f\n"
           "Done scenario: `pytest tests/e2e/test_f.py` on the test org -> the row reaches status=done\n")


def new_run(tmp, tier="standard", name="run", spec=SPEC_V1, fired=None, repo="cynap-monorepo-next", add=(), **scope):
    run, root = Path(tmp) / name, Path(tmp) / "root"
    root.mkdir(exist_ok=True)
    (root / "spec.md").write_text(spec)
    frame = Path(tmp) / f"{name}-frame.json"
    frame.write_text(json.dumps({"repo": repo, **({"floorDomain": "test floor"} if tier == "critical" else {}), **scope, "gates": gates(**(fired or {})), "lanePlan": {"tier": tier, "add": list(add), "drop": [], "reasons": {l: "test fixture adds it" for l in add}}}))
    rc, out = rcall("plan", "--run", str(run), "--root", str(root), "--input", str(frame), "--spec", str(root / "spec.md"))
    assert rc == 0, out
    for d in ("inputs", "envelopes", "lanes", "prompts", "falsifiers"):
        (run / d).mkdir(parents=True, exist_ok=True)
    (run / "inputs" / "root.txt").write_text(str(root))
    (run / "inputs" / "context.md").write_text(CONTEXT)
    (run / "inputs" / "why-gate.json").write_text(json.dumps({"status": "skipped", "reason": "test fixture: the Why gate has its own tests"}))
    return run, root


def prepare(run, root, *extra):
    return scall("prepare", "--run", str(run), "--spec", "spec.md", "--root", str(root), "--sid", "", *extra)


def write_miner(run, dossier=GOOD_DOSSIER, questions=QUESTIONS, decisions=True):
    """What the native miners leave on disk: dossier.md + questions.json, and decisions.json."""
    (run / "dossier.md").write_text(dossier)
    (run / "questions.json").write_text(json.dumps(questions))
    if decisions:
        (run / "decisions.json").write_text(json.dumps({"decisions": []}))


def envelope(run, label, findings, answered=(), **extra):
    (Path(run) / "envelopes" / f"{label}.json").write_text(json.dumps(
        {"lane": label, "verdict": "", "answered_questions": list(answered),
         "findings": [{"id": i, "severity": s, "title": "t " + i} for i, s in findings], **extra}))


def full_prepare(run, root, questions=QUESTIONS):
    prepare(run, root)
    write_miner(run, questions=questions)
    rc, out = scall("finish-prepare", "--run", str(run), "--spec", "spec.md")
    assert rc == 0, out
    return out


def answer_all(run, findings=None):
    """Write an envelope per lane answering every assigned question."""
    assign = json.loads((run / "assignments.json").read_text())
    st = stage.load_state(run)
    for label in st["lanes"]:
        envelope(run, label, (findings or {}).get(label, []), assign.get(label, []))


def fake_workflow_dir(tmp, run, tokens):
    d = Path(tmp) / "wf"
    d.mkdir(exist_ok=True)
    rec = [{"type": "user", "message": {"role": "user", "content": f"ROLE: edge-case-miner\nbrief in {run}/prompts/x.md"}},
           {"type": "assistant", "message": {"id": "m1", "role": "assistant", "usage": {"cache_read_input_tokens": tokens}}}]
    (d / "agent-a.jsonl").write_text("\n".join(json.dumps(r) for r in rec))
    return d


ABOUT = ("### What this spec is about\n"
         "- What it is: a cap on how many widgets one customer can store.\n"
         "- Who it is for: customers who import widgets in bulk.\n"
         "- What changes when built: an import over the cap is refused with a clear message.\n\n")


class PrepareTests(unittest.TestCase):
    def light_ceiling_spend(self, run):
        ceiling = stage.load_plan(run)["budget"]["tokenCeiling"]
        wf = fake_workflow_dir(run.parent, run, ceiling)
        return mock.patch.object(lane_spend, "workflow_dirs", return_value=[wf])

    def test_light_refuses_before_returning_review_launch_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp, tier="light")
            stage.save_state(run, {"prepare": "ok"})
            write_miner(run)
            with self.light_ceiling_spend(run), mock.patch.object(stage, "sub", return_value=(1, {})) as dispatch_plan:
                rc, out = scall("finish-prepare", "--run", str(run), "--spec", "spec.md")
            self.assertEqual(rc, 1, out)
            self.assertIn("LIGHT BUDGET REFUSED", out["errors"][0])
            self.assertNotIn("reviewLanes", out)
            dispatch_plan.assert_not_called()

    def test_light_refuses_before_returning_synthesis_launch_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp, tier="light")
            stage.save_state(run, {"synth": {"ok": []}})
            with self.light_ceiling_spend(run), mock.patch.object(stage, "sub") as summarize:
                rc, out = scall("falsify-check", "--run", str(run), "--spec", "spec.md")
            self.assertEqual(rc, 1, out)
            self.assertIn("LIGHT BUDGET REFUSED", out["errors"][0])
            self.assertNotIn("reportArgs", out)
            summarize.assert_not_called()

    def test_light_budget_accepts_exact_fit_and_refuses_unknown_cost(self):
        plan = {"tier": "light", "budget": {"tokenCeiling": 2_000_000, "falsifier": "off"}}
        stage.light_budget(plan, "merge", ["merge"], spent=1_000_000)
        with self.assertRaisesRegex(run_dir.StageError, "exceeds"):
            stage.light_budget(plan, "merge", ["merge"], spent=1_000_001)
        with self.assertRaisesRegex(run_dir.StageError, "missing or invalid"):
            stage.light_budget(plan, "review", ["unknown"])

    def test_prepare_returns_the_native_miner_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp)
            rc, out = prepare(run, root)
            self.assertEqual((rc, out["next"], out["prepareArgs"]["stage"]), (0, "prepare", "prepare"), out)
            self.assertIn("context-dossier-miner", out["prepareArgs"]["miners"])
            self.assertEqual(out["prepareArgs"]["turnCaps"], MANIFEST["agentTurnCaps"])
            text = (run / "prompts" / "context-dossier-miner.md").read_text()
            self.assertEqual(run_dir.find_placeholders(text), [])
            self.assertEqual((run / "inputs" / "spec.snapshot.md").read_text(), SPEC_V1)
            self.assertTrue(json.loads((run / "inputs" / "gates.json").read_text()), "gates taken from plan.json")

    def test_unusable_dossier_or_questions_block_the_review_and_ask_for_a_relaunch(self):
        bad_tag = [{**q, "lane": "nonsense"} for q in QUESTIONS]
        for name, dossier, questions in (("short dossier", "too short", QUESTIONS), ("bad tags", GOOD_DOSSIER, bad_tag), ("no questions", GOOD_DOSSIER, [])):
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                run, root = new_run(tmp)
                prepare(run, root)
                write_miner(run, dossier=dossier, questions=questions)
                rc, out = scall("finish-prepare", "--run", str(run), "--spec", "spec.md")
                self.assertEqual((rc, out["ok"]), (1, False), out)
                self.assertEqual((out["relaunch"]["stage"], out["relaunch"]["miners"]), ("prepare", ["context-dossier-miner"]))
                self.assertNotIn("reviewLanes", out)

    def test_silent_miner_blocks_the_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp)
            prepare(run, root)
            rc, out = scall("finish-prepare", "--run", str(run), "--spec", "spec.md")
            self.assertEqual(rc, 1, out)
            self.assertIn("dossier.md is missing", out["errors"][0])

    def test_lost_decisions_are_noted_but_do_not_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp)
            prepare(run, root)
            st = stage.load_state(run)
            stage.save_state(run, {**st, "miners": ["context-dossier-miner", "design-decisions-extractor"]})
            write_miner(run, decisions=False)
            rc, out = scall("finish-prepare", "--run", str(run), "--spec", "spec.md")
            self.assertEqual(rc, 0, out)
            self.assertTrue(any("design-decisions-extractor" in n and "decisions.json" in n for n in out["notes"]), out["notes"])


class ReviewFlowTests(unittest.TestCase):
    def test_finish_prepare_post_review_and_coverage_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp, fired=LIVE)
            out = full_prepare(run, root, QUESTIONS + [LIVE_Q])
            labels = {m["label"]: m for m in out["reviewLanes"]}
            self.assertIn("live-evidence-auditor", labels)
            self.assertEqual(set(labels), {e["label"] for e in stage.load_plan(run)["run"]}, "every planned lane is launched")
            self.assertEqual(labels["edge-case-miner"]["model"], "opus")
            self.assertEqual(labels["live-evidence-auditor"]["agentType"], "general-purpose")
            rc, out = scall("post-review", "--run", str(run), "--spec", "spec.md")
            self.assertFalse(out["ok"], "a lane with no envelope must fail the gate loudly")
            self.assertEqual(rc, 1)
            self.assertIn("live-evidence-auditor", out["failed"])
            self.assertEqual(out["relaunch"]["stage"], "review")
            self.assertTrue(all(": FAILED (missing or unparsable)" in e for e in out["errors"]), out["errors"])
            # live-evidence-auditor answers nothing -> a repair job is asked for
            assign = json.loads((run / "assignments.json").read_text())
            for label in stage.load_state(run)["lanes"]:
                envelope(run, label, [], [] if label == "live-evidence-auditor" else assign[label])
            rc, out = scall("post-review", "--run", str(run), "--spec", "spec.md")
            self.assertTrue(out["needReview2"], out)
            self.assertEqual(out["repair"][0]["label"], "live-evidence-auditor")
            self.assertEqual(out["review2Args"]["stage"], "review2")
            envelope(run, "live-evidence-auditor", [], assign["live-evidence-auditor"])
            rc, out = scall("post-review", "--run", str(run), "--spec", "spec.md", "--final")
            self.assertEqual((rc, out["needReview2"], out["hardStop"]), (0, False, False), out)

    def test_adr_and_dependency_lanes_follow_their_gates_through_finish_prepare(self):
        """Unfired -> absent with its reason printed once; fired -> a review lane."""
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp, tier="critical")
            out = full_prepare(run, root)
            self.assertFalse({m["label"] for m in out["reviewLanes"]} & {"adr-auditor", "dependency-currency"})
            for line in ("adr-auditor: gate: adrTouched not fired", "dependency-currency: gate: dependencyChange not fired"):
                self.assertEqual(out["skipped"].count(line), 1, out["skipped"])
            run, root = new_run(tmp, tier="hotfix", name="fired",
                                fired={"adrTouched": "edits docs/adr/0036-x.md", "dependencyChange": "upgrades `zod`"})
            out = full_prepare(run, root)
            self.assertLessEqual({"adr-auditor", "dependency-currency"}, {m["label"] for m in out["reviewLanes"]})
            self.assertFalse([s for s in out["skipped"] if s.startswith(("adr-auditor", "dependency-currency"))])

    def test_final_pass_fails_when_coverage_is_still_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp, fired=LIVE)
            full_prepare(run, root, QUESTIONS + [LIVE_Q])
            for label in stage.load_state(run)["lanes"]:
                envelope(run, label, [], [])
            rc, out = scall("post-review", "--run", str(run), "--spec", "spec.md", "--final")
            self.assertEqual(rc, 1)

    def test_spend_stop_drops_optional_second_wave_but_not_protected_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp, fired=LIVE, add=["system1-elevation"])
            full_prepare(run, root, QUESTIONS + [LIVE_Q, SYS1_Q])
            assign = json.loads((run / "assignments.json").read_text())
            lanes = stage.load_state(run)["lanes"]
            self.assertLessEqual({"live-evidence-auditor", "system1-elevation"}, set(lanes))
            for label in lanes:
                envelope(run, label, [], [] if label in ("live-evidence-auditor", "system1-elevation") else assign[label])
            wf = fake_workflow_dir(tmp, run, 70_000_000)
            with mock.patch.object(lane_spend, "workflow_dirs", return_value=[wf]):
                rc, out = scall("post-review", "--run", str(run), "--spec", "spec.md")
            self.assertTrue(out["spend"]["stop"], out)
            repaired = [r["label"] for r in out["repair"]]
            self.assertIn("live-evidence-auditor", repaired, "a fired-gate lane is never dropped")
            self.assertNotIn("system1-elevation", repaired)
            self.assertIn("system1-elevation", out["dropped"])
            self.assertTrue(any("SPEND STOP" in n for n in out["notes"]))
            sp = json.loads((run / "lane-spend.json").read_text())
            self.assertIn("system1-elevation", sp["stoppedLanes"])
            self.assertEqual(sp["tokenCeiling"], 40_000_000)


class QuotaStopTests(unittest.TestCase):
    LIMIT = "You've hit your session limit \u00b7 resets 1:30am (Asia/Jerusalem)"

    def limit_agent(self, tmp, run, ts="2026-10-25T23:15:43.774Z"):
        wf = Path(tmp) / "wf"
        wf.mkdir(exist_ok=True)
        recs = [{"type": "user", "message": {"role": "user", "content": f"ROLE: legal-auditor\nrun {run}"}},
                {"type": "assistant", "timestamp": ts, "error": "rate_limit", "message": {"id": "m", "model": "<synthetic>", "role": "assistant",
                 "usage": {"input_tokens": 0, "output_tokens": 0}, "content": [{"type": "text", "text": self.LIMIT}]}}]
        (wf / "agent-q.jsonl").write_text("\n".join(json.dumps(r) for r in recs))
        return wf

    def test_claude_limit_message_stops_every_gate_and_lists_not_run_lanes(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp)
            full_prepare(run, root)
            wf = self.limit_agent(tmp, run)
            with mock.patch.object(lane_spend, "workflow_dirs", return_value=[wf]):
                rc, out = scall("post-review", "--run", str(run), "--spec", "spec.md")
            self.assertEqual(rc, 1)
            self.assertTrue(out["quotaStopped"])
            self.assertIn("QUOTA STOP", out["stop"])
            self.assertNotIn("relaunch", out)
            self.assertNotIn("review2Args", out)
            self.assertIn("legal-auditor", out["lanes"])
            self.assertTrue(any(n.endswith("not run: quota") for n in out["notRun"]))
            st = stage.load_state(run)
            self.assertIn("message", st["quotaStopped"])
            self.assertTrue(json.loads((run / "lane-spend.json").read_text())["stoppedLanes"])
            # sticky: with no transcripts left, every later gate still refuses
            for gate in ("synth-prep", "falsify-prep", "falsify-check"):
                rc, out = scall(gate, "--run", str(run), "--spec", "spec.md")
                self.assertEqual((rc, out.get("quotaStopped")), (1, True), gate)

    def test_quota_clear_resumes_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp)
            full_prepare(run, root)
            wf = self.limit_agent(tmp, run)
            with mock.patch.object(lane_spend, "workflow_dirs", return_value=[wf]):
                rc, out = scall("synth-prep", "--run", str(run), "--spec", "spec.md")
                self.assertEqual((rc, out["quotaStopped"], out["lanes"]), (1, True, ["legal-auditor"]))
                self.assertEqual(scall("quota-clear", "--run", str(run))[0], 0)
                self.assertNotIn("quotaStopped", stage.load_state(run))
            self.assertIsNone(stage.quota_gate(run, "x", wf_dirs=[]))

    def test_old_limit_message_before_the_clear_is_ignored_and_prose_never_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp)
            full_prepare(run, root)
            wf = self.limit_agent(tmp, run, ts="2026-10-25T23:15:43.774Z")
            scall("quota-clear", "--run", str(run), "--after", "2026-10-26T00:00:00.000Z")
            self.assertIsNone(stage.quota_gate(run, "x", wf_dirs=[wf]))
            recs = [{"type": "user", "message": {"role": "user", "content": f"ROLE: x\n{run}"}},
                    {"type": "assistant", "timestamp": "2026-10-27T00:00:00Z", "message": {"role": "assistant", "model": "claude-opus-5-6",
                     "content": [{"type": "text", "text": "finding: the retry must handle 'you've hit your session limit' text"}]}}]
            (wf / "agent-q.jsonl").write_text("\n".join(json.dumps(r) for r in recs))
            self.assertIsNone(stage.quota_gate(run, "x", wf_dirs=[wf]))

    def test_report_args_carry_the_dead_agent_turn_caps(self):
        caps = run_dir.load_manifest()["agentTurnCaps"]
        self.assertEqual(caps, {"synthesis-writer": 40, "context-dossier-miner": 80})


class SpendTests(unittest.TestCase):
    def test_run_spend_counts_only_this_runs_agents(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "run"
            run.mkdir()
            wf = fake_workflow_dir(tmp, run, 1000)
            other = {"type": "user", "message": {"role": "user", "content": "ROLE: edge-case-miner\n/some/other/run"}}
            (wf / "agent-b.jsonl").write_text(json.dumps(other))
            sp = lane_spend.run_spend(str(run), "", 900, wf_dirs=[wf])
            self.assertEqual(sp["total"], 1000)
            self.assertTrue(sp["warn"] and not sp["stop"])
            self.assertTrue(lane_spend.run_spend(str(run), "", 500, wf_dirs=[wf])["stop"])

    def test_spend_command_writes_lane_spend_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp, tier="light")
            wf = fake_workflow_dir(tmp, run, 500)
            rc, out = scall("spend", "--run", str(run), "--checkpoint", "t", "--wf-dirs", str(wf))
            self.assertEqual((rc, out["spend"]["total"], out["spend"]["ceiling"]), (0, 500, 38_000_000))
            self.assertEqual(json.loads((run / "lane-spend.json").read_text())["checkpoints"][0]["at"], "t")


class FalsifierScopeTests(unittest.TestCase):
    def merged_run(self, tmp, tier="critical"):
        run, root = new_run(tmp, tier=tier)
        envelope(run, "edge-case-miner", [("EC-1", "CRITICAL"), ("EC-2", "MAJOR"), ("EC-3", "MAJOR"), ("EC-4", "MINOR")])
        envelope(run, "security-miner", [("Sec-1", "MAJOR"), ("Sec-2", "MAJOR")])
        raw = [{"title": "crit", "seam": "a.ts", "members": ["EC-1"]},
               {"title": "corroborated major", "seam": "b.ts", "members": ["EC-2", "Sec-1"]},
               {"title": "single-lane major", "seam": "c.ts", "members": ["EC-3"]},
               {"title": "other single", "seam": "d.ts", "members": ["Sec-2"]}]
        (run / "merged.raw.json").write_text(json.dumps(raw))
        return run

    def test_uncorroborated_mode_falsifies_criticals_and_single_lane_majors_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = self.merged_run(tmp)
            self.assertEqual(run_dir.falsifier_mode(run), "uncorroborated")
            rc, out = rcall("merge-check", "--run", str(run), "--lanes", "edge-case-miner,security-miner")
            self.assertEqual((rc, out["totalIds"], out["clusters"]), (0, 5, 4), out)
            units = {u["id"]: u for u in json.loads((run / "merged.json").read_text())["units"]}
            self.assertEqual([units[k]["falsify"] for k in ("F-1", "F-2", "F-3", "F-4")], [True, False, True, True])
            self.assertEqual(units["F-2"]["lanes"], ["edge-case-miner", "security-miner"])
            self.assertTrue(all(u["applied"] is None for u in units.values()), "applied defaults to null")
            rc, fp = rcall("falsify-plan", "--run", str(run), "--spec", "s.md", "--lanes", "edge-case-miner,security-miner")
            self.assertEqual((fp["totalUnits"], fp["totalIds"]), (3, 3))
            self.assertEqual(sorted(i for b in fp["plan"] for i in b["ids"]), ["F-1", "F-3", "F-4"])
            ids = run_dir.falsified_ids(run, ["edge-case-miner", "security-miner"])
            self.assertEqual(sorted(ids), ["EC-1", "EC-3", "Sec-2"])

    def test_report_line_counts_dispatched_over_the_whole_universe(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = self.merged_run(tmp)
            lanes = "edge-case-miner,security-miner,frontier-judge"
            envelope(run, "frontier-judge", [])
            rcall("merge-check", "--run", str(run), "--lanes", lanes)
            (run / "falsifiers").mkdir(exist_ok=True)
            for uid, v in (("F-1", "SURVIVES"), ("F-3", "REFUTED"), ("F-4", "SURVIVES")):
                (run / "falsifiers" / f"{uid}.json").write_text(json.dumps({"id": uid, "verdict": v, "evidence": "e"}))
            (run / "review-report.md").write_text(
                "### Falsifier wave: 3 dispatched over 5 CRITICAL/MAJOR — 1 REFUTED, 2 SURVIVES.\n"
                "EC-1 SURVIVES EC-2 SURVIVES (corroborated) EC-3 REFUTED Sec-1 SURVIVES Sec-2 SURVIVES frontier-judge edge-case-miner security-miner\n" + "x" * 600)
            rc, out = rcall("check-report", "--run", str(run), "--lanes", lanes, "--manifest", lanes, "--skipped", "")
            self.assertFalse(any("falsifier line" in e for e in out["errors"]), out["errors"])

    def nothing_owed(self, tmp, tier, second_lane=True):
        """A run whose only MAJOR is outside the tier's falsifier scope; returns it with the brief's falsifier line."""
        run, _ = new_run(tmp, tier=tier)
        lanes = ["edge-case-miner", "security-miner", "frontier-judge"]
        envelope(run, "edge-case-miner", [("EC-1", "MAJOR")])
        envelope(run, "security-miner", [("Sec-1", "MAJOR")] if second_lane else [])
        envelope(run, "frontier-judge", [])
        (run / "merged.raw.json").write_text(json.dumps([{"title": "one major", "seam": "a.ts", "members": ["EC-1", "Sec-1"] if second_lane else ["EC-1"]}]))
        stage.save_state(run, {"synth": {"ok": lanes, "failed": []}, "lanes": [], "carried": []})
        rc, out = scall("falsify-prep", "--run", str(run), "--spec", "s.md")
        self.assertEqual((rc, out["falsifyArgs"]["batches"]), (0, []), out)
        rc, chk = scall("falsify-check", "--run", str(run), "--spec", "s.md")
        self.assertEqual(rc, 0, chk)
        brief = Path(chk["reportArgs"]["briefPath"]).read_text()
        [line] = [l.split("exactly: ", 1)[1] for l in brief.splitlines() if "The falsifier line is exactly: " in l]
        return run, line

    def wave_errors(self, run, line):
        lanes = "edge-case-miner,security-miner,frontier-judge"
        (run / "review-report.md").write_text(f"{line}\n[F-1] [MAJOR] EC-1 Sec-1 SURVIVES\n{lanes.replace(',', ' ')}\n" + "x" * 600)
        _, out = rcall("check-report", "--run", str(run), "--lanes", lanes, "--manifest", lanes, "--skipped", "")
        return out, [e for e in out["errors"] if "alsifier" in e]

    def test_a_report_with_the_briefed_line_passes_when_no_falsifier_was_owed(self):
        for tier, second_lane in (("critical", True), ("standard", False), ("light", False)):
            with self.subTest(tier=tier), tempfile.TemporaryDirectory() as tmp:
                run, line = self.nothing_owed(tmp, tier, second_lane)
                out, errors = self.wave_errors(run, line)
                self.assertEqual(errors, [])
                self.assertEqual("### Falsifier wave: " + out["falsifierLine"], line)

    def test_check_report_refuses_a_skipped_falsifier_that_was_owed(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, line = self.nothing_owed(tmp, "critical")
            merged = json.loads((run / "merged.json").read_text())
            for change in ({"lanes": ["edge-case-miner"]}, {"severity": "CRITICAL"}, {"severity": "CRITICAL", "stopSkipped": True}):
                (run / "merged.json").write_text(json.dumps({"units": [{**merged["units"][0], **change}]}))
                self.assertTrue(any("F-1" in e and "owed" in e for e in self.wave_errors(run, line)[1]), change)
            (run / "merged.json").write_text(json.dumps({"units": [{**merged["units"][0], "falsify": True}]}))
            self.assertTrue(self.wave_errors(run, line)[1], "a unit planned for the falsifier has no verdict")
            (run / "merged.json").write_text(json.dumps({"units": [{**merged["units"][0], "capSkipped": True}]}))
            self.assertTrue(any("declares (0 owed)" in e for e in self.wave_errors(run, line)[1]), "a capped run owed a verdict")

    def test_standard_stays_critical_only_and_hotfix_all(self):
        self.assertEqual({t: v["budget"]["falsifier"] for t, v in MANIFEST["tiers"].items()},
                         {"critical": "uncorroborated", "standard": "critical", "light": "off", "hotfix": "all"})

    def test_ceiling_stop_skips_major_falsification_but_never_critical(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = self.merged_run(tmp)
            lanes = ["edge-case-miner", "security-miner", "frontier-judge"]
            envelope(run, "frontier-judge", [])
            st = {"synth": {"ok": lanes}, "lanes": [], "carried": []}
            stage.save_state(run, st)
            wf = fake_workflow_dir(tmp, run, 120_000_000)
            with mock.patch.object(lane_spend, "workflow_dirs", return_value=[wf]):
                rc, out = scall("falsify-prep", "--run", str(run), "--spec", "s.md")
            self.assertEqual(rc, 0, out)
            self.assertEqual(sorted(i for b in out["falsifyArgs"]["batches"] for i in [b["batch"]]), [1], out)
            plan = json.loads((run / "state.json").read_text())["falsifyBatches"]
            self.assertEqual(sorted(i for b in plan for i in b["ids"]), ["F-1"], "only the CRITICAL unit is falsified at the stop")
            units = {u["id"]: u for u in json.loads((run / "merged.json").read_text())["units"]}
            self.assertTrue(units["F-3"]["stopSkipped"] and units["F-4"]["stopSkipped"])
            self.assertTrue(any("not falsified at the ceiling stop" in n for n in out["notes"]))

    def capped(self, tmp, cap):
        run = self.merged_run(tmp)
        envelope(run, "frontier-judge", [])
        stage.save_state(run, {"synth": {"ok": ["edge-case-miner", "security-miner", "frontier-judge"], "failed": []}, "lanes": [], "carried": []})
        run_dir.apply_ceiling(run, {"falsifiers_max": cap}, None, "adm-20261208-aaaaaa")
        rc, out = scall("falsify-prep", "--run", str(run), "--spec", "s.md")
        self.assertEqual(rc, 0, out)
        units = {u["id"]: u for u in json.loads((run / "merged.json").read_text())["units"]}
        return run, out, units

    def test_falsifiers_max_packs_every_unit_into_no_more_batches_than_the_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, out, units = self.capped(tmp, 2)
            self.assertEqual(len(out["falsifyArgs"]["batches"]), 2, out)
            planned = json.loads((run / "state.json").read_text())["falsifyBatches"]
            self.assertEqual(sorted(i for b in planned for i in b["ids"]), ["F-1", "F-3", "F-4"], "packed, none dropped")
            self.assertFalse(any(u.get("capSkipped") for u in units.values()))
            self.assertEqual(out["unfalsified"], [])

    def test_falsifiers_max_zero_names_every_unfalsified_unit_critical_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, out, units = self.capped(tmp, 0)
            self.assertEqual((out["falsifyNeeded"], out["falsifyArgs"]["batches"]), (False, []), out)
            self.assertEqual(out["unfalsified"], ["F-1", "F-3", "F-4"])
            self.assertTrue(any("UNFALSIFIED" in n and "F-1 [CRITICAL]" in n for n in out["notes"]), out["notes"])
            self.assertTrue(all(units[i]["capSkipped"] and not units[i]["falsify"] for i in ("F-1", "F-3", "F-4")))
            rc, chk = scall("falsify-check", "--run", str(run), "--spec", "s.md")
            self.assertEqual(rc, 0, chk)
            self.assertEqual(chk["counts"]["unfalsified"], ["F-1", "F-3", "F-4"])
            brief = Path(chk["reportArgs"]["briefPath"]).read_text()
            self.assertIn("(falsifiers_max 0)", brief)
            for i in ("F-1", "EC-1", "F-3", "EC-3", "F-4", "Sec-2"):
                self.assertRegex(brief, r"UNFALSIFIED[^\n]*\b" + i + r"\b")

    def report_errors(self, run, lanes, universe, body):
        head = f"### Falsifier wave: 0 dispatched over {universe} CRITICAL/MAJOR (falsifiers_max 0) — 0 REFUTED, 0 SURVIVES.\n"
        tail = f"{lanes.replace(',', ' ')}\n" + "x" * 600
        (run / "review-report.md").write_text(head + body + tail)
        rc, out = rcall("check-report", "--run", str(run), "--lanes", lanes, "--manifest", lanes, "--skipped", "")
        return [e for e in out["errors"] if "UNFALSIFIED" in e or "falsifier line" in e or "N=0" in e or "falsifiers_max" in e]

    def capped_body(self, run):
        units = run_dir.unfalsified_units(run_dir.load_units(run))
        status = "".join(run_dir.unfalsified_line(u) + "\n" for u in units)
        rows = "".join(f"| {', '.join([u['id'], *u['members']])} | {run_dir.unfalsified_obligation(u)} | test_x | me | 2026-12-20 |\n" for u in units)
        return status, "### Carried obligations\n| ID | Obligation | Proof | Owner | Close-by |\n|---|---|---|---|---|\n" + rows

    def test_check_report_accepts_only_the_prescribed_lines_for_a_capped_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, _, _ = self.capped(tmp, 0)
            lanes = "edge-case-miner,security-miner,frontier-judge"
            status, carried = self.capped_body(run)
            errors = lambda body: self.report_errors(run, lanes, 5, body)
            self.assertEqual(errors(status + carried), [])
            for claim in ("[F-1] [CRITICAL] EC-1 UNFALSIFIED — confirmed by the falsifier",
                          "EC-1 UNFALSIFIED but REFUTED", "EC-1 SURVIVES", "F-1 was verified against the code"):
                self.assertTrue(errors(status + claim + "\n" + carried), claim)
            first = status.splitlines()[0]
            self.assertTrue(errors(status.replace(first, first + " — confirmed by the falsifier") + carried))
            self.assertTrue(errors(status.replace(first + "\n", "") + carried), "status line missing")
            self.assertTrue(errors(status), "no carried obligation")
            self.assertTrue(any("F-3" in e for e in errors(status + "".join(l + "\n" for l in carried.splitlines() if "F-3" not in l))))
            self.assertTrue(errors(status + carried.replace("UNFALSIFIED: crit", "REFUTED, nothing owed")))

    def test_falsifiers_max_zero_survives_the_spend_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, _ = new_run(tmp, tier="hotfix")
            lanes = ["edge-case-miner", "frontier-judge"]
            envelope(run, "edge-case-miner", [("EC-1", "MAJOR")])
            envelope(run, "frontier-judge", [])
            (run / "merged.raw.json").write_text(json.dumps([{"title": "one major", "seam": "a.ts", "members": ["EC-1"]}]))
            stage.save_state(run, {"synth": {"ok": lanes, "failed": []}, "lanes": [], "carried": []})
            run_dir.apply_ceiling(run, {"falsifiers_max": 0}, None, "adm-20261208-aaaaaa")
            wf = fake_workflow_dir(tmp, run, 60_000_000)
            with mock.patch.object(lane_spend, "workflow_dirs", return_value=[wf]):
                rc, out = scall("falsify-prep", "--run", str(run), "--spec", "s.md")
                self.assertTrue(out["spend"]["stop"], out)
                self.assertEqual((rc, out["unfalsified"]), (0, ["F-1"]), out)
                rc, chk = scall("falsify-check", "--run", str(run), "--spec", "s.md")
            self.assertEqual((rc, chk["counts"]["unfalsified"]), (0, ["F-1"]), chk)
            brief = Path(chk["reportArgs"]["briefPath"]).read_text()
            self.assertIn("0 dispatched over 1 CRITICAL/MAJOR (falsifiers_max 0)", brief)
            status, carried = self.capped_body(run)
            self.assertIn(status, brief)
            self.assertEqual(self.report_errors(run, ",".join(lanes), 1, status + carried), [])

    def test_a_positive_cap_packs_critical_units_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = self.merged_run(tmp)
            envelope(run, "edge-case-miner", [("EC-1", "MAJOR"), ("EC-2", "CRITICAL"), ("EC-3", "CRITICAL")])
            envelope(run, "security-miner", [])
            (run / "merged.raw.json").write_text(json.dumps([
                {"title": "major", "seam": "a.ts", "members": ["EC-1"]},
                {"title": "crit y", "seam": "y.ts", "members": ["EC-2"]},
                {"title": "crit z", "seam": "z.ts", "members": ["EC-3"]}]))
            stage.save_state(run, {"synth": {"ok": ["edge-case-miner", "security-miner"]}})
            run_dir.apply_ceiling(run, {"falsifiers_max": 1}, None, "adm-20261208-aaaaaa")
            rc, out = scall("falsify-prep", "--run", str(run), "--spec", "s.md")
            self.assertEqual(rc, 0, out)
            [batch] = stage.load_state(run)["falsifyBatches"]
            sev = {u["id"]: u["severity"] for u in run_dir.load_units(run)}
            self.assertEqual([sev[i] for i in batch["ids"]], ["CRITICAL", "CRITICAL", "MAJOR"])
            prompt = Path(batch["prompt"]).read_text()
            self.assertLess(prompt.index("[CRITICAL] crit z"), prompt.index("[MAJOR] major"))

    def test_invalid_merge_asks_for_a_repair_then_gives_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = self.merged_run(tmp)
            (run / "merged.raw.json").write_text(json.dumps([{"members": ["EC-1"]}]))
            stage.save_state(run, {"synth": {"ok": ["edge-case-miner", "security-miner"]}})
            rc, out = scall("falsify-prep", "--run", str(run), "--spec", "s.md")
            self.assertTrue(out["mergeNeeded"] and out["mergeArgs"]["repairErrors"], out)
            scall("falsify-prep", "--run", str(run), "--spec", "s.md")
            rc, out = scall("falsify-prep", "--run", str(run), "--spec", "s.md")
            self.assertEqual(rc, 1)


class AppliedTests(unittest.TestCase):
    def test_mark_applied_records_per_unit_and_refuses_unknown_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = FalsifierScopeTests().merged_run(tmp)
            rcall("merge-check", "--run", str(run), "--lanes", "edge-case-miner,security-miner")
            rc, out = scall("mark-applied", "--run", str(run), "--ids", "F-1,F-3")
            self.assertEqual((rc, out["applied"], out["unmarked"]), (0, 2, 2))
            rc, out = scall("mark-applied", "--run", str(run), "--ids", "F-4", "--status", "false")
            self.assertEqual((out["applied"], out["notApplied"], out["unmarked"]), (2, 1, 1))
            self.assertEqual(scall("mark-applied", "--run", str(run), "--ids", "F-99")[0], 1)


    def test_light_tier_merges_every_finding_so_mark_applied_records_it(self):
        # Regression (spec-review-state-page-v2): light runs falsifier "off"; the merge was scoped to the
        # falsifier, so merged.json held 0 units over 25 real findings and mark-applied refused every id.
        with tempfile.TemporaryDirectory() as tmp:
            run = FalsifierScopeTests().merged_run(tmp, tier="light")
            self.assertEqual(run_dir.falsifier_mode(run), "off")
            lanes = "edge-case-miner,security-miner"
            rc, out = rcall("merge-check", "--run", str(run), "--lanes", lanes)
            self.assertEqual((rc, out["totalIds"], out["clusters"]), (0, 5, 4), out)
            units = json.loads((run / "merged.json").read_text())["units"]
            self.assertFalse(any(u["falsify"] for u in units), "falsifier off: no unit is falsified")
            stage.save_state(run, {"synth": {"ok": lanes.split(",")}})
            rc, out = scall("falsify-prep", "--run", str(run), "--spec", "s.md")
            self.assertEqual((rc, out["falsifyNeeded"]), (0, False), out)
            self.assertFalse(any("corroborated" in n for n in out["notes"]), out["notes"])
            self.assertEqual(run_dir.falsified_ids(run, lanes.split(",")), [])
            rc, out = scall("mark-applied", "--run", str(run), "--ids", "F-1,F-2,F-3")
            self.assertEqual((rc, out["applied"], out["unmarked"]), (0, 3, 1), out)

    def test_critical_mode_merges_majors_but_falsifies_critical_units_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = FalsifierScopeTests().merged_run(tmp, tier="standard")
            lanes = "edge-case-miner,security-miner"
            rc, out = rcall("merge-check", "--run", str(run), "--lanes", lanes)
            self.assertEqual((rc, out["clusters"]), (0, 4), out)
            units = {u["id"]: u["falsify"] for u in json.loads((run / "merged.json").read_text())["units"]}
            self.assertEqual(units, {"F-1": True, "F-2": False, "F-3": False, "F-4": False})
            rc, fp = rcall("falsify-plan", "--run", str(run), "--spec", "s.md", "--lanes", lanes)
            self.assertEqual(sorted(i for b in fp["plan"] for i in b["ids"]), ["F-1"])


class LaneCostTests(unittest.TestCase):
    def test_every_lane_gets_cost_rules_and_light_caps_findings(self):
        # Regression (spec-review-state-page-v2): a light edge-case miner wrote 53 rows (floor 18) and
        # read whole source files; the run contract now caps findings at light and asks for ranged reads.
        for tier, capped in (("light", True), ("standard", False)):
            with self.subTest(tier=tier), tempfile.TemporaryDirectory() as tmp:
                run, root = new_run(tmp, tier=tier)
                full_prepare(run, root)
                prompt = (run / "prompts" / "edge-case-miner.md").read_text()
                self.assertIn("Write each deliverable file ONCE", prompt)
                self.assertIn("by line range", prompt)
                self.assertEqual(f"at most {run_dir.LANE_FINDING_CAP['light']} findings" in prompt, capped)
                self.assertEqual(run_dir.find_placeholders(prompt), [])
            with self.subTest(tier="standard, gated lane"), tempfile.TemporaryDirectory() as tmp:
                run, root = new_run(tmp, fired=LIVE)
                full_prepare(run, root, QUESTIONS + [LIVE_Q])
                prompt = (run / "prompts" / "live-evidence-auditor.md").read_text()
                self.assertIn("Write each deliverable file ONCE", prompt)
                self.assertIn("by line range", prompt)
                self.assertEqual(run_dir.find_placeholders(prompt), [])


class DeltaReviewTests(unittest.TestCase):
    def prior_run(self, tmp):
        run, root = new_run(tmp, name="prior")
        full_prepare(run, root)
        assign = json.loads((run / "assignments.json").read_text())
        for label in stage.load_state(run)["lanes"]:
            envelope(run, label, [], assign[label])
        envelope(run, "edge-case-miner", [("EC-1", "MAJOR"), ("EC-2", "MAJOR"), ("EC-3", "MINOR")], assign["edge-case-miner"])
        run_dir.lane_file(run, "edge-case-miner").write_text("EC-1 concerns the Design section\n")
        run_dir.lane_file(run, "completeness-reviewer").write_text("nothing relevant\n")
        (run / "merged.json").write_text(json.dumps({"units": [
            {"id": "F-1", "severity": "MAJOR", "title": "t", "seam": "", "members": ["EC-1"], "lanes": ["edge-case-miner"], "applied": True, "falsify": True},
            {"id": "F-2", "severity": "MAJOR", "title": "t", "seam": "", "members": ["EC-2"], "lanes": ["edge-case-miner"], "applied": None, "falsify": True}]}))
        (run / "falsifiers").mkdir(exist_ok=True)
        (run / "falsifiers" / "F-2.json").write_text(json.dumps({"id": "F-2", "verdict": "REFUTED", "evidence": "e"}))
        return run, root

    def test_changed_sections_are_found_by_heading_and_hash(self):
        changed, removed = stage.changed_sections(SPEC_V1, SPEC_V2)
        self.assertEqual([c["heading"] for c in changed], ["2. Design"])
        self.assertEqual(removed, [])
        self.assertEqual(stage.changed_sections(SPEC_V1, SPEC_V1)[0], [])
        added, gone = stage.changed_sections(SPEC_V1, SPEC_V1.replace("## 3. Rollout", "## 4. Other"))
        self.assertEqual(([c["heading"] for c in added], gone), (["4. Other"], ["3. Rollout"]))

    def test_rereview_reuses_dossier_and_only_reruns_owners_of_applied_fixes(self):
        with tempfile.TemporaryDirectory() as tmp:
            prior, root = self.prior_run(tmp)
            run, _ = new_run(tmp, name="again", spec=SPEC_V2)
            rc, out = prepare(run, root, "--prior", str(prior))
            self.assertEqual((rc, out["next"]), (0, "finish-prepare"), out)
            self.assertEqual((run / "dossier.md").read_text(), (prior / "dossier.md").read_text())
            d = out["delta"]
            self.assertEqual(d["rerun"], ["edge-case-miner"])
            self.assertIn("codebase-verifier", d["carried"])
            self.assertIn("edge-case-miner", d["rerun"], "it raised an applied finding")
            self.assertIn("completeness-reviewer", d["carried"])
            self.assertEqual(sorted(d["rerun"] + d["carried"]), sorted(f.stem for f in (prior / "envelopes").glob("*.json")))
            # a carried lane's envelope arrives without REFUTED / applied findings
            env = json.loads((run / "envelopes" / "completeness-reviewer.json").read_text())
            self.assertEqual(env["carried_from"], str(prior))
            rc, out = scall("finish-prepare", "--run", str(run), "--spec", "spec.md")
            self.assertEqual(rc, 0, out)
            self.assertEqual([m["label"] for m in out["reviewLanes"]], ["edge-case-miner"])
            self.assertEqual(sorted(out["carried"]), sorted(d["carried"]))
            prompt = (run / "prompts" / "edge-case-miner.md").read_text()
            self.assertIn("Round 2 fix verification", prompt)
            self.assertIn("Verify only the fixes listed", prompt)
            self.assertIn("EC-1", prompt)
            self.assertTrue((run / "inputs" / "spec.delta.diff").read_text().count("NEW design"))

    def test_carried_lane_findings_drop_refuted_and_applied(self):
        with tempfile.TemporaryDirectory() as tmp:
            prior, root = self.prior_run(tmp)
            plan = stage.load_plan(prior)
            run, _ = new_run(tmp, name="again2", spec=SPEC_V2)
            prepare(run, root, "--prior", str(prior))
            # edge-case-miner reruns; a lane that carried would lose EC-1 (applied) and EC-2 (refuted)
            env_prior = json.loads((prior / "envelopes" / "edge-case-miner.json").read_text())
            refuted = {"EC-2"}
            applied = {"EC-1"}
            kept = [f["id"] for f in env_prior["findings"] if f["id"] not in refuted | applied]
            self.assertEqual(kept, ["EC-3"])
            self.assertTrue(plan["run"])

    def test_large_edit_does_not_expand_fix_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            prior, root = self.prior_run(tmp)
            big = SPEC_V1.replace("the design", "the design\n" + "\n".join(f"line {i}" for i in range(160)))
            run, _ = new_run(tmp, name="big", spec=big)
            rc, out = prepare(run, root, "--prior", str(prior))
            self.assertEqual(rc, 0, out)
            self.assertEqual(out["delta"]["mode"], "fix-verify")
            self.assertEqual(out["delta"]["rerun"], ["edge-case-miner"])

    def test_round_two_refuses_new_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            prior, root = self.prior_run(tmp)
            run, _ = new_run(tmp, name="gate", spec=SPEC_V2, fired={"security": "adds authz"})
            rc, out = prepare(run, root, "--prior", str(prior))
            self.assertEqual(rc, 1, out)
            self.assertIn("resolve the new gates: security", out["errors"][0])

    def test_no_applied_fixes_dispatches_no_review_lanes(self):
        with tempfile.TemporaryDirectory() as tmp:
            prior, root = self.prior_run(tmp)
            scall("mark-applied", "--run", str(prior), "--ids", "F-1", "--status", "false")
            run, _ = new_run(tmp, name="again", spec=SPEC_V2)
            rc, out = prepare(run, root, "--prior", str(prior))
            self.assertEqual(rc, 0, out)
            self.assertEqual(out["delta"]["rerun"], [])
            rc, out = scall("finish-prepare", "--run", str(run), "--spec", "spec.md")
            self.assertEqual(rc, 0, out)
            self.assertEqual(out["reviewLanes"], [])

    def test_rereview_counts_rounds_and_refuses_a_third(self):
        with tempfile.TemporaryDirectory() as tmp:
            prior, root = self.prior_run(tmp)
            r2, _ = new_run(tmp, name="r2", spec=SPEC_V2)
            rc, out = prepare(r2, root, "--prior", str(prior))
            self.assertEqual(rc, 0, out)
            st = stage.load_state(r2)
            self.assertEqual(st["round"], 2)
            added = sum(1 for l in (r2 / "inputs" / "spec.delta.diff").read_text().splitlines() if l.startswith("+") and not l.startswith("+++"))
            self.assertEqual(st["specDelta"]["added"], added)
            self.assertTrue(any("review round 2" in n for n in out["notes"]))
            (r2 / "inputs" / "spec.snapshot.md").write_text(SPEC_V2)
            r3, _ = new_run(tmp, name="r3", spec=SPEC_V1)
            rc, out = prepare(r3, root, "--prior", str(r2))
            self.assertEqual((rc, out["hardStop"], out["hardStopReasons"], out["round"]), (1, True, ["round-cap"], 3))
            self.assertIn("fix verification", out["required"])

    def test_joined_scope_gets_one_delta_round_outside_the_round_cap(self):
        """D6 (founder 2026-12-20): joined scope gets ONE delta-only round, exempt from ROUND_CAP."""
        with tempfile.TemporaryDirectory() as tmp:
            prior, root = self.prior_run(tmp)
            r2, _ = new_run(tmp, name="r2", spec=SPEC_V2)
            self.assertEqual(prepare(r2, root, "--prior", str(prior))[0], 0)
            (r2 / "inputs" / "spec.snapshot.md").write_text(SPEC_V2)
            joined_spec = SPEC_V2 + "\n## Joined scope\nAlso export the rows as CSV.\n"
            jd, _ = new_run(tmp, name="jd", spec=joined_spec, fired={"security": "adds `export_token`"})
            rc, out = prepare(jd, root, "--prior", str(r2), "--joined")
            self.assertEqual(rc, 0, out)
            self.assertEqual(out["delta"]["mode"], "joined-delta")
            self.assertEqual(out["delta"]["carried"], [])
            st = stage.load_state(jd)
            self.assertEqual((st["round"], st["roundKind"]), (2, "joined-delta"), "the delta round does not count toward the cap")
            self.assertIn("Joined-scope delta round (binding)", (jd / "inputs" / "delta.md").read_text())
            self.assertIn("Review ONLY the joined delta", (jd / "inputs" / "delta.md").read_text())
            self.assertTrue(any("joined delta (outside the round cap)" in n for n in out["notes"]))
            self.assertIn("### Review round: 2 (joined delta)", "\n".join(stage.completion_rules(jd, stage.load_plan(jd), st, [])))
            (jd / "inputs" / "spec.snapshot.md").write_text(joined_spec)
            again, _ = new_run(tmp, name="again", spec=joined_spec + "\nMore scope.\n")
            rc, out = prepare(again, root, "--prior", str(jd), "--joined")
            self.assertEqual((rc, out["hardStopReasons"]), (1, ["joined-delta-used"]), out)
            self.assertIn("## Cut", out["required"])
            rc, out = prepare(again, root, "--prior", str(jd))
            self.assertEqual((rc, out["hardStopReasons"]), (1, ["round-cap"]), "a normal round after it still hits the cap")

    def test_joined_delta_needs_a_prior_review_and_a_changed_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp)
            rc, out = prepare(run, root, "--joined")
            self.assertEqual(rc, 1)
            self.assertIn("--joined needs the spec's prior review", out["errors"][0])
            prior, root = self.prior_run(tmp)
            same, _ = new_run(tmp, name="same", spec=SPEC_V1)
            rc, out = prepare(same, root, "--prior", str(prior), "--joined")
            self.assertEqual(rc, 1, out)
            self.assertIn("unchanged since the prior review", out["errors"][0])

    def test_archive_prevents_resetting_the_round_counter(self):
        with tempfile.TemporaryDirectory() as tmp:
            prior, root = self.prior_run(tmp)
            archive = Path(tmp) / "archive"
            with mock.patch.dict("os.environ", {"SPEC_REVIEW_ARCHIVE": str(archive)}):
                first = stage.archive_run(prior, None)
                r2, _ = new_run(tmp, name="r2", spec=SPEC_V2)
                rc, out = prepare(r2, root)
                self.assertEqual(rc, 1, out)
                self.assertIn(str(first), out["errors"][0])
                rc, out = prepare(r2, root, "--prior", str(first))
                self.assertEqual(rc, 0, out)
                stage.archive_run(r2, None)
                r3, _ = new_run(tmp, name="r3", spec=SPEC_V2)
                for flags in ((), ("--prior", str(first))):
                    rc, out = prepare(r3, root, *flags)
                    self.assertEqual((rc, out["hardStopReasons"]), (1, ["round-cap"]), out)

    def test_an_archive_without_a_round_counter_is_round_one_or_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / "old"
            old.mkdir()
            (old / "state.json").write_text(json.dumps({"prior": None}))
            self.assertEqual(stage.review_round(old), 2)
            (old / "state.json").write_text(json.dumps({"prior": "/some/earlier/run"}))
            self.assertEqual(stage.review_round(old), 3)

    def make_foreign(self, run):
        """Rewrite a run's plan the way an older pipeline version stored it: extra per-lane keys."""
        plan = json.loads((run / "plan.json").read_text())
        plan["run"] = [{**e, "kind": "old"} for e in plan["run"]]
        (run / "plan.json").write_text(json.dumps(plan))

    def test_a_run_planned_by_another_lane_format_is_refused_by_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            prior, root = self.prior_run(tmp)
            self.make_foreign(prior)
            run, _ = new_run(tmp, name="again", spec=SPEC_V2)
            for rc, out in (prepare(run, root, "--prior", str(prior)), scall("synth-prep", "--run", str(prior), "--spec", "spec.md")):
                self.assertEqual((rc, out["ok"]), (1, False), out)
                self.assertIn("different lane format", out["errors"][0])

    def test_an_archived_run_of_another_lane_format_is_skipped_with_a_note(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {stage.ARCHIVE_ENV: str(Path(tmp) / "archive")}):
            prior, root = self.prior_run(tmp)
            archived = Path(tmp) / "archive" / "spec" / "old"
            shutil.copytree(prior, archived)
            run, _ = new_run(tmp, name="again", spec=SPEC_V2)
            self.assertIn("spec already reviewed", prepare(run, root)[1]["errors"][0], "a native archive still demands --prior")
            self.make_foreign(archived)
            rc, out = prepare(run, root)
            self.assertEqual((rc, out["next"], stage.load_state(run)["round"]), (0, "prepare", 1), out)
            self.assertTrue(any("another lane format" in n for n in out["notes"]), out["notes"])

    def test_a_lane_lost_in_round_one_reviews_the_whole_spec_in_round_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            prior, root = self.prior_run(tmp)
            lost = next(l for l in stage.load_state(prior)["lanes"] if l != "edge-case-miner")
            (prior / "envelopes" / f"{lost}.json").unlink(missing_ok=True)
            run, _ = new_run(tmp, name="again", spec=SPEC_V2)
            rc, out = prepare(run, root, "--prior", str(prior))
            self.assertEqual(rc, 0, out)
            self.assertIn(lost, out["delta"]["rerun"])
            self.assertIn("run in full", out["delta"]["why"][lost])

    def test_unseedable_prior_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp)
            rc, out = prepare(run, root, "--prior", str(Path(tmp) / "nothing"))
            self.assertEqual(rc, 1)
            self.assertIn("cannot seed a fix verification", out["errors"][0])


LEGAL = {"legalSurface": "changes `privacy_page`"}
READ = {"register_found": True, "sources_read": ["docs/terms.md"]}
FOUND = [("LEG-1", "CRITICAL"), ("LEG-2", "MAJOR"), ("LEG-3", "MINOR")]
UNITS = [{"id": "F-1", "severity": "CRITICAL", "title": "harm", "seam": "", "members": ["LEG-1"], "lanes": ["legal-auditor"], "applied": None, "falsify": True},
         {"id": "F-2", "severity": "MAJOR", "title": "words", "seam": "", "members": ["LEG-2"], "lanes": ["legal-auditor"], "applied": True, "falsify": False}]


class LegalOutcomeTests(unittest.TestCase):
    def reviewed(self, tmp, name="prior", tier="standard", findings=FOUND, verdict="SURVIVES"):
        run, root = new_run(tmp, name=name, tier=tier, fired=LEGAL)
        full_prepare(run, root)
        answer_all(run)
        envelope(run, "legal-auditor", findings, **READ)
        run_dir.lane_file(run, "legal-auditor").write_text("LEG-1 HARM\n")
        self.merge(run, UNITS, verdict)
        return run, root

    def merge(self, run, units, verdict="SURVIVES"):
        (run / "merged.json").write_text(json.dumps({"units": units}))
        (run / "falsifiers").mkdir(exist_ok=True)
        (run / "falsifiers" / "F-1.json").write_text(json.dumps({"id": "F-1", "verdict": verdict, "evidence": "e"}))

    def next_round(self, tmp, prior, root, name, spec, findings=()):
        """Prepare the next round and let the re-run legal lane report only `findings`."""
        run, _ = new_run(tmp, name=name, spec=spec, fired=LEGAL)
        rc, out = prepare(run, root, "--prior", str(prior))
        if rc:
            return run, out
        self.assertEqual(scall("finish-prepare", "--run", str(run), "--spec", "spec.md")[0], 0)
        envelope(run, "legal-auditor", findings, **READ)
        rc, post = scall("post-review", "--run", str(run), "--spec", "spec.md", "--final")
        self.assertEqual((rc, post["hardStopReasons"]), (0, []), post)
        return run, out

    def reasons(self, run):
        lanes = ",".join(f.stem for f in (run / "envelopes").glob("*.json"))
        return rcall("summary", "--run", str(run), "--lanes", lanes, "--planned", lanes)[1]["hardStopReasons"]

    def ids(self, run):
        return [f["id"] for f in run_dir.read_envelope(run, "legal-auditor")[0]["findings"]]

    def test_a_harm_is_reported_only_after_the_falsifier(self):
        for verdict, stops in (("SURVIVES", True), ("REFUTED", False)):
            with self.subTest(verdict=verdict), tempfile.TemporaryDirectory() as tmp:
                run, root = new_run(tmp, fired=LEGAL)
                full_prepare(run, root)
                answer_all(run)
                envelope(run, "legal-auditor", FOUND[:1], **READ)
                args = ("--run", str(run), "--spec", "spec.md")
                rc, out = scall("post-review", *args)
                self.assertEqual((rc, out["hardStop"], out["hardStopReasons"]), (0, False, []), out)
                self.assertEqual(scall("synth-prep", *args)[0], 0)
                (run / "merged.raw.json").write_text(json.dumps([{"title": "harm", "seam": "x", "members": ["LEG-1"]}]))
                self.assertEqual(scall("falsify-prep", *args)[0], 0)
                (run / "falsifiers" / "F-1.json").write_text(json.dumps({"id": "F-1", "verdict": verdict, "evidence": "e"}))
                rc, out = scall("falsify-check", *args)
                self.assertEqual(rc, 0, out)
                brief = Path(out["reportArgs"]["briefPath"]).read_text()
                self.assertEqual(any("HARD STOP" in n for n in out["notes"]), stops, out["notes"])
                self.assertEqual("bold HARD STOP banner" in brief, stops)
                self.assertEqual("change the product or the words without waiting" in brief, stops)
                self.assertNotIn("until the founder decides", brief)
                self.assertIn("### Legal items for the founder", brief)

    def test_round_two_keeps_a_harm_the_rerun_lane_left_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            prior, root = self.reviewed(tmp)
            run, out = self.next_round(tmp, prior, root, "r2", SPEC_V2)
            self.assertEqual(out["delta"]["rerun"], ["legal-auditor"], "WORDS was applied, HARM was not")
            self.assertEqual(self.ids(run), ["LEG-1", "LEG-3"])
            self.assertEqual(self.reasons(run), ["legal"])
            self.assertIn("LEG-1 [CRITICAL]", run_dir.lane_file(run, "legal-auditor").read_text())
            scall("post-review", "--run", str(run), "--spec", "spec.md", "--final")
            self.assertEqual(self.ids(run), ["LEG-1", "LEG-3"], "a second post-review adds nothing twice")

    def test_a_reused_id_never_replaces_the_kept_harm(self):
        with tempfile.TemporaryDirectory() as tmp:
            prior, root = self.reviewed(tmp)
            run, _ = self.next_round(tmp, prior, root, "r2", SPEC_V2, [("LEG-1", "MINOR")])
            self.assertEqual(self.ids(run), ["LEG-1", "LEG-1R1", "LEG-3"])
            self.assertEqual(self.reasons(run), ["legal"])

    def test_a_refuted_or_fixed_and_rechecked_harm_is_gone_in_round_two(self):
        for verdict, applied in (("REFUTED", None), ("SURVIVES", True)):
            with self.subTest(verdict=verdict), tempfile.TemporaryDirectory() as tmp:
                prior, root = self.reviewed(tmp)
                self.merge(prior, [{**UNITS[0], "applied": applied}, UNITS[1]], verdict)
                run, _ = self.next_round(tmp, prior, root, "r2", SPEC_V2)
                self.assertEqual(self.ids(run), ["LEG-3"])
                self.assertEqual(self.reasons(run), [])

    def test_one_legal_only_third_round_while_a_harm_stands_and_no_fourth(self):
        with tempfile.TemporaryDirectory() as tmp:
            prior, root = self.reviewed(tmp)
            r2, _ = self.next_round(tmp, prior, root, "r2", SPEC_V2)
            r3, out = self.next_round(tmp, r2, root, "r3", SPEC_V1)
            self.assertEqual(out["delta"]["rerun"], ["legal-auditor"])
            self.assertIn("codebase-verifier", out["delta"]["carried"])
            self.assertEqual(stage.load_state(r3)["round"], 3)
            self.assertEqual(self.reasons(r3), ["legal"])
            _, out = self.next_round(tmp, r3, root, "r4", SPEC_V2)
            self.assertEqual((out["ok"], out["hardStopReasons"], out["round"]), (False, ["round-cap", "legal"], 4))
            self.assertIn("the founder decides it as a product choice", out["required"])

    def test_no_third_round_once_the_harm_is_cleared(self):
        with tempfile.TemporaryDirectory() as tmp:
            prior, root = self.reviewed(tmp)
            self.merge(prior, [{**UNITS[0], "applied": True}, UNITS[1]])
            r2, _ = self.next_round(tmp, prior, root, "r2", SPEC_V2)
            _, out = self.next_round(tmp, r2, root, "r3", SPEC_V1)
            self.assertEqual((out["ok"], out["hardStopReasons"]), (False, ["round-cap"]))

    def test_a_plan_without_the_legal_lane_cannot_drop_a_standing_harm(self):
        with tempfile.TemporaryDirectory() as tmp:
            prior, root = self.reviewed(tmp)
            run, _ = new_run(tmp, name="r2", spec=SPEC_V2)
            for extra in ((), ("--joined",)):
                rc, out = prepare(run, root, "--prior", str(prior), *extra)
                self.assertEqual(rc, 1, out)
                self.assertIn("unrefuted legal HARM", out["errors"][0])

    def test_check_report_wants_every_legal_item_and_words_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, _ = self.reviewed(tmp)
            row = "| F-2, LEG-2 | WORDS: terms page: new sentence | NOW | test: `t` | - | - | - |\n"
            table = "### Carried obligations\n| ID | Obligation | Scope | Proof | Repro | Owner | Close-by |\n|---|---|---|---|---|---|---|\n"
            items = "### Legal items for the founder\n- LEG-3: a new company receives personal data\n\n"

            def errs(text):
                (run / "review-report.md").write_text(text)
                out = rcall("check-report", "--run", str(run), "--lanes", "legal-auditor", "--manifest", "legal-auditor", "--skipped", "")[1]
                return [e for e in out["errors"] if "LEGAL item" in e or "WORDS" in e]

            self.assertEqual(errs(items + table + row), [])
            self.assertTrue(any("LEGAL item LEG-3 is missing" in e for e in errs(table + row)))
            self.assertTrue(any("WORDS finding LEG-2 is owed work" in e for e in errs(items + table)))
            abuse = errs(items + table + row + row.replace("F-2, LEG-2", "F-1, LEG-1"))
            self.assertTrue(any("LEG-1 is not a WORDS finding" in e or "F-1, LEG-1 is not" in e for e in abuse), abuse)


class SynthesizeTests(unittest.TestCase):
    def setup_review(self, tmp, lost=(), **kw):
        run, root = new_run(tmp, **kw)
        full_prepare(run, root)
        answer_all(run, {"codebase-verifier": [("CB-1", "CRITICAL")]})
        for label in lost:
            (run / "envelopes" / f"{label}.json").unlink()
        return run, root

    def post(self, run):
        return scall("post-review", "--run", str(run), "--spec", "spec.md")

    def synth(self, run):
        return scall("synth-prep", "--run", str(run), "--spec", "spec.md")

    def test_a_lost_required_lane_keeps_blocking_every_gate(self):
        """Floors, the frontier judge and every security-tagged lane: a review without one never reads as complete."""
        cases = [("standard", "frontier-judge"), ("standard", "completeness-reviewer"), ("critical", "security-miner"),
                 ("critical", "adversarial-reviewer")]
        for tier, label in cases:
            with self.subTest(tier=tier, lane=label), tempfile.TemporaryDirectory() as tmp:
                run, _ = self.setup_review(tmp, lost=[label], tier=tier)
                for _ in range(3):
                    rc, out = self.post(run)
                    self.assertEqual((rc, out["failed"]), (1, [label]), out)
                    self.assertEqual([l["label"] for l in out["relaunch"]["lanes"]], [label])
                rc, out = self.synth(run)
                self.assertEqual((rc, out["failed"]), (1, [label]), out)
                self.assertIn("review is incomplete", out["errors"][0])
                self.assertNotIn("synth", stage.load_state(run))

    def test_malformed_envelope_is_treated_as_a_lost_lane(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, _ = self.setup_review(tmp)
            for text in ("not json", json.dumps({"lane": "frontier-judge", "findings": "bad"})):
                (run / "envelopes" / "frontier-judge.json").write_text(text)
                self.assertEqual(self.post(run)[1]["failed"], ["frontier-judge"])
                self.assertEqual(self.synth(run)[1]["failed"], ["frontier-judge"])

    def test_an_optional_lane_gets_one_relaunch_then_is_reported_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp)
            optional = next(e["label"] for e in stage.load_plan(run)["run"] if not stage.required(e, stage.load_plan(run)))
            full_prepare(run, root)
            answer_all(run)
            (run / "envelopes" / f"{optional}.json").unlink()
            rc, out = self.post(run)
            self.assertEqual((rc, out["failed"]), (1, [optional]), out)
            rc, out = self.post(run)
            self.assertEqual(rc, 0, out)
            self.assertTrue(any(n.startswith(f"{optional}: FAILED after a relaunch") for n in out["notes"]), out["notes"])
            rc, out = self.synth(run)
            self.assertEqual((rc, out["failedLanes"]), (0, [optional]), out)
            self.assertNotIn(optional, out["lanesOk"])

    def test_unanswered_questions_stop_synthesis_unless_dropped_at_the_ceiling(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, _ = self.setup_review(tmp)
            envelope(run, "edge-case-miner", [], [])
            rc, out = self.synth(run)
            self.assertEqual(rc, 1, out)
            self.assertIn("edge-case-miner: unanswered", out["errors"][0])
            stage.save_state(run, {**stage.load_state(run), "dropped": ["edge-case-miner"]})
            rc, out = self.synth(run)
            self.assertEqual(rc, 0, out)
            self.assertTrue(any("left unanswered at the ceiling stop" in n for n in out["notes"]))

    def test_all_good_goes_straight_to_the_merge_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, _ = self.setup_review(tmp)
            rc, out = self.synth(run)
            self.assertEqual((rc, out["failedLanes"]), (0, []), out)
            self.assertIn("frontier-judge", out["lanesOk"])
            self.assertTrue(out["mergeNeeded"])
            self.assertEqual(out["mergeArgs"]["stage"], "merge")

    def test_full_synthesis_path_writes_brief_checks_report_and_lane_spend(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = self.setup_review(tmp)
            self.assertEqual(self.synth(run)[0], 0)
            (run / "merged.raw.json").write_text(json.dumps([{"title": "bad", "seam": "x.ts", "members": ["CB-1"]}]))
            rc, out = scall("falsify-prep", "--run", str(run), "--spec", "spec.md")
            self.assertEqual((rc, out["falsifyNeeded"]), (0, True), out)
            rc, out = scall("falsify-check", "--run", str(run), "--spec", "spec.md")
            self.assertTrue(out["redo"] and out["falsifyArgs"]["batches"], "a missing verdict asks for ONE retry of that batch")
            self.assertEqual(scall("falsify-check", "--run", str(run), "--spec", "spec.md")[0], 1)
            (run / "falsifiers" / "F-1.json").write_text(json.dumps({"id": "F-1", "verdict": "SURVIVES", "evidence": "e"}))
            st = stage.load_state(run)
            st.pop("falsifyRetried", None)
            stage.save_state(run, st)
            review_path = Path(tmp) / "root" / "spec.review.md"
            rc, out = scall("falsify-check", "--run", str(run), "--spec", "spec.md", "--review-path", str(review_path))
            self.assertEqual((rc, out["redo"]), (0, False), out)
            brief = Path(out["reportArgs"]["briefPath"]).read_text()
            self.assertIn("### Falsifier wave: 1 dispatched over 1 CRITICAL/MAJOR — 0 REFUTED, 1 SURVIVES.", brief)
            self.assertIn("token ceiling 40000000", brief)
            self.assertIn("| codebase-verifier | run |", brief)
            self.assertEqual(run_dir.find_placeholders(brief), [])
            self.assertIn("Do not read this skill's scripts", brief)
            self.assertIn("dossier.md", brief, "no spend stop: ground truth stays an input")
            for line in ("### Done scenario: `pytest tests/e2e/test_f.py` on the test org", "### Review round: 1", '"### Cut from this spec"', "at most 5 distinct must-fix finding ids", "### What this spec is about", "- Who it is for:", "In plain words", "| Scope | Proof | Repro |"):
                self.assertIn(line, brief)
            self.assertNotIn("### Spec delta:", brief, "round 1 has no delta")
            stop = {"total": 3, "ratio": 1.9, "tokenCeiling": 2, "warn": True, "stop": True}
            lean, _ = stage.report_prompt(run, stage.load_plan(run), stage.load_state(run), stop,
                                          types.SimpleNamespace(spec="spec.md", investigation=""))
            self.assertIn("SPEND STOP is in force", lean)
            self.assertNotIn("dossier.md", lean, "at a spend stop the writer skips the dossier")
            manifest = ",".join(stage.load_state(run)["manifestLabels"])
            skipped = set(stage.load_state(run)["skippedLabels"])
            labels = "\n".join(f"| {l} | SKIPPED (gate: n/a) | - |" if l in skipped else f"| {l} | run | x |" for l in stage.load_state(run)["manifestLabels"])
            (run / "review-report.md").write_text(
                "## Spec Review - Final Report\n\n" + ABOUT + "### Falsifier wave: 1 dispatched over 1 CRITICAL/MAJOR — 0 REFUTED, 1 SURVIVES.\n\n"
                f"### Lane manifest\n{labels}\n\n1. [F-1] [CRITICAL] CB-1 SURVIVES\n"
                "\n### Primitive map\n| Capability | Existing primitive (file:line) | Verdict | Reason if NEW |\n|---|---|---|---|\n"
                "| run ledger | src/ledger.py:12 | REUSE | - |\n"
                "\n### Cut from this spec\n- bulk import -> dropped\n"
                "\n### Carried obligations\n| ID | Obligation | Proof |\n|---|---|---|\n| F-1 | fix holds | test: `t` |\n\n" + "x" * 500)
            archive = Path(tmp) / "archive"
            with mock.patch.dict("os.environ", {"SPEC_REVIEW_ARCHIVE": str(archive)}):
                rc, out = scall("report-check", "--run", str(run))
            self.assertEqual(rc, 0, out)
            self.assertEqual("### What this spec is about\n" + out["about"], ABOUT.strip(), "the main session gets the opening to repeat")
            verdict = review_path.read_text()
            self.assertIn("### Full report: " + str(archive.resolve() / "spec" / run.name / "review-report.md"), verdict)
            self.assertNotIn("### Lane manifest", verdict, "D3: the committed report is the short verdict")
            self.assertIn("### Cut from this spec", verdict)
            sp = json.loads((run / "lane-spend.json").read_text())
            self.assertEqual(sp["checkpoints"][-1]["at"], "final")
            self.assertTrue(manifest)
            kept = archive.resolve() / "spec" / run.name
            self.assertEqual(out["archivePath"], str(kept), "archived under <base>/<spec stem>/<run name>")
            for name in ("review-report.md", "lane-spend.json", "merged.json", "inputs/spec.snapshot.md"):
                self.assertTrue((kept / name).is_file(), f"the archive holds {name}, so a later --prior can seed from it")
            self.assertEqual(json.loads((kept / "state.json").read_text())["archivePath"], str(kept))
            self.assertEqual(scall("mark-applied", "--run", str(run), "--ids", "F-1")[0], 0)
            st = stage.load_state(run)
            stage.save_state(run, {**st, "round": 2, "specDelta": {"added": 30, "deleted": 4}})
            brief2, _ = stage.report_prompt(run, stage.load_plan(run), stage.load_state(run), stop, types.SimpleNamespace(spec="spec.md", investigation=""))
            self.assertIn("### Spec delta: +30/-4 lines", brief2)
            self.assertIn("scope-growth", brief2)
            with mock.patch.dict("os.environ", {"SPEC_REVIEW_ARCHIVE": str(archive)}):
                rc, out = scall("report-check", "--run", str(run))
            self.assertEqual(rc, 1)
            self.assertTrue(any("### Review round: 2" in e for e in out["errors"]), out)
            units = json.loads((kept / "merged.json").read_text())["units"]
            self.assertTrue(units[0]["applied"], "mark-applied after report-check reaches the archive too")



WHY_ANSWERS = {f"q{i}": f"answer {i}" for i in range(1, 8)}
WHY_RECORD = "\n".join(f"record line {i}" for i in range(10))


def why_run(tmp, tier="standard", **kw):
    run, root = new_run(tmp, tier=tier, **kw)
    (run / "inputs" / "why-gate.json").unlink()
    return run, root


def why_envelope(run, verdict="PROCEED", answers=WHY_ANSWERS, record=WHY_RECORD):
    (run / "why-gate.json").write_text(json.dumps({"verdict": verdict, "answers": answers, "whyRecord": record}))


def why(run, *extra):
    return scall("why-gate", "--run", str(run), "--spec", "spec.md", "--root", str(run.parent / "root"), *extra)


class WhyGateTests(unittest.TestCase):
    def test_prepare_refuses_until_the_gate_passes_and_the_lane_prompt_is_filled(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = why_run(tmp)
            rc, out = prepare(run, root)
            self.assertEqual((rc, out["hardStop"], out["hardStopReasons"]), (1, True, ["why-gate"]))
            rc, out = why(run, "--ticket", "TICKET-1")
            self.assertEqual((rc, out["whyGate"], out["workflow"]["stage"]), (0, "pending", "why"))
            prompt = (run / "prompts" / "why-gate.md").read_text()
            self.assertTrue(prompt.startswith("ROLE: why-gate\n"))
            self.assertIn("TICKET-1", prompt)
            self.assertIn("Goal: g", prompt)
            self.assertIn(str(run), prompt, "the run dir must be named so lane_spend counts this lane")
            self.assertEqual(run_dir.find_placeholders(prompt), [])
            self.assertEqual(prepare(run, root)[0], 1, "pending still refuses")

    def test_proceed_writes_the_why_record_into_inputs_and_context_and_unblocks_prepare(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = why_run(tmp)
            why(run)
            why_envelope(run)
            rc, out = why(run, "--check")
            self.assertEqual((rc, out["whyGate"], out["verdict"]), (0, "pass", "PROCEED"))
            self.assertIn("record line 9", (run / "inputs" / "why-record.md").read_text())
            self.assertIn("record line 0", (run / "inputs" / "context.md").read_text())
            why(run, "--check")
            self.assertEqual((run / "inputs" / "context.md").read_text().count("record line 0"), 1, "idempotent")
            self.assertEqual(prepare(run, root)[0], 0)

    def test_simplify_and_wrong_route_hard_stop_and_block_prepare(self):
        for verdict in ("SIMPLIFY", "WRONG-ROUTE"):
            with tempfile.TemporaryDirectory() as tmp:
                run, root = why_run(tmp)
                why(run)
                why_envelope(run, verdict=verdict, record="")
                rc, out = why(run, "--check")
                self.assertEqual((rc, out["hardStop"], out["verdict"]), (1, True, verdict))
                self.assertIn("grill the founder with a recommended answer BEFORE any review lane runs", out["required"])
                self.assertFalse((run / "inputs" / "why-record.md").exists())
                rc, out = prepare(run, root)
                self.assertEqual((rc, out["hardStopReasons"], out["verdict"]), (1, ["why-gate"], verdict))
                why(run)
                self.assertFalse((run / "why-gate.json").exists(), "a rerun clears the stale envelope")
                self.assertEqual(prepare(run, root)[0], 1)

    def test_malformed_envelopes_are_rejected_not_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = why_run(tmp)
            why(run)
            self.assertEqual(why(run, "--check")[0], 1, "no envelope")
            for env in ({"verdict": "MAYBE", "answers": WHY_ANSWERS},
                        {"verdict": "PROCEED", "answers": {**WHY_ANSWERS, "q4": " "}, "whyRecord": WHY_RECORD},
                        {"verdict": "PROCEED", "answers": {k: v for k, v in WHY_ANSWERS.items() if k != "q7"}, "whyRecord": WHY_RECORD},
                        {"verdict": "PROCEED", "answers": WHY_ANSWERS, "whyRecord": ""},
                        {"verdict": "PROCEED", "answers": WHY_ANSWERS, "whyRecord": "x\n" * 40}):
                (run / "why-gate.json").write_text(json.dumps(env))
                rc, out = why(run, "--check")
                self.assertEqual((rc, out["ok"]), (1, False), env)
                self.assertNotIn("hardStop", out)
            self.assertEqual(prepare(run, root)[0], 1)

    def test_hotfix_and_docs_only_skip_and_the_reason_prints_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = why_run(tmp, tier="hotfix")
            rc, out = why(run)
            self.assertEqual((rc, out["whyGate"], "hotfix" in out["skipReason"]), (0, "skipped", True))
            self.assertNotIn("skipReason", why(run)[1], "the skip reason is printed once")
            self.assertEqual(prepare(run, root)[0], 0)
        with tempfile.TemporaryDirectory() as tmp:
            run, root = why_run(tmp)
            rc, out = why(run, "--docs-only", "only edits docs/runbooks")
            self.assertEqual((rc, out["whyGate"], out["skipReason"]), (0, "skipped", "docs-only spec: only edits docs/runbooks"))
            self.assertEqual(prepare(run, root)[0], 0)

    def test_standard_run_without_a_done_scenario_is_refused_before_any_lane(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = why_run(tmp)
            (run / "inputs" / "context.md").write_text("Goal: g\nTrigger: t\nSmallest working feature: f\n")
            for rc, out in (why(run), prepare(run, root)):
                self.assertEqual(rc, 1)
                self.assertIn("Done scenario:", out["errors"][0])
            self.assertFalse((run / "prompts" / "why-gate.md").exists(), "no lane prompt before the refusal clears")
        with tempfile.TemporaryDirectory() as tmp:
            run, root = new_run(tmp, tier="light")
            (run / "inputs" / "context.md").write_text("Goal: g\nTrigger: t\n")
            self.assertEqual(stage.done_scenario_errors(run), [], "light needs no done scenario")

    def test_rereview_with_prior_needs_no_new_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = why_run(tmp)
            prior, _ = new_run(tmp, name="prior")
            full_prepare(prior, root)
            rc, out = prepare(run, root, "--prior", str(prior))
            self.assertNotEqual(out.get("hardStopReasons"), ["why-gate"])

    def test_why_gate_spend_is_counted_in_the_run_total_without_raising_the_ceiling(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, _ = why_run(tmp)
            d = Path(tmp) / "wf"
            d.mkdir()
            why(run)
            brief = f"ROLE: why-gate\nYour complete, already-filled brief is the file {run}/prompts/why-gate.md."
            rec = [{"type": "user", "message": {"role": "user", "content": brief}},
                   {"type": "assistant", "message": {"id": "m1", "role": "assistant", "usage": {"output_tokens": 1234}}}]
            (d / "agent-w.jsonl").write_text("\n".join(json.dumps(r) for r in rec))
            sp = lane_spend.run_spend(str(run), "sid", stage.load_plan(run)["budget"]["tokenCeiling"], wf_dirs=[d])
            self.assertEqual((sp["roles"]["why-gate"]["total"], sp["total"], sp["tokenCeiling"]), (1234, 1234, 40_000_000))


if __name__ == "__main__":
    unittest.main()
