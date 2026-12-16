#!/usr/bin/env python3
"""Unit tests for lane pool measurements and claude-first routing."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lane_pool  # noqa: E402

SCRIPT = Path(__file__).resolve().parent / "lane_pool.py"


def codex(used, expected=28, **extra):
    return dict(used_percent=used, expected_percent=expected, verdict="ok", stale=False) | extra


def accounts(*pairs):
    return [{"account": a, "used_percent": u, "expected_percent": e} for a, u, e in pairs]


class PickTests(unittest.TestCase):
    def pick(self, c, cl):
        return lane_pool.pick({"codex": c, "claude": cl})

    def test_open_claude_wins_whatever_codex_reads(self):
        # 2026-12-16 founder ruling: Claude headless first, then Codex headless, then native.
        for c in (codex(0, 99), codex(99.9, 10), codex(100), None):
            with self.subTest(codex=c):
                runtime, pool, reason = self.pick(c, accounts(("a", 70, 68), ("b", 90, 100)))
                self.assertEqual((runtime, pool), ("claude", "claude:b"))
                self.assertTrue(reason.startswith("claude headless first, largest pace deficit: claude:a used 70%"))

    def test_every_claude_account_at_limit_goes_to_codex(self):
        runtime, pool, reason = self.pick(codex(99.9, 10), accounts(("a", 100, 28)))
        self.assertEqual((runtime, pool), ("codex", "codex"))
        self.assertTrue(reason.startswith("every claude account at or over its limit (claude:a used 100%"))
        self.assertIn("; codex: codex used 99.9%", reason)

    def test_claude_unmeasured_goes_to_codex(self):
        for cl in (None, []):
            with self.subTest(claude=cl):
                runtime, pool, reason = self.pick(codex(1), cl)
                self.assertEqual((runtime, pool), ("codex", "codex"))
                self.assertTrue(reason.startswith("claude unmeasured; codex: codex used 1%"))

    def test_bad_expected_values_are_unmeasured(self):
        for expected in (-1, 101, True, "28", float("nan")):
            with self.subTest(expected=expected):
                self.assertIn("codex unmeasured", self.pick(codex(1, expected), None)[2])
                self.assertIn("claude unmeasured", self.pick(codex(1), accounts(("a", 11, expected)))[2])

    def test_a_claude_account_at_its_limit_is_skipped(self):
        runtime, pool, reason = self.pick(codex(1), accounts(("a", 100, 100), ("b", 40, 30)))
        self.assertEqual((runtime, pool), ("claude", "claude:b"))
        self.assertIn("skipped at limit: claude:a used 100%", reason)

    def test_every_pool_at_limit_falls_back_to_claude(self):
        runtime, pool, reason = self.pick(codex(100), accounts(("a", 100, 28)))
        self.assertEqual((runtime, pool), ("claude", "claude"))
        self.assertTrue(reason.startswith("fallback: every claude account at or over its limit"))
        self.assertIn("codex at limit (codex used 100%", reason)

    def test_a_claude_tie_goes_to_input_order(self):
        self.assertEqual(self.pick(None, accounts(("b", 60, 80), ("a", 50, 70)))[:2], ("claude", "claude:b"))

    def test_nothing_measured_falls_back_to_claude(self):
        runtime, pool, reason = self.pick(None, None)
        self.assertEqual((runtime, pool), ("claude", "claude"))
        self.assertEqual(reason, "fallback: claude unmeasured, codex unmeasured")

    def test_credits_about_to_expire_go_before_everything_nearest_renewal_first(self):
        doc = {"codex": codex(5), "claude": accounts(("a", 10, 90)),
               "credits": [{"account": "x", "days_left": 4.0}, {"account": "y", "days_left": 1.5}]}
        runtime, pool, reason = lane_pool.pick(doc)
        self.assertEqual((runtime, pool), ("claude", "credits:y"))
        self.assertEqual(reason, "api credits first: credits:y expire in 1.5 days")

    def test_other_credits_wait_for_claude_and_go_before_codex(self):
        credits = [{"account": "x", "days_left": 20}]
        doc = {"codex": codex(5), "claude": accounts(("a", 10, 90)), "credits": credits}
        self.assertEqual(lane_pool.pick(doc)[1], "claude:a")
        for cl, why in ((accounts(("a", 100, 90)), "every claude account at or over its limit"),
                        (None, "claude unmeasured")):
            with self.subTest(claude=cl):
                got = lane_pool.pick({"codex": codex(5), "claude": cl, "credits": credits})
                self.assertEqual(got[:2], ("claude", "credits:x"))
                self.assertTrue(got[2].startswith(why), got[2])
                self.assertTrue(got[2].endswith("api credits: credits:x renew in 20.0 days"), got[2])

    def test_bad_credit_entries_are_ignored(self):
        bad = [{"account": "a@example.invalid", "days_left": 1}, {"account": "x"}, {"days_left": 1}, "x", None,
               {"account": "x", "days_left": -1}]
        for credits in (bad, "x", None):
            self.assertEqual(lane_pool.pick({"codex": codex(5), "credits": credits})[1], "codex")

    def test_unknown_stale_or_malformed_codex_reading_is_unmeasured(self):
        for c in (codex(-1, verdict="unknown"), codex(90, stale=True), codex("90"), codex(True),
                  {"verdict": "ok"}, "90", []):
            with self.subTest(codex=c):
                got = self.pick(c, accounts(("a", 100, 28)))
                self.assertEqual(got[:2], ("claude", "claude"))
                self.assertTrue(got[2].endswith("codex unmeasured"), got[2])

    def test_a_bad_claude_account_entry_is_ignored(self):
        bad = [{"account": "someone@example.invalid", "used_percent": 99, "expected_percent": 100},
               {"account": "", "used_percent": 99}, {"account": "a", "used_percent": None},
               {"used_percent": 99}, "a", None]
        self.assertTrue(self.pick(None, bad)[2].startswith("fallback: claude unmeasured"))
        runtime, pool, reason = self.pick(None, bad + accounts(("ok", 50, 90)))
        self.assertEqual((runtime, pool), ("claude", "claude:ok"))
        self.assertNotIn("@", reason)

    def test_non_object_input_falls_back(self):
        for m in (None, [], "x", 3):
            with self.subTest(m=m):
                self.assertEqual(lane_pool.pick(m)[:2], ("claude", "claude"))


class CliTests(unittest.TestCase):
    def run_cli(self, stdin):
        r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--measurements", "-"], input=stdin,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.splitlines()

    def test_two_line_output(self):
        out = self.run_cli(json.dumps({"codex": codex(1), "claude": accounts(("a", 11, 28))}))
        self.assertRegex(out[0], r"^claude claude:a$")
        self.assertEqual(len(out), 2)
        self.assertTrue(out[1].startswith("claude headless first, largest pace deficit: claude:a used 11%"))

    def test_unparseable_stdin_falls_back(self):
        self.assertEqual(self.run_cli("not json")[0], "claude claude")
        self.assertEqual(self.run_cli("")[0], "claude claude")


NOW = 1_800_000_000.0


class SnapshotTests(unittest.TestCase):
    """The Claude reader: one usage snapshot per account, unmeasured on any doubt."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        # measure() reads API credits under HOME: never this machine's own.
        home = mock.patch.dict(os.environ, HOME=str(self.dir / "nohome"))
        home.start()
        self.addCleanup(home.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, email, used=40, resets=NOW + 3600, written=NOW - 60, mtime=NOW - 60, doc=None, raw=None):
        path = self.dir / (email + ".json")
        if raw is None:
            raw = json.dumps(doc if doc is not None else {
                "account": email, "seven_day": {"used_percentage": used, "resets_at": resets},
                "five_hour": {"used_percentage": 5, "resets_at": NOW + 600}, "written_at": written})
        path.write_text(raw)
        os.utime(path, (mtime, mtime))
        return path

    def read(self):
        return lane_pool.claude_snapshots(self.dir, NOW)

    def test_fresh_snapshot_is_measured_under_an_opaque_label(self):
        self.write("one@example.invalid", used=62.5)
        accounts, notes = self.read()
        self.assertEqual(notes, [])
        self.assertEqual(len(accounts), 1)
        self.assertEqual(accounts[0]["used_percent"], 62.5)
        label = accounts[0]["account"]
        self.assertRegex(label, lane_pool.LABEL_RE)
        self.assertNotIn("@", label)
        self.assertTrue(label.startswith("one-"))

    def test_stale_snapshot_stays_measured_as_a_lower_bound_until_reset(self):
        for written, mtime in ((NOW - 31 * 60, NOW - 60), (NOW - 60, NOW - 31 * 60)):
            with self.subTest(written=written, mtime=mtime):
                self.write("one@example.invalid", used=78, written=written, mtime=mtime)
                accounts, notes = self.read()
                self.assertEqual([(a["used_percent"], a["stale"]) for a in accounts], [(78, True)])
                self.assertIn("stale: 31 minutes old, used is a lower bound", notes[0])

    def test_a_high_stale_claude_reading_still_beats_codex_headroom(self):
        # 2026-12-03: Claude read 78% with ~52% of its week elapsed, Codex ~2%. Nothing refreshed the
        # snapshot between Overseer turns, so after 30 minutes Claude went unmeasured and won by fallback.
        # Since 2026-12-16 an open Claude account wins anyway; the stale reading must stay measured.
        self.write("one@example.invalid", used=78, resets=NOW + 3.3 * 86400, written=NOW - 6 * 3600,
                   mtime=NOW - 6 * 3600)
        accounts, _ = self.read()
        runtime, pool, reason = lane_pool.pick({"codex": codex(2, 5), "claude": accounts})
        self.assertEqual((runtime, pool), ("claude", "claude:" + accounts[0]["account"]))
        self.assertRegex(reason, r"claude:one-[0-9a-f]{8} used >=78% ")

    def test_a_low_stale_claude_reading_still_routes(self):
        self.write("one@example.invalid", used=10, written=NOW - 3600, mtime=NOW - 3600)
        accounts, _ = self.read()
        self.assertEqual(lane_pool.pick({"codex": codex(2, 28), "claude": accounts})[0], "claude")

    def test_expired_window_is_unmeasured(self):
        for resets in (NOW, NOW - 1):
            with self.subTest(resets=resets):
                self.write("one@example.invalid", resets=resets)
                accounts, notes = self.read()
                self.assertEqual(accounts, [])
                self.assertIn("expired", notes[0])

    def test_malformed_snapshot_is_unmeasured(self):
        email = "one@example.invalid"
        week = {"used_percentage": 40, "resets_at": NOW + 3600}
        cases = {
            "not json": dict(raw="{nope"),
            "not an object": dict(raw="[]"),
            "account mismatch": dict(doc={"account": "two@example.invalid", "seven_day": week, "written_at": NOW}),
            "no seven_day": dict(doc={"account": email, "written_at": NOW}),
            "string percent": dict(used="40"),
            "negative percent": dict(used=-1),
            "bool percent": dict(used=True),
            "no resets_at": dict(doc={"account": email, "seven_day": {"used_percentage": 40}, "written_at": NOW}),
            "no written_at": dict(doc={"account": email, "seven_day": week}),
        }
        for name, kwargs in cases.items():
            with self.subTest(case=name):
                self.write(email, **kwargs)
                accounts, notes = self.read()
                self.assertEqual(accounts, [])
                self.assertIn("malformed", notes[0])
                self.assertNotIn("@", notes[0])

    def test_two_accounts_are_both_measured_and_the_larger_deficit_wins(self):
        self.write("one@example.invalid", used=30)
        self.write("two@example.invalid", used=85)
        self.write("three@example.invalid", used=99, resets=NOW - 1)  # expired: skipped
        accounts, notes = self.read()
        self.assertEqual([a["used_percent"] for a in accounts], [30, 85])
        self.assertEqual(len(notes), 1)
        runtime, pool, _ = lane_pool.pick({"codex": codex(100), "claude": accounts})
        self.assertEqual((runtime, pool), ("claude", "claude:" + accounts[0]["account"]))

    def test_measure_derives_codex_expected_when_omitted_and_prefers_a_reported_value(self):
        reading = codex(1, None, resets_at=NOW + 1800, window_minutes=60)
        doc, _ = lane_pool.measure(reading, self.dir, NOW)
        self.assertEqual(doc["codex"]["expected_percent"], 50)
        doc, _ = lane_pool.measure(dict(reading, expected_percent=28), self.dir, NOW)
        self.assertEqual(doc["codex"]["expected_percent"], 28)

    def test_no_snapshots_means_claude_unmeasured(self):
        for directory in (self.dir, self.dir / "absent"):
            with self.subTest(directory=directory):
                doc, notes = lane_pool.measure(codex(100), directory, NOW)
                self.assertEqual((doc["claude"], notes), ([], []))
                reason = lane_pool.pick(doc)[2]
                self.assertTrue(reason.startswith("fallback: claude unmeasured, codex at limit"), reason)

    def live(self, gate_json, gate_rc=0):
        """Run bare `lane_pool.py` (the live reader) under a HOME holding a stub codex gate."""
        home = Path(self.tmp.name) / "home"
        gate = home / ".claude/scripts/codex-headroom.sh"
        gate.parent.mkdir(parents=True, exist_ok=True)
        log_env = Path(self.tmp.name) / "gate-log-env.txt"
        gate.write_text('#!/bin/bash\nprintf "%%s" "$CODEX_HEADROOM_LOG" > "%s"\nprintf "%%s" %s\nexit %d\n'
                        % (log_env, json.dumps(gate_json), gate_rc))
        gate.chmod(0o755)
        env = dict(os.environ, HOME=str(home), LANE_POOL_CLAUDE_USAGE_DIR=str(self.dir))
        r = subprocess.run([sys.executable, "-I", str(SCRIPT)], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, env=env)
        return r, (log_env.read_text() if log_env.exists() else None)

    def test_bare_cli_reads_the_recorded_snapshot_and_the_gate_and_picks_claude(self):
        # 2026-12-03: record_claude_usage.py wrote Claude at 74% weekly, Codex read 2%, and a bare
        # `python3 lane_pool.py` still printed "codex and claude unmeasured": bare mode read a
        # measurement document from stdin and never looked at the snapshot or the gate.
        now = time.time()
        self.write("one@example.invalid", used=74, resets=now + 3.4 * 86400, written=now, mtime=now)
        gate = json.dumps(codex(2.0, None, resets_at=now + 6.9 * 86400, window_minutes=10080))
        r, log_env = self.live(gate)
        self.assertEqual(r.returncode, 0, r.stderr)
        runtime_pool, reason = r.stdout.splitlines()
        self.assertRegex(runtime_pool, r"^claude claude:one-[0-9a-f]{8}$")
        self.assertRegex(reason, r"^claude headless first, largest pace deficit: claude:one-[0-9a-f]{8} used 74% ")
        self.assertNotIn("unmeasured", r.stdout + r.stderr)
        self.assertEqual(log_env, "/dev/null", "a probe is not logged as a dispatch")

    def test_bare_cli_names_skipped_snapshots_and_an_unreadable_gate(self):
        now = time.time()
        self.write("one@example.invalid", used=100, resets=now + 302400, written=now, mtime=now)
        self.write("two@example.invalid", resets=now - 1, written=now, mtime=now)
        for gate, rc in (("garbage", 0), (json.dumps(codex(2.0)), 2)):
            with self.subTest(gate=gate, rc=rc):
                r, _ = self.live(gate, rc)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout.splitlines()[0], "claude claude")
                self.assertIn("codex unmeasured", r.stdout)
                self.assertIn("snapshot unmeasured: expired", r.stderr)
                self.assertNotIn("@", r.stdout + r.stderr)

    def test_bare_cli_reads_a_near_cap_gate_exit_1_as_measured_and_picks_codex(self):
        # The gate's documented exit 1 means "near cap, still dispatches". Reading it as unmeasured
        # sent lanes to Claude at 95-99% used, against the "Codex under 100%" rule. Claude is at its
        # limit here, so Codex is reached.
        now = time.time()
        self.write("one@example.invalid", used=100, resets=now + 302400, written=now, mtime=now)
        r, _ = self.live(json.dumps(codex(96.0, 99)), 1)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], "codex codex")
        self.assertNotIn("codex unmeasured", r.stdout + r.stderr)

    def test_bare_cli_never_blocks_on_open_stdin_or_a_gate_child_holding_its_pipe(self):
        # 2026-12-03: a bare run was reported hung for 300s. Bare mode reads no stdin, and a gate whose
        # grandchild keeps stdout open must not outlive the timeout (subprocess.run waits on that pipe).
        now = time.time()
        self.write("one@example.invalid", used=70, resets=now + 302400, written=now, mtime=now)
        self.live(json.dumps(codex(2.0)))
        home = Path(self.tmp.name) / "home"
        r = subprocess.run([sys.executable, "-I", str(SCRIPT)], input=None, stdin=None,
                           capture_output=True, text=True, timeout=20,
                           env=dict(os.environ, HOME=str(home), LANE_POOL_CLAUDE_USAGE_DIR=str(self.dir)))
        self.assertEqual(r.returncode, 0, r.stderr)
        gate = home / "hold.sh"
        gate.write_text("#!/bin/bash\nsleep 30 &\nsleep 30\n")
        gate.chmod(0o755)
        start = time.time()
        self.assertIsNone(lane_pool.read_codex_gate(lambda a, **k: lane_pool._run_gate([str(gate)], **k), timeout=1))
        self.assertLess(time.time() - start, 5)

    def test_measurements_flag_picks_from_an_injected_document(self):
        doc = Path(self.tmp.name) / "pools.json"
        doc.write_text(json.dumps({"codex": codex(2, 30), "claude": accounts(("a", 74, 52))}))
        r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--measurements", str(doc)],
                           capture_output=True, text=True)
        self.assertEqual(r.stdout.splitlines()[0], "claude claude:a", r.stderr)
        r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--measure"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2, "the deleted --measure stage is refused, not read as a pick")

if __name__ == "__main__":
    unittest.main()
