#!/usr/bin/env python3
"""bash-guards: one process gives the answer the separate hooks gave, and one broken guard stays one guard."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DENY_PY = """import json, sys
d = json.load(sys.stdin)
if "bad" in d["tool_input"]["command"]:
    print(json.dumps({"hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": "py says no"}}))
"""


class Dispatch(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        self.hooks = os.path.join(self.home, ".claude", "hooks")
        os.makedirs(self.hooks)
        os.makedirs(os.path.join(self.home, ".claude", "analytics"))
        for name in ("bash-guards.py", "_run.sh"):
            shutil.copy(os.path.join(HERE, name), self.hooks)

    def write(self, name, text):
        with open(os.path.join(self.hooks, name), "w") as fh:
            fh.write(text)
        return {name: hashlib.sha256(text.encode()).hexdigest()}

    def run_guards(self, guards, command="ls", args=(), env=None):
        self.write("bash-guards.json", json.dumps({"guards": guards}))
        payload = json.dumps({"tool_name": "Bash", "cwd": "/r", "tool_input": {"command": command}})
        done = subprocess.run([sys.executable, os.path.join(self.hooks, "bash-guards.py"), *args], input=payload,
                              capture_output=True, text=True, timeout=30,
                              env={**os.environ, "HOME": self.home, **(env or {})})
        return done.returncode, json.loads(done.stdout) if done.stdout.startswith("{") else done.stdout

    def specific(self, *args, **kwargs):
        rc, value = self.run_guards(*args, **kwargs)
        self.assertEqual(rc, 0)
        return value.get("hookSpecificOutput", {}) if value else {}

    def test_silent_call_prints_nothing(self):
        self.write("a.py", DENY_PY)
        self.assertEqual(self.run_guards([{"name": "a.sh", "module": "a.py"}]), (0, ""))

    def test_exit_2_and_json_denials_are_both_kept_in_table_order(self):
        self.write("a.sh", "echo 'shell says no' >&2; exit 2\n")
        self.write("b.py", DENY_PY)
        got = self.specific([{"name": "a.sh"}, {"name": "b.sh", "module": "b.py"}], "bad")
        self.assertEqual(got["permissionDecision"], "deny")
        self.assertEqual(got["permissionDecisionReason"], "shell says no\n\npy says no")

    def test_rewrite_and_context_survive_but_a_deny_drops_the_rewrite(self):
        self.write("r.py", 'import json\nprint(json.dumps({"systemMessage": "s", "hookSpecificOutput": '
                           '{"permissionDecision": "allow", "additionalContext": "c", "updatedInput": {"command": "x"}}}))')
        rewrite = {"name": "r.py", "module": "r.py"}
        self.assertEqual(self.specific([rewrite])["updatedInput"], {"command": "x"})
        self.write("a.sh", "exit 2\n")
        got = self.specific([rewrite, {"name": "a.sh"}])
        self.assertEqual((got["permissionDecision"], got["additionalContext"]), ("deny", "c"))
        self.assertNotIn("updatedInput", got)

    def test_two_rewrites_are_combined(self):
        self.write("a.sh", """echo '{"hookSpecificOutput": {"permissionDecision": "allow", "updatedInput": {"command": "x"}}}'\n""")
        self.write("b.py", "import json, sys\nc = json.load(sys.stdin)['tool_input']['command']\n"
                           "print(json.dumps({'hookSpecificOutput': {'permissionDecision': 'allow', "
                           "'updatedInput': {'command': 'lock ' + c}}}))")
        guards = [{"name": "a.sh"}, {"name": "b.sh", "module": "b.py"}]
        self.assertEqual(self.specific(guards, "x | tail")["updatedInput"], {"command": "lock x"})

    def test_shortcut_holds_only_while_the_pin_does(self):
        pins = self.write("a.sh", "echo no >&2; exit 2\n")
        guard = {"name": "a.sh", "only_if": "never", "pins": pins}
        self.assertEqual(self.specific([guard]), {})
        self.assertEqual(self.run_guards([guard], args=["--stale"]), (0, "all pins current\n"))
        self.write("a.sh", "echo edited >&2; exit 2\n")
        self.assertEqual(self.specific([guard])["permissionDecisionReason"], "edited")
        self.assertEqual(self.run_guards([guard], args=["--stale"]), (1, "a.sh\n"))

    def test_skip_env_matches_the_shim(self):
        self.write("a.py", DENY_PY)
        guard = {"name": "a.sh", "module": "a.py", "skip_env": {"A_OK": "1"}}
        self.assertEqual(self.specific([guard], "bad")["permissionDecision"], "deny")
        self.assertEqual(self.specific([guard], "bad", env={"A_OK": "1"}), {})

    def test_crash_and_hang_stay_with_their_guard(self):
        self.write("crash.py", "raise RuntimeError('x')")
        self.write("hang.py", "try:\n    while True: pass\nexcept Exception: pass")
        self.write("hang.sh", "sleep 20\n")
        self.write("b.py", DENY_PY)
        guards = [{"name": "crash.sh", "module": "crash.py"}, {"name": "hang.py", "module": "hang.py", "timeout": 1},
                  {"name": "hang.sh", "timeout": 1}, {"name": "b.sh", "module": "b.py"}]
        rc, value = self.run_guards(guards, "bad")
        self.assertEqual(value["hookSpecificOutput"]["permissionDecisionReason"], "py says no")
        self.assertEqual(value["systemMessage"].count("did not finish"), 3)
        self.assertEqual(self.specific(guards, "ls"), {})

    def test_fail_closed_guard_denies_on_crash_or_missing_file(self):
        self.write("crash.py", "raise SystemExit(3)")
        for module in ("crash.py", "absent.py"):
            got = self.specific([{"name": module, "module": module, "fail": "closed"}])
            self.assertEqual(got["permissionDecision"], "deny")
            self.assertIn("resource guard unavailable", got["permissionDecisionReason"])

    def test_broken_table_exits_nonzero_for_the_launcher_to_deny(self):
        self.assertNotEqual(self.run_guards([{"nameless": 1, "pins": {"x": "y"}}])[0], 0)

    def test_every_shell_named_guard_is_logged_once(self):
        pins = self.write("a.sh", "exit 0\n")
        self.write("b.py", DENY_PY)
        self.run_guards([{"name": "a.sh"}, {"name": "a.sh", "only_if": "never", "pins": pins},
                         {"name": "b.sh", "module": "b.py"}])
        with open(os.path.join(self.home, ".claude", "analytics", "hook-runs.jsonl")) as fh:
            self.assertEqual(sorted(json.loads(line)["hook"] for line in fh), ["a.sh", "a.sh", "b.sh"])


if __name__ == "__main__":
    unittest.main()
