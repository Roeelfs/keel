#!/usr/bin/env python3
"""Tests for stage.admission_gate: the spec-review admission check, end to end through the real admit.py.
Rules: ../../sessions-to-chips/specs/2026-11-30-spec-review-admission-check.md (Tests 1-21) and
../../sessions-to-chips/specs/2026-12-01-parked-work-pool.md (Tests 22-27).

Isolation: every test runs on its own temp programs dir (WORK_STATE_PROGRAMS), temp run dirs, and the worktree's
admit.py through SPEC_REVIEW_ADMIT_PY. The store paths admit.py reads are pointed at a temp root before import."""
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
S2C = HERE.parent.parent / "sessions-to-chips" / "scripts"
ADMIT = S2C / "admit.py"
TMP = tempfile.mkdtemp(prefix="admission-gate-test-")
STORE_ENV = {"S2C_CLAUDE_HOME": TMP, "S2C_STORE": os.path.join(TMP, "store"), "S2C_SESSION_INDEX": os.path.join(TMP, "index.json"),
             "WORK_STATE_PROGRAMS": os.path.join(TMP, "programs"), "WORK_STATE_DIR": os.path.join(TMP, "ws"),
             "WORK_STATE_LANE_ROWS": os.path.join(TMP, "lanes.jsonl"), "WORK_STATE_ANALYTICS": os.path.join(TMP, "analytics.jsonl"),
             "RENDER_STATE_NO_OPEN": "1"}
os.environ.update(STORE_ENV)
sys.path.insert(0, str(HERE))
sys.path.append(str(S2C))
import admit as ad  # noqa: E402
import admit_schema as sc  # noqa: E402
import stage  # noqa: E402
import test_stage as ts  # noqa: E402

S1, S2, OVS = "local_5e551001", "local_5e551002", "local_0e0e0e0e"
OVERRIDE_LINE = '--admission-override "<the founder\'s words>"'


