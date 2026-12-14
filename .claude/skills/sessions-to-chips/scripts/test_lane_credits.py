#!/usr/bin/env python3
"""Unit tests for the plan-included API credits pool (a stub `security` stands in for the Keychain)."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lane_credits  # noqa: E402

SCRIPT = Path(__file__).resolve().parent / "lane_credits.py"
# Stores the value it is fed on stdin, as the real tool does from its prompt; argv is logged.
SECURITY = '''#!/bin/bash
echo "$*" >> "$HOME/argv"
shift_service() { while [ $# -gt 0 ]; do [ "$1" = -s ] && { echo "$2"; return; }; shift; done; }
f="$HOME/key-$(shift_service "$@")"
case "$1" in
  add-generic-password) cat > "$f" ;;
  find-generic-password) [ -f "$f" ] || exit 44; case " $* " in *" -w "*) cat "$f" ;; esac ;;
esac
'''


def at(*parts):
    return datetime(*parts).timestamp()


class CreditsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        (self.home / "bin").mkdir()
        stub = self.home / "bin/security"
        stub.write_text(SECURITY)
        stub.chmod(0o755)
        self.env = {"HOME": str(self.home), "PATH": f"{self.home}/bin:{os.environ['PATH']}"}
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)

    def cli(self, *args, key=""):
        return subprocess.run([sys.executable, "-I", str(SCRIPT), *args], input=key, capture_output=True,
                              text=True, env=dict(os.environ))

    def add(self, label="x", day="14", key="sk-ant-test"):
        return self.cli("add", label, "--renews-day", day, key=key)

    def test_renewals_clamp_to_short_months_and_cross_years(self):
        self.assertEqual(lane_credits.renewals(31, at(2026, 2, 10)), (at(2026, 1, 31), at(2026, 2, 28)))
        self.assertEqual(lane_credits.renewals(14, at(2026, 12, 20)), (at(2026, 12, 14), at(2027, 1, 14)))
        self.assertEqual(lane_credits.renewals(14, at(2026, 12, 14)), (at(2026, 12, 14), at(2027, 1, 14)))
        self.assertEqual(lane_credits.renewals(20, at(2027, 1, 5)), (at(2026, 12, 20), at(2027, 1, 20)))

    def test_a_park_on_renewal_day_lasts_one_day_not_one_month(self):
        self.assertEqual(lane_credits.park_until(14, at(2026, 12, 14, 9)), at(2026, 12, 15, 9))
        self.assertEqual(lane_credits.park_until(14, at(2026, 12, 20)), at(2027, 1, 14))

    def test_no_config_means_no_pool_and_no_noise(self):
        self.assertEqual(lane_credits.readings(time.time()), ([], []))

    def test_add_makes_the_pool_usable_and_keeps_the_key_out_of_argv_and_files(self):
        r = self.add()
        self.assertEqual(r.returncode, 0, r.stderr)
        usable, notes = lane_credits.readings(at(2026, 12, 10))
        self.assertEqual((usable, notes), ([{"account": "x", "days_left": 4.0}], []))
        seen = (self.home / "argv").read_text() + lane_credits.config_path().read_text() + r.stdout + r.stderr
        self.assertNotIn("sk-ant", seen)

    def test_add_refuses_a_non_key_and_a_bad_day(self):
        for kwargs in ({"key": "hunter2"}, {"day": "0"}, {"day": "32"}, {"label": "a@example.invalid"}):
            with self.subTest(**kwargs):
                self.assertEqual(self.add(**kwargs).returncode, 2)
                self.assertFalse(lane_credits.config_path().exists())

    def test_park_hides_the_pool_and_add_brings_it_back(self):
        self.add()
        self.assertEqual(self.cli("park", "x").returncode, 0)
        usable, notes = lane_credits.readings(time.time())
        self.assertEqual(usable, [])
        self.assertIn("credits:x parked until", notes[0])
        self.add()
        self.assertEqual(len(lane_credits.readings(time.time())[0]), 1)

    def test_a_missing_key_or_a_bad_config_is_skipped_with_a_note(self):
        self.add()
        (self.home / "key-lane-credits-x").unlink()
        self.assertIn("no Keychain key", lane_credits.readings(time.time())[1][0])
        for text, note in (("[", "unreadable"), ("[]", "unreadable"), ('{"x": {"renews_day": true}}', "malformed"),
                           ('{"x": {"renews_day": 3, "max_budget_usd": 0}}', "malformed")):
            with self.subTest(text=text):
                lane_credits.config_path().write_text(text)
                usable, notes = lane_credits.readings(time.time())
                self.assertEqual(usable, [])
                self.assertIn(note, notes[0])

    def test_launch_prints_the_helper_and_the_cap_and_refuses_an_unknown_pool(self):
        self.add()
        helper, cap = self.cli("launch", "x").stdout.splitlines()
        self.assertEqual(json.loads(helper), {"apiKeyHelper": "security find-generic-password -s lane-credits-x -w"})
        self.assertEqual(cap, "10")
        self.assertEqual(self.cli("launch", "nope").returncode, 2)


if __name__ == "__main__":
    unittest.main()
