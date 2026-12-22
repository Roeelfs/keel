#!/usr/bin/env python3
"""Behavioral tests for codex-first-gate: run the real shim with a temp HOME and read its log."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SHIM = Path(__file__).resolve().parent / "codex-first-gate.sh"


class NativeDispatchLogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)

    def run_raw(self, stdin):
        """Every call must exit 0 with no output: the hook never blocks a dispatch."""
        r = subprocess.run(["bash", str(SHIM)], input=stdin, capture_output=True, text=True,
                           env=dict(os.environ, HOME=str(self.home)))
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)

    def run_hook(self, tool, ti, **extra):
        self.run_raw(json.dumps(dict({"tool_name": tool, "tool_input": ti, "session_id": "s1",
                                      "transcript_path": "/x.jsonl"}, **extra)))

    def log_rows(self):
        p = self.home / ".claude/analytics/codex-first-gate.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def test_native_lanes_need_no_reason_and_are_logged(self):
        # Founder 2026-12-22, Claude native only: each of these was denied before.
        for tool, ti in (
            ("Agent", {"prompt": "Role: implementation\nFix it.", "model": "opus"}),
            ("Task", {"prompt": "Research the entire repository and write a report."}),
            ("Agent", {"prompt": "Review everything.", "subagent_type": "critic"}),
            ("Workflow", {"script": "await agent('Review everything', {model: 'opus'})"}),
        ):
            with self.subTest(tool=tool, ti=ti):
                self.run_hook(tool, ti)
        rows = self.log_rows()
        self.assertEqual([r["surface"] for r in rows], ["agent", "agent", "agent", "workflow"])
        self.assertEqual({(r["dispatch_runtime"], r["verdict"], r["synthetic"]) for r in rows},
                         {("native", "allow", False)})
        self.assertEqual([r.get("model") for r in rows[:3]], ["opus", "inherit", "inherit"])
        self.assertEqual(rows[2]["subagent_type"], "critic")

    def test_workflow_script_path_is_read(self):
        f = self.home / "wf.js"
        f.write_text("await agent('build it')")
        self.run_hook("Workflow", {"scriptPath": str(f)})
        self.assertEqual(self.log_rows()[0]["script"], "wf.js")

    def test_non_dispatches_are_not_logged(self):
        self.run_hook("Bash", {"command": "echo hi"})
        self.run_hook("Workflow", {"script": "return 1"})
        self.assertEqual(self.log_rows(), [])

    def test_missing_transcript_is_marked_synthetic(self):
        self.run_hook("Agent", {"prompt": "x"}, transcript_path=None)
        self.assertTrue(self.log_rows()[0]["synthetic"])

    def test_bad_input_and_log_failure_stay_silent(self):
        self.run_raw("not json")
        self.run_raw("[]")
        self.run_hook("Workflow", {"scriptPath": str(self.home / "missing.js")})
        (self.home / ".claude").mkdir()
        (self.home / ".claude/analytics").write_text("not a directory")
        self.run_hook("Agent", {"prompt": "x"})


if __name__ == "__main__":
    unittest.main()