class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.programs = self.tmp / "programs"
        self.programs.mkdir()
        self.env(SPEC_REVIEW_ADMIT_PY=str(ADMIT), WORK_STATE_PROGRAMS=str(self.programs), CLAUDE_SESSION_ID=S1)
        self.now = dt.datetime.now(dt.timezone.utc)

    def env(self, **kw):
        p = mock.patch.dict(os.environ, kw)
        p.start()
        self.addCleanup(p.stop)

    def ready(self):
        (self.programs / "overseer.json").write_text(json.dumps({"program": "overseer", "goal": "g", "manager_session": OVS,
                                                                 "updated_at": ad.st.now_iso(self.now.timestamp())}))
        (self.programs / "admissions.jsonl").touch()

    # --- the run side -------------------------------------------------------------------------------------------
    def run_dir(self, name="run", tier="standard", why_done=False, **kw):
        run, root = ts.new_run(str(self.tmp), tier=tier, name=name, **kw)
        if not why_done:
            (run / "inputs" / "why-gate.json").unlink()
        return run, root

    def why(self, run, *extra):
        return ts.scall("why-gate", "--run", str(run), "--spec", "spec.md", "--root", str(run.parent / "root"), *extra)

    def prepare(self, run, *extra):
        return ts.scall("prepare", "--run", str(run), "--spec", "spec.md", "--root", str(run.parent / "root"), *extra)

    def finish(self, run):
        return ts.scall("finish-prepare", "--run", str(run), "--spec", "spec.md")

    def receipts(self, run):
        return stage.receipts(run)

    def text(self, out):
        return "\n".join(out.get("output") or out.get("admissionOutput") or out.get("notes") or [])

    # --- the ledger side ----------------------------------------------------------------------------------------
    def led(self):
        return sc.Ledger(str(self.programs))

    def rows(self, verb=None):
        return [r for rs in self.led().ids.values() for r in rs if verb is None or r["verb"] == verb]

    def decide(self, verb, aid, **kw):
        kw.setdefault("revisit_when", "next week" if verb == "park" else None)
        return ad.decide(self.now, OVS, verb, "overseer", aid, kw.pop("reason", "not this week"), programs=str(self.programs), rows={}, **kw)

    def rule(self, verdict="admit", aid=None, new=None, quote="Approve", **kw):
        return ad.ruling(self.now, OVS, verdict, quote, "r", aid, new, programs=str(self.programs), rows={}, **kw)

    def census(self, ticket, verdict="park", **kw):
        if verdict == "park":
            kw.setdefault("revisit_when", "after launch")
            kw.setdefault("rank", "PARKED")
        else:
            kw.setdefault("rank", "NOW")
        return self.rule(verdict, new={"ticket": ticket, "track": "core", "kind": "census", "blocks": []}, **kw)[0].split()[0]

    def review_req(self, ticket, session=S2, now=None):
        out = ad.request(now or self.now, session, ticket, "core", "review", "w", "why", "cut", 2, programs=str(self.programs), rows={})
        return next(ln.split()[1] for ln in out if ln.startswith("id adm-"))

    def ledger_bytes(self):
        p = self.programs / "admissions.jsonl"
        return "dir" if p.is_dir() else p.read_bytes() if p.exists() else None

    def pending(self, run, ticket):
        rc, out = self.why(run, "--ticket", ticket)
        self.assertEqual((rc, out["hardStopReasons"]), (1, ["admission"]), out)
        return self.receipts(run)[-1]["id"]

    def spec_req(self, ticket, session=S2):
        out = ad.request(self.now, session, ticket, "core", "spec", "w", "why", "cut", 18, programs=str(self.programs), rows={})
        return next(ln.split()[1] for ln in out if ln.startswith("id adm-"))

    # --- tests --------------------------------------------------------------------------------------------------
    def test_1_no_lane_prompt_written_before_an_admitting_verdict(self):
        self.ready()
        run, _ = self.run_dir()
        rc, out = self.why(run, "--ticket", "T-1")
        self.assertEqual((rc, out["hardStop"], out["hardStopReasons"], out["admission"]), (1, True, ["admission"], "stop"))
        self.assertFalse((run / "prompts" / "why-gate.md").exists())
        r = self.receipts(run)[-1]
        self.assertEqual((r["decision"], r["state"], r["filed"], r["checkpoint"]), ("stop", "pending", "new", "why-gate"))
        self.assertEqual(stage.load_state(run)["admission"], "stopped")
        self.assertIn("ledger-only: overseer", self.text(out))

    def test_2_none_files_one_request_and_a_rerun_files_nothing(self):
        self.ready()
        run, _ = self.run_dir()
        aid = self.pending(run, "T-2")
        before = self.ledger_bytes()
        self.assertEqual(self.pending(run, "T-2"), aid)
        self.assertEqual(self.ledger_bytes(), before)
        self.assertEqual(len(self.rows("request")), 1)
        self.assertEqual([r["filed"] for r in self.receipts(run)], ["new", None])
        self.assertIn("rerun when the verdict lands: python3 ", self.text(self.why(run, "--ticket", "T-2")[1]))

    def test_3_admitted_proceeds_and_writes_a_proceed_receipt(self):
        self.ready()
        run, _ = self.run_dir()
        aid = self.pending(run, "T-3")
        self.decide("admit", aid, reason="go")
        rc, out = self.why(run, "--ticket", "T-3")
        self.assertEqual((rc, out["whyGate"], out["admission"]), (0, "pending", "proceed"), out)
        self.assertTrue((run / "prompts" / "why-gate.md").exists())
        self.assertIn(f"admission: {aid} admitted by overseer", out["admissionOutput"])
        r = self.receipts(run)[-1]
        self.assertEqual((r["decision"], r["id"], r["state"], r["decided_by"]), ("proceed", aid, "admitted", "overseer"))
        self.assertNotIn("admission", stage.load_state(run))

    def test_4_amended_clamps_tier_and_lanes_and_prints_changes(self):
        self.ready()
        run, _ = self.run_dir()
        aid = self.pending(run, "T-4")
        self.decide("amend", aid, changes="cut section 3", ceiling=ad._ceiling(review_tier="light", lanes_max=3, cut="one pass"))
        rc, out = self.why(run, "--ticket", "T-4")
        self.assertEqual((rc, out["whyGate"]), (0, "pending"), out)
        text = self.text(out)
        self.assertIn("cut section 3 -- apply these to the spec before the review lanes run", text)
        self.assertIn("ceiling: tier standard -> light, lanes 6 -> 3", text)
        self.assertIn('"cut": "one pass"', text, "the rest of the ceiling is printed verbatim")
        plan = stage.load_plan(run)
        self.assertEqual((plan["tier"], plan["planned"], plan["ceiling"]["from_id"]), ("light", 3, aid))
        self.assertEqual(json.loads((run / "plan.pre-ceiling.json").read_text())["tier"], "standard")
        self.assertEqual(self.receipts(run)[-1]["ceiling_result"], plan["ceiling"])

    def test_spec_admission_refuses_a_floor_above_the_recorded_tier(self):
        self.ready()
        run, _ = self.run_dir(fired={"security": "adds authz"})
        aid = self.spec_req("T-FREEZE")
        self.decide("admit", aid, ceiling=ad._ceiling(review_tier="light"))
        rc, out = self.why(run, "--ticket", "T-FREEZE")
        self.assertEqual((rc, out["hardStopReasons"]), (1, ["admission"]), out)
        self.assertIn("scope freeze: review tier light -> standard", self.text(out))
        self.assertIn(f"ruling --id {aid} --verdict amend --review-tier standard", self.text(out))
        ad.ruling(self.now, OVS, "amend", "Absorb authz", "absorb", aid, changes="include authz",
                  ceiling=ad._ceiling(review_tier="standard"), programs=str(self.programs), rows={})
        rc, out = self.why(run, "--ticket", "T-FREEZE")
        self.assertEqual((rc, out["admission"]), (0, "proceed"), out)

    def test_5_parked_and_killed_stop_with_reason_revisit_and_appeal_command(self):
        self.ready()
        run, _ = self.run_dir()
        aid = self.pending(run, "T-5")
        self.decide("park", aid, reason="not this week", revisit_when="after the launch")
        rc, out = self.why(run, "--ticket", "T-5")
        text = self.text(out)
        self.assertEqual(rc, 1)
        self.assertIn("not this week", text)
        self.assertIn("revisit when: after the launch", text)
        self.assertIn(f"appeal --id {aid} --text", text)
        self.env(CLAUDE_SESSION_ID=S2)
        text = self.text(self.why(run, "--ticket", "T-5")[1])
        self.assertNotIn("appeal --id", text, "a caller that is not a requester gets the override line")
        self.assertIn(OVERRIDE_LINE, text)
        self.env(CLAUDE_SESSION_ID=S1)
        run2, _ = self.run_dir("run2")
        kid = self.pending(run2, "T-5k")
        self.decide("kill", kid, reason="duplicate of T-5")
        rc, out = self.why(run2, "--ticket", "T-5k")
        self.assertEqual((rc, self.receipts(run2)[-1]["state"]), (1, "killed"))
        self.assertIn("duplicate of T-5", self.text(out))
        self.assertIn(f"appeal --id {kid}", self.text(out))

    def test_6_timed_out_and_appealed_stop_and_print_the_override_line(self):
        self.ready()
        run, _ = self.run_dir()
        self.review_req("T-6", session=S1, now=self.now - dt.timedelta(days=30))
        rc, out = self.why(run, "--ticket", "T-6")
        self.assertEqual((rc, self.receipts(run)[-1]["state"]), (1, "timed-out"))
        self.assertIn("the founder holds it (Needs you on the index)", self.text(out))
        self.assertIn(f"why-gate --run {run}", self.text(out))
        self.assertIn(OVERRIDE_LINE, self.text(out))
        run2, _ = self.run_dir("run2")
        aid = self.pending(run2, "T-6a")
        self.decide("park", aid)
        ad.appeal(self.now, S1, aid, "it blocks the launch", programs=str(self.programs), rows={})
        rc, out = self.why(run2, "--ticket", "T-6a")
        self.assertEqual((rc, self.receipts(run2)[-1]["state"]), (1, "appealed"))
        self.assertIn("appealed: the founder holds it", self.text(out))
        self.assertIn(OVERRIDE_LINE, self.text(out))

    def test_7_census_ruling_admits_without_a_new_request(self):
        self.ready()
        cid = self.census("T-7", "admit", quote="Approve all four")
        run, _ = self.run_dir()
        rc, out = self.why(run, "--ticket", "T-7")
        self.assertEqual(rc, 0, out)
        self.assertIn(f"admission: {cid} standing ruling (NOW)", out["admissionOutput"])
        self.assertIn('founder: "Approve all four"', out["admissionOutput"])
        self.assertEqual(self.rows("request"), [])
        self.assertEqual(self.receipts(run)[-1]["state"], "ruled")

    def test_8_override_writes_one_ruling_row_and_refuses_when_not_needed(self):
        self.ready()
        run, _ = self.run_dir()
        aid = self.pending(run, "T-8")
        rc, out = self.why(run, "--ticket", "T-8", "--admission-override", "")
        self.assertEqual((rc, out["errors"]), (1, ["--admission-override needs the founder's words"]))
        rc, out = self.why(run, "--ticket", "T-8", "--admission-override", "Run it now, prod is down")
        self.assertEqual((rc, out["admission"]), (0, "override"), out)
        rulings = self.rows("ruling")
        self.assertEqual(len(rulings), 1)
        self.assertEqual((rulings[0]["id"], rulings[0]["quote"], rulings[0]["session"], rulings[0]["reason"]),
                         (aid, "Run it now, prod is down", S1, "spec-review override"))
        r = self.receipts(run)[-1]
        self.assertEqual((r["decision"], r["id"], r["requester"]), ("override", aid, S1))
        before = self.ledger_bytes()
        rc, out = self.why(run, "--ticket", "T-8", "--admission-override", "again")
        self.assertEqual((rc, out["admission"]), (1, "refused"))
        self.assertIn("override not needed", self.text(out))
        self.assertEqual(self.ledger_bytes(), before)
        self.assertNotEqual(stage.load_state(run).get("admission"), "stopped", "a needless override does not stop the run")

    def test_9_hotfix_waits_like_any_tier_and_is_never_clamped(self):
        self.ready()
        run, _ = self.run_dir(tier="hotfix")
        planned = stage.load_plan(run)["planned"]
        aid = self.pending(run, "T-9")
        self.decide("amend", aid, changes="smaller", ceiling=ad._ceiling(review_tier="light", lanes_max=1))
        rc, out = self.why(run, "--ticket", "T-9")
        self.assertEqual((rc, out["whyGate"]), (0, "skipped"), out)
        plan = stage.load_plan(run)
        self.assertEqual((plan["tier"], plan["planned"]), ("hotfix", planned))
        self.assertIn("hotfix", plan["ceiling"]["note"])

    def test_10_prepare_with_prior_runs_the_check(self):
        self.ready()
        self.census("T-10p", "admit")
        prior, root = self.run_dir("prior", why_done=True)
        (prior / "inputs" / "admission.jsonl").write_text("")
        self.assertEqual(self.prepare(prior, "--ticket", "T-10p")[0], 0)
        ts.write_codex_miner(prior)
        ts.rcall("extract-finish", "--run", str(prior))
        self.assertEqual(self.finish(prior)[0], 0)
        run, _ = self.run_dir()
        rc, out = self.prepare(run, "--prior", str(prior), "--ticket", "T-10", "--track", "core")
        self.assertEqual((rc, out["hardStopReasons"]), (1, ["admission"]), out)
        r = self.receipts(run)[-1]
        self.assertEqual((r["checkpoint"], r["key"], r["state"]), ("prepare", {"ticket": "T-10", "kind": "review", "track": "core"}, "pending"))
        self.decide("admit", r["id"])
        rc, out = self.prepare(run, "--prior", str(prior))
        self.assertEqual(rc, 0, out)
        self.assertIn(f"admission: proceed {r['id']} admitted", out["notes"])
        self.assertIn("delta", out)

    def test_11_fail_open_without_admit_py_or_overseer_and_receipt_says_skipped(self):
        run, _ = self.run_dir(why_done=True)
        self.env(SPEC_REVIEW_ADMIT_PY=str(self.tmp / "absent" / "admit.py"))
        rc, out = self.prepare(run)
        self.assertEqual(rc, 0, out)
        self.assertIn("admission: skipped None None", out["notes"])
        r = self.receipts(run)[-1]
        self.assertEqual((r["decision"], r["why"]), ("skipped", f"no admission layer at {self.tmp / 'absent' / 'admit.py'}"))
        self.env(SPEC_REVIEW_ADMIT_PY=str(ADMIT))
        run2, _ = self.run_dir("run2")
        rc, out = self.why(run2, "--ticket", "T-11")
        self.assertEqual((rc, out["admission"]), (0, "skipped"), out)
        self.assertEqual(self.receipts(run2)[-1]["why"], "no Overseer program on this machine")
        self.assertEqual(os.listdir(self.programs), [], "fail-open writes nothing")

    def test_12_fail_closed_on_missing_unreadable_unmigrated_ledger_and_bad_subprocess_output(self):
        (self.programs / "overseer.json").write_text(json.dumps({"program": "overseer", "goal": "g", "manager_session": OVS,
                                                                 "updated_at": ad.st.now_iso(self.now.timestamp())}))
        ledger = self.programs / "admissions.jsonl"
        bad = self.tmp / "bad_admit.py"
        bad.write_text("import sys\nsys.stderr.write('boom happened\\nsecond\\n')\nsys.exit(3)\n")

        def unreadable():
            ledger.mkdir()

        def unmigrated():
            shutil.copyfile(S2C / "fixtures" / "admissions-seed.jsonl", ledger)

        def malformed():
            ledger.write_text("{not json\n")

        cases = [(None, "refused: ledger missing while the overseer program exists"),
                 (unreadable, "refused: ledger unreadable: "),
                 (unmigrated, "refused: ledger not migrated"),
                 (malformed, "refused: 1 malformed ledger rows"),
                 ("bad", "refused: admit.py gate failed: 3 boom happened")]
        for i, (setup, expected) in enumerate(cases):
            for p in (ledger,):
                if p.is_dir():
                    p.rmdir()
                elif p.exists():
                    p.unlink()
            if setup == "bad":
                self.env(SPEC_REVIEW_ADMIT_PY=str(bad))
            elif setup:
                setup()
            before = self.ledger_bytes()
            run, _ = self.run_dir(f"run{i}")
            (run.parent / "root" / "spec.md").write_text(ts.SPEC_V1)
            rc, out = self.why(run, "--ticket", "T-12")
            self.assertEqual((rc, out["admission"], out["hardStopReasons"]), (1, "refused", ["admission"]), (expected, out))
            self.assertTrue(out["output"][0].startswith(expected), (expected, out["output"]))
            self.assertEqual(self.receipts(run)[-1]["decision"], "refused")
            self.assertEqual(self.ledger_bytes(), before, f"no refusal writes a ledger row: {expected}")
        self.assertEqual(self.receipts(run)[-1]["why"], "refused: admit.py gate failed: 3 boom happened")

    def test_13_no_ticket_keys_on_the_spec_path(self):
        self.ready()
        run, _ = self.run_dir()
        rc, out = self.why(run)
        self.assertEqual(rc, 1)
        self.assertEqual(self.receipts(run)[-1]["key"]["ticket"], "spec:spec.md")
        req = self.rows("request")
        self.assertEqual([(r["ticket"], r["kind"], r["what"], r["why_now"]) for r in req],
                         [("spec:spec.md", "review", "spec review: Title", "t")])
        self.assertEqual((req[0]["smallest_cut"], req[0]["est_lanes"]), ("spec review at tier standard, 6 lanes", 6))

    def test_14_prepare_reads_the_key_from_the_receipt(self):
        self.ready()
        run, _ = self.run_dir()
        aid = self.pending(run, "T-14")
        self.decide("admit", aid)
        self.assertEqual(self.why(run, "--ticket", "T-14", "--track", "core", "--docs-only", "typo pass")[0], 0)
        rc, out = self.prepare(run)
        self.assertEqual(rc, 0, out)
        r = self.receipts(run)[-1]
        self.assertEqual((r["checkpoint"], r["key"]["ticket"], r["id"], r["decision"]), ("prepare", "T-14", aid, "proceed"))
        self.assertEqual(len(self.rows("request")), 1, "prepare files nothing")

    def test_15_a_stop_at_why_or_prepare_makes_finish_prepare_and_check_refuse(self):
        self.ready()
        self.census("T-15", "admit")
        for checkpoint in ("why-gate", "prepare"):
            run, _ = self.run_dir(f"run-{checkpoint}", why_done=True)
            ts.why_envelope(run)
            self.assertEqual(self.prepare(run, "--ticket", "T-15")[0], 0)
            ts.write_codex_miner(run)
            ts.rcall("extract-finish", "--run", str(run))
            self.assertEqual(self.finish(run)[0], 0, "the run dir was runnable")
        rid = self.review_req("T-15")
        self.decide("park", rid, reason="the Overseer parked the review")
        why_run, prep_run = self.tmp / "run-why-gate", self.tmp / "run-prepare"
        (why_run / "prompts" / "why-gate.md").write_text("stale")
        self.assertEqual(self.why(why_run, "--ticket", "T-15")[0], 1)
        self.assertFalse((why_run / "prompts" / "why-gate.md").exists())
        self.assertEqual(self.prepare(prep_run)[0], 1)
        for run in (why_run, prep_run):
            rc, out = self.finish(run)
            self.assertEqual((rc, out["hardStopReasons"]), (1, ["admission"]))
            self.assertIn("admission check stopped this run", out["errors"][0])
            rc, out = ts.scall("why-gate", "--run", str(run), "--check")
            self.assertEqual((rc, out["hardStopReasons"]), (1, ["admission"]))
        fresh, _ = self.run_dir("fresh", why_done=True)
        rc, out = self.finish(fresh)
        self.assertEqual(rc, 1)
        self.assertIn("no successful `stage.py prepare`", out["errors"][0])

    def test_16_census_park_prints_the_override_line_and_never_appeal(self):
        self.ready()
        cid = self.census("T-16", revisit_when="after the pilot")
        run, _ = self.run_dir()
        rc, out = self.why(run, "--ticket", "T-16")
        text = self.text(out)
        self.assertEqual((rc, self.receipts(run)[-1]["id"]), (1, cid))
        self.assertIn("revisit when: after the pilot", text)
        self.assertIn(OVERRIDE_LINE, text)
        self.assertNotIn("appeal", text)

    def test_17_override_on_a_census_or_withdrawn_id_opens_a_new_review_ruling_and_the_census_item_stays_parked(self):
        self.ready()
        cid = self.census("T-17")
        run, _ = self.run_dir()
        rc, out = self.why(run, "--ticket", "T-17", "--admission-override", "Review it anyway")
        self.assertEqual(rc, 0, out)
        r = self.receipts(run)[-1]
        self.assertNotEqual(r["id"], cid)
        new = self.led().ids[r["id"]]
        self.assertEqual((sc.subject(new)["kind"], new[-1]["verdict"]), ("review", "admit"))
        self.assertIn(cid, new[-1]["reason"])
        self.assertIn(cid, "\n".join(ad.rulings(self.now, "PARKED", programs=str(self.programs))))
        self.assertEqual(self.why(run, "--ticket", "T-17")[0], 0, "the review now proceeds on its own ruling")
        wid = self.review_req("T-17w", session=S1)
        ad.withdraw(self.now, S1, wid, "dropped", programs=str(self.programs), rows={})
        run2, _ = self.run_dir("run2")
        rc, out = self.why(run2, "--ticket", "T-17w", "--admission-override", "Review it anyway")
        self.assertEqual(rc, 0, out)
        oid = self.receipts(run2)[-1]["id"]
        self.assertNotEqual(oid, wid)
        self.assertEqual(sc.state(self.led().ids[wid], self.now), "withdrawn")

    def test_18_amend_then_override_restores_the_dropped_lanes(self):
        self.ready()
        run, _ = self.run_dir()
        original = json.loads((run / "plan.json").read_text())
        aid = self.pending(run, "T-18")
        self.decide("amend", aid, changes="smaller", ceiling=ad._ceiling(review_tier="light", lanes_max=3))
        rc, out = self.why(run, "--ticket", "T-18")
        self.assertEqual((rc, out["whyGate"]), (0, "pending"), out)
        self.assertEqual(stage.load_plan(run)["planned"], 3)
        self.rule("park", aid, revisit_when="later")
        self.assertEqual(self.why(run, "--ticket", "T-18")[0], 1)
        rc, out = self.why(run, "--ticket", "T-18", "--docs-only", "wording", "--admission-override", "Full review, no cap")
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads((run / "plan.json").read_text()), original)
        self.assertEqual(self.prepare(run)[0], 0)
        ts.write_codex_miner(run)
        ts.rcall("extract-finish", "--run", str(run))
        rc, out = self.finish(run)
        self.assertEqual(sorted(out["claudeLanes"] + out["codexLanes"]), sorted(e["label"] for e in original["run"]))

    def test_19_receipt_history_keeps_the_stop_row_after_a_proceed_and_reprints_changed_amend_text(self):
        self.ready()
        run, _ = self.run_dir()
        aid = self.pending(run, "T-19")
        self.decide("amend", aid, changes="first cut", ceiling=ad._ceiling(lanes_max=3))
        self.assertEqual(self.why(run, "--ticket", "T-19", "--docs-only", "wording")[0], 0)
        self.now += dt.timedelta(seconds=2)
        self.decide("amend", aid, changes="second cut", ceiling=ad._ceiling(lanes_max=2), supersede="tighter")
        rc, out = self.prepare(run)
        self.assertEqual(rc, 0, out)
        notes = "\n".join(out["notes"])
        self.assertIn("second cut -- apply these", notes)
        self.assertIn("the verdict changed since why-gate", notes)
        rs = self.receipts(run)
        self.assertEqual([r["decision"] for r in rs], ["stop", "proceed", "proceed"])
        self.assertNotEqual(rs[1]["decision_ts"], rs[2]["decision_ts"])
        self.assertTrue(all(r["spec_sha"] for r in rs))
        self.assertEqual(stage.load_plan(run)["ceiling"]["from_id"], aid)

    def test_20_empty_requester_identity_is_refused_by_name(self):
        self.ready()
        self.env(CLAUDE_SESSION_ID="")
        run, _ = self.run_dir()
        rc, out = self.why(run, "--ticket", "T-20")
        self.assertEqual((rc, out["output"]), (1, ["refused: no requester identity"]))
        self.assertEqual(self.ledger_bytes(), b"")
        self.assertEqual(self.why(run, "--ticket", "T-20", "--sid", S2)[0], 1)
        self.assertEqual([r["session"] for r in self.rows("request")], [S2], "--sid is the requester when the env has none")

    def test_21_two_runs_on_one_admit_both_proceed_and_each_receipt_names_its_run(self):
        self.ready()
        run_a, _ = self.run_dir("run-a")
        aid = self.pending(run_a, "T-21")
        self.decide("admit", aid)
        run_b, _ = self.run_dir("run-b")
        for run in (run_a, run_b):
            self.assertEqual(self.why(run, "--ticket", "T-21")[0], 0)
            r = self.receipts(run)[-1]
            self.assertEqual((r["id"], r["run_dir"], r["decision"]), (aid, str(run), "proceed"))
        self.assertEqual(len(self.rows("request")), 1)

    # --- the pool, ship 1: join rows written directly, as a ship 1 reader meets them ---------------------------
    def put(self, **r):
        r = dict({"ts": ad.st.now_iso(self.now.timestamp()), "session": ""}, **r)
        sc.validate_row(r)
        with open(self.programs / "admissions.jsonl", "a") as fh:
            fh.write(json.dumps(r, sort_keys=True) + "\n")

    def pool_item(self, ticket):
        aid = self.review_req(ticket, session=S2)
        self.decide("park", aid, reason="later", revisit_when="after launch")
        return aid

    def prior(self):
        self.census("T-prior", "admit")
        prior, _ = self.run_dir("prior", why_done=True)
        (prior / "inputs" / "admission.jsonl").write_text("")
        self.assertEqual(self.prepare(prior, "--ticket", "T-prior")[0], 0)
        ts.write_codex_miner(prior)
        ts.rcall("extract-finish", "--run", str(prior))
        self.assertEqual(self.finish(prior)[0], 0)
        return prior

    def test_22_joined_review_stops_at_why_gate_and_prepare_and_files_nothing(self):
        self.ready()
        prior = self.prior()
        pid = self.pool_item("T-22p")
        run, _ = self.run_dir()
        aid = self.pending(run, "T-22")
        self.put(id=aid, verb="join", decided_by="overseer", reason="same work as the parked review", into=pid)
        before = self.ledger_bytes()
        rc, out = self.why(run, "--ticket", "T-22")
        text = self.text(out)
        self.assertEqual((rc, out["hardStopReasons"], self.receipts(run)[-1]["state"]), (1, ["admission"], "joined"))
        self.assertIn(f"admission: {aid} joined into {pid} (parked (by overseer); 2 reasons, 1 track, 0 customers): "
                      "same work as the parked review", text)
        self.assertIn(f"this review waits with {pid}", text)
        self.assertIn(f"appeal --id {aid} --text", text)
        self.assertIn(OVERRIDE_LINE, text)
        self.assertFalse((run / "prompts" / "why-gate.md").exists())
        run2, _ = self.run_dir("run2")
        rc, out = self.prepare(run2, "--prior", str(prior), "--ticket", "T-22", "--track", "core")
        self.assertEqual((rc, out["hardStopReasons"]), (1, ["admission"]), out)
        r = self.receipts(run2)[-1]
        self.assertEqual((r["checkpoint"], r["id"], r["state"], r["filed"]), ("prepare", aid, "joined", None))
        self.assertIn(f"this review waits with {pid}", self.text(out))
        self.assertEqual(self.ledger_bytes(), before, "a joined review files nothing")
        self.assertEqual(len(self.rows("request")), 2, "the pool item and the review: the census is a ruling")

    def test_23_joined_to_a_started_item_names_owner_and_cut_ticket(self):
        self.ready()
        pid = self.pool_item("T-23p")
        run, _ = self.run_dir()
        aid = self.pending(run, "T-23")
        self.put(id=aid, verb="join", decided_by="overseer", reason="same work", into=pid)
        self.put(id=pid, verb="admit", decided_by="overseer", reason="enough reasons", supersede="start", fused=[aid],
                 owner="core-manager", cut_ticket="T-23-cut", ceiling={"cut": "one cut"})
        before = self.ledger_bytes()
        rc, out = self.why(run, "--ticket", "T-23")
        text = self.text(out)
        self.assertEqual(rc, 1, out)
        self.assertIn(f"admission: {aid} joined into {pid}, started by overseer; owner core-manager, "
                      "cut ticket T-23-cut", text)
        self.assertIn(OVERRIDE_LINE, text)
        self.assertNotIn("waits with", text)
        self.assertEqual(self.ledger_bytes(), before)


    # --- the pool, ship 2: the writes ---------------------------------------------------------------------------
    def test_24_override_carries_skip_pool_into_ruling_and_receipt(self):
        self.ready()
        run, _ = self.run_dir()
        rc, out = self.why(run, "--ticket", "T-24", "--skip-pool", "money")
        self.assertEqual((rc, out["errors"]), (1, ["--skip-pool goes with --admission-override (pool spec §9)"]))
        aid = self.pending(run, "T-24")
        rc, out = self.why(run, "--ticket", "T-24", "--admission-override", "Prod is down", "--skip-pool", "money")
        self.assertEqual((rc, out["admission"]), (0, "override"), out)
        self.assertIn(f"admission: founder override recorded as {aid} (ruling: admit, skip: money)", self.text(out))
        ruled = self.rows("ruling")
        self.assertEqual([(r["id"], r["skip_pool"], r["quote"]) for r in ruled], [(aid, "money", "Prod is down")])
        r = self.receipts(run)[-1]
        self.assertEqual((r["decision"], r["id"], r["skip_pool"]), ("override", aid, "money"))
        pid = self.pool_item("T-24p")
        run2, _ = self.run_dir("run2")
        rc, out = self.why(run2, "--ticket", "T-24p")
        self.assertEqual(self.receipts(run2)[-1]["id"], pid)
        before = self.ledger_bytes()
        rc, out = self.why(run2, "--ticket", "T-24p", "--admission-override", "Now", "--skip-pool", "customer-broken")
        self.assertEqual((rc, out["admission"]), (1, "refused"), out)
        self.assertIn(f"skip_pool: {pid} was a pool item; starting it is a fused start", self.text(out))
        self.assertEqual(self.ledger_bytes(), before)
        run3, _ = self.run_dir("run3")  # a fresh ticket: the override writes its ruling and nothing else
        rc, out = self.why(run3, "--ticket", "T-24f", "--admission-override", "Prod is down", "--skip-pool", "money")
        self.assertEqual((rc, out["admission"]), (0, "override"), out)
        fresh = [r for r in self.rows() if r.get("ticket") == "T-24f"]
        self.assertEqual([(r["verb"], r["skip_pool"], r["kind"]) for r in fresh], [("ruling", "money", "review")])
        self.assertEqual(self.receipts(run3)[-1]["id"], fresh[0]["id"])

    def test_25_fused_start_review_is_filed_on_the_cut_ticket_and_admitted_through_the_gate(self):
        self.ready()
        (self.programs / "core-manager.json").write_text(json.dumps({
            "program": "core-manager", "goal": "g", "manager_session": "local_c0e00000",
            "updated_at": ad.st.now_iso(self.now.timestamp())}))
        pid = self.pool_item("T-25p")
        run, _ = self.run_dir()
        member = self.pending(run, "T-25")
        self.decide("join", member, reason="same work", into=pid)
        before = self.ledger_bytes()
        with self.assertRaisesRegex(ad.Refused, f"cut ticket T-25 is the ticket of fused review request {member}"):
            self.decide("admit", pid, reason="enough reasons", supersede="start", owner="core-manager",
                        cut_ticket="T-25", ceiling={"cut": "one cut"})
        self.assertEqual(self.ledger_bytes(), before)
        out = self.decide("admit", pid, reason="enough reasons", supersede="start", owner="core-manager",
                          cut_ticket="T-25-cut", ceiling={"cut": "one cut"})
        self.assertEqual(out[0], f"{pid} admitted; fused {member}; owner core-manager; cut ticket T-25-cut")
        rc, out = self.why(run, "--ticket", "T-25")
        self.assertIn(f"admission: {member} joined into {pid}, started by overseer; owner core-manager, cut ticket "
                      "T-25-cut", self.text(out))
        owner_run, _ = self.run_dir("owner")
        cut = self.pending(owner_run, "T-25-cut")
        self.assertNotIn(cut, (pid, member))
        self.assertEqual(sc.subject(self.led().ids[cut])["ticket"], "T-25-cut")
        self.assertEqual(self.receipts(owner_run)[-1]["filed"], "new")
        self.decide("admit", cut, reason="the fused cut")
        rc, out = self.why(owner_run, "--ticket", "T-25-cut")
        self.assertEqual((rc, out["admission"]), (0, "proceed"), out)
        r = self.receipts(owner_run)[-1]
        self.assertEqual((r["id"], r["key"]["ticket"], r["decision"]), (cut, "T-25-cut", "proceed"))

    def test_26_check_refuses_skip_pool_and_override_instead_of_dropping_them(self):
        self.ready()
        run, _ = self.run_dir()
        ts.why_envelope(run)
        for extra in (["--skip-pool", "money"], ["--admission-override", "Now", "--skip-pool", "money"],
                      ["--admission-override", "Now"]):
            rc, out = self.why(run, "--check", *extra)
            self.assertEqual(rc, 1, (extra, out))
            self.assertIn("--check takes neither --admission-override nor --skip-pool", out["errors"][0])
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.receipts(run), [])

    def test_27_a_refused_override_on_a_fresh_ticket_leaves_the_ledger_unchanged(self):
        self.ready()
        for i, extra in enumerate(([], ["--skip-pool", "money"])):
            run, _ = self.run_dir(f"run{i}")
            before = self.ledger_bytes()
            rc, out = self.why(run, "--ticket", f"T-27-{i}", "--admission-override", "x" * 2001, *extra)
            self.assertEqual((rc, out["admission"]), (1, "refused"), out)
            self.assertEqual(self.ledger_bytes(), before)

    def test_28_a_spec_row_answers_the_review_gate_like_a_review_row(self):
        self.ready()
        aid = self.spec_req("T-28")
        self.rule("admit", aid, ceiling=ad._ceiling(lanes_max=18))
        ruled = self.rule("admit", new={"ticket": "T-28r", "track": "core", "kind": "spec", "blocks": []})[0].split()[0]
        before = self.ledger_bytes()
        for name, ticket, want in (("admitted", "T-28", aid), ("ruled", "T-28r", ruled)):
            run, _ = self.run_dir(name)
            rc, out = self.why(run, "--ticket", ticket)
            self.assertEqual((rc, out.get("admission"), self.receipts(run)[-1]["id"]), (0, "proceed", want), out)
        self.assertEqual(self.ledger_bytes(), before, "no duplicate request")

    def test_29_a_pending_spec_row_is_joined_never_duplicated(self):
        self.ready()
        aid = self.spec_req("T-29")
        run, _ = self.run_dir()
        self.assertEqual(self.pending(run, "T-29"), aid)
        self.assertEqual(list(self.led().ids), [aid])
        self.assertEqual(len(self.rows("request")), 2)

    def test_30_a_build_row_never_answers_the_review_gate(self):
        self.ready()
        self.rule("admit", new={"ticket": "T-30", "track": "core", "kind": "build", "blocks": []})
        run, _ = self.run_dir()
        self.pending(run, "T-30")
        self.assertEqual(self.receipts(run)[-1]["filed"], "new")

    def spec_row(self, ticket, what, lanes=None, seconds=0):
        """A spec request opened `seconds` after now (one ticket can hold a write row and a review row), admitted if `lanes`."""
        at = self.now + dt.timedelta(seconds=seconds)
        out = ad.request(at, S2, ticket, "core", "spec", what, "why", "cut", 1, programs=str(self.programs), rows={})
        aid = next(ln.split()[1] for ln in out if ln.startswith("id adm-"))
        if lanes:
            ad.ruling(at, OVS, "admit", "Approve", "r", aid, ceiling=ad._ceiling(lanes_max=lanes),
                      programs=str(self.programs), rows={})
        return aid

    def answer(self, ticket):
        v = ad.gate_view(self.now + dt.timedelta(minutes=5), S1, ticket, "core", "review", "w", "why", "cut", 15,
                         programs=str(self.programs), rows={}, file=False)
        return v["id"], v["state"]

    def test_31_a_review_naming_spec_row_beats_a_newer_spec_writing_row(self):
        self.ready()
        review = self.spec_row("T-31", "Critical-tier spec review of the jar spec", 18)
        # decided rows are not open, so the second request opens its own id
        self.spec_row("T-31", "Spec keeping preview jars unreviewed secrets out", 1, seconds=60)
        self.assertEqual(self.answer("T-31"), (review, "ruled"))

    def test_32_without_a_named_row_the_largest_lane_cap_wins_and_a_review_row_beats_both(self):
        self.ready()
        big = self.spec_row("T-32", "jar freshness wave", 18)
        self.spec_row("T-32", "write the jar spec", 1, seconds=60)
        self.assertEqual(self.answer("T-32"), (big, "ruled"))
        rid = self.review_req("T-32")
        self.assertEqual(self.answer("T-32"), (big, "ruled"), "an undecided review row hides no admission")
        self.decide("admit", rid)
        self.assertEqual(self.answer("T-32"), (rid, "admitted"))

    def test_33_a_pending_review_naming_row_waits_rather_than_taking_the_write_row(self):
        self.ready()
        self.spec_row("T-33", "write the jar spec", 1)
        pending = self.spec_row("T-33", "spec review of the jar spec", seconds=60)
        self.assertEqual(self.answer("T-33"), (pending, "pending"))


if __name__ == "__main__":
    unittest.main()
