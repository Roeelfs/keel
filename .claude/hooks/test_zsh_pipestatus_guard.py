#!/usr/bin/env python3
"""Behavioral tests for zsh-pipestatus-guard: run the real shim and read its decision."""
import json
import os
import subprocess
import unittest
from pathlib import Path

SHIM = Path(__file__).resolve().parent / "zsh-pipestatus-guard.sh"


def decision(command, mode="acceptEdits"):
    env = {k: v for k, v in os.environ.items() if k != "PIPESTATUS_OK"}
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "permission_mode": mode}
    r = subprocess.run(["bash", str(SHIM)], input=json.dumps(payload), capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else None


class ZshPipestatusGuardTests(unittest.TestCase):
    def test_a_printed_status_is_refused_where_a_person_would_be_asked(self):
        for command in (
            "python3 check.py spec.md; echo rc=$?; grep -n -A45 'a\\|## B' ref.md | head -90",
            'make lint; echo "exit: $?"',
            "make lint\necho ${?}",
            "make lint || echo \"it didn't pass: $?\"",
        ):
            for mode in ("default", "acceptEdits", "plan"):
                with self.subTest(command=command, mode=mode):
                    said = decision(command, mode)
                    self.assertEqual(said["permissionDecision"], "deny")
                    self.assertIn("without the `echo $?`", said["permissionDecisionReason"])

    def test_silent_in_modes_that_do_not_ask(self):
        for mode in ("auto", "bypassPermissions", "dontAsk", None):
            with self.subTest(mode=mode):
                self.assertIsNone(decision("make lint; echo rc=$?", mode))

    def test_silent_when_the_value_is_used(self):
        for command in (
            "make lint; rc=$?; make clean; exit $rc",
            "make lint; if [ $? -ne 0 ]; then make fix; fi",
            "make lint > log 2>&1; echo \"rc=$?\" >> log",
            "code=$(make lint >/dev/null; echo $?)",
            "for f in a b; do test -f $f; echo \"$f $?\"; done",
            "cat > run.sh <<'E'\nExample\nmake lint\necho rc=$?\nE",
            "wait $a; echo a=$?; wait $b; echo b=$?",
            "bash -c 'make lint; echo $?'",
            'bash -c "make lint; echo \\$?"',
            "grep -n 'echo $?' notes.md",
        ):
            with self.subTest(command=command):
                self.assertIsNone(decision(command))

    def test_bash_only_pipestatus_is_refused_in_every_mode(self):
        for mode in ("auto", "acceptEdits"):
            with self.subTest(mode=mode):
                said = decision('make | tail; echo "rc=${PIPESTATUS[0]}"', mode)
                self.assertIn("bash-ism", said["permissionDecisionReason"])
        self.assertIsNone(decision("grep -n '$PIPESTATUS' notes.md"))


if __name__ == "__main__":
    unittest.main()
