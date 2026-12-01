"""CLI tests for the interim desktop usage snapshot writer."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("record_claude_usage.py")
EMAIL = "one@example.invalid"
WEEK = {"label": "Weekly · all models (plan)", "percentUsed": 11, "resetsAt": "2026-12-06T16:59:59.872Z"}
PLAN = {"status": "ok", "windows": [{"label": "Weekly · Sonnet"}, WEEK]}


class RecordUsageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / "usage"
        self.snapshot = self.directory / f"{EMAIL}.json"

    def run_cli(self, payload, email=EMAIL):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--account", email], input=json.dumps(payload),
            capture_output=True, text=True, env=dict(os.environ, LANE_POOL_CLAUDE_USAGE_DIR=str(self.directory)))

    def test_wrapped_and_bare_plan_replace_the_snapshot(self):
        before = time.time()
        for payload in ({"plan": PLAN}, dict(PLAN, windows=[dict(WEEK, percentUsed=15)])):
            with self.subTest(payload=payload):
                result = self.run_cli(payload)
                self.assertEqual(result.returncode, 0, result.stderr)
                data = json.loads(self.snapshot.read_text())
                self.assertEqual(data["account"], EMAIL)
                self.assertEqual(data["seven_day"], {"used_percentage": 11 if "plan" in payload else 15,
                                                      "resets_at": 1796576399.872})
                self.assertLessEqual(before, data["written_at"])
                self.assertLessEqual(data["written_at"], time.time())
                self.assertEqual(list(self.directory.iterdir()), [self.snapshot])

    def test_bad_input_leaves_existing_snapshot_alone(self):
        cases = [(dict(PLAN, status="unavailable"), EMAIL), (dict(PLAN, windows=[]), EMAIL),
                 (PLAN, "../" + EMAIL), (PLAN, "bad"),
                 (dict(PLAN, windows=[dict(WEEK, resetsAt="tomorrow")]), EMAIL),
                 (dict(PLAN, windows=[dict(WEEK, percentUsed=True)]), EMAIL)]
        self.directory.mkdir()
        self.snapshot.write_text("existing")
        for payload, email in cases:
            with self.subTest(payload=payload, email=email):
                result = self.run_cli(payload, email)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(len(result.stderr.splitlines()), 1)
                self.assertEqual(self.snapshot.read_text(), "existing")
                self.assertEqual(list(self.directory.iterdir()), [self.snapshot])
