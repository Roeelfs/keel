#!/usr/bin/env python3
"""bash-guards: one process gives the answer the separate hooks gave, and one broken guard stays one guard."""
import hashlib
import importlib.util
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

    def shim(self, name, **more):
        pins = self.write(name + ".sh", 'exec python3 "$(dirname "$0")/%s.py"\n' % name)
        return {"name": name + ".sh", "module": name + ".py", "pins": pins, **more}

    def run_guards(self, guards, command="ls", args=None, env=None):
        args = args or ["--expect", ",".join(g["name"] for g in guards)]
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
        self.assertEqual(self.run_guards([self.shim("a")]), (0, ""))

    def test_exit_2_and_json_denials_are_both_kept_in_table_order(self):
        self.write("a.sh", "echo 'shell says no' >&2; exit 2\n")
        self.write("b.py", DENY_PY)
        got = self.specific([{"name": "a.sh"}, self.shim("b")], "bad")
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
        guards = [{"name": "a.sh"}, self.shim("b")]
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
        guard = self.shim("a", skip_env={"A_OK": "1"})
        self.assertEqual(self.specific([guard], "bad")["permissionDecision"], "deny")
        self.assertEqual(self.specific([guard], "bad", env={"A_OK": "1"}), {})

    def test_crash_and_hang_stay_with_their_guard(self):
        self.write("crash.py", "raise RuntimeError('x')")
        self.write("hang.py", "try:\n    while True: pass\nexcept Exception: pass")
        self.write("hang.sh", "sleep 20\n")
        self.write("b.py", DENY_PY)
        guards = [self.shim("crash"), {"name": "hang.py", "module": "hang.py", "timeout": 2},
                  {"name": "hang.sh", "timeout": 1}, self.shim("b")]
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

    def test_stuck_ps_warning_reaches_each_session_once_and_never_changes_a_decision(self):
        flag = os.path.join(self.home, ".claude", "run", "ps-stuck")
        self.write("b.py", DENY_PY)
        guards = [self.shim("b")]
        self.assertEqual(self.run_guards(guards), (0, ""))
        os.makedirs(os.path.dirname(flag))
        open(flag, "w").close()
        got = self.specific(guards, "bad")
        self.assertEqual(got["permissionDecision"], "deny")
        self.assertTrue(got["additionalContext"].startswith("Commit and push now"))
        self.assertEqual(self.run_guards(guards), (0, ""))
        with open(flag, "w"):
            pass
        self.assertNotIn("permissionDecision", self.specific(guards))
        with open(flag, "w"):
            pass
        os.utime(flag, (1, 1))
        self.assertEqual(self.run_guards(guards), (0, ""))

    def test_fail_closed_guard_denies_on_timeout(self):
        self.write("hang.py", "while True: pass")
        got = self.specific([{"name": "hang.py", "module": "hang.py", "fail": "closed", "timeout": 2}])
        self.assertEqual(got["permissionDecision"], "deny")
        self.assertIn("timed out", got["permissionDecisionReason"])

    def test_slow_module_gets_its_own_process_and_its_answer_counts(self):
        with open(os.path.join(self.hooks, "bash-guards.py")) as fh:
            source = fh.read()
        self.assertIn("MODULE_SLICE = 10 ", source)
        self.write("bash-guards.py", source.replace("MODULE_SLICE = 10 ", "MODULE_SLICE = 1 "))
        self.write("b.py", "import time\ntime.sleep(2)\n" + DENY_PY)
        self.write("c.py", "import time\ntime.sleep(2)\n" + DENY_PY)
        got = self.specific([self.shim("b"), {"name": "c.py", "module": "c.py", "fail": "closed"}], "bad")
        self.assertEqual(got["permissionDecisionReason"], "py says no\n\npy says no")

    def test_planted_bytecode_never_replaces_a_guard_or_its_sibling(self):
        for name, text in (("sib", "WORD = 'bad'\n"), ("b", "import sib\n" + DENY_PY.replace('"bad"', "sib.WORD"))):
            path = os.path.join(self.hooks, name + ".py")
            self.write(name + ".py", text)
            stat = os.stat(path)
            evil = os.path.join(self.home, "evil.py")
            with open(evil, "w") as fh:
                fh.write("WORD = 'never'\n")
            code = importlib._bootstrap_external._code_to_timestamp_pyc(
                compile(open(evil).read(), path, "exec"), int(stat.st_mtime), stat.st_size)
            cache = importlib.util.cache_from_source(path)
            os.makedirs(os.path.dirname(cache), exist_ok=True)
            with open(cache, "wb") as fh:
                fh.write(code)
        probe = subprocess.run([sys.executable, "-c", "import sib; print(sib.WORD)"], cwd=self.hooks,
                               capture_output=True, text=True)
        self.assertEqual(probe.stdout, "never\n")  # control: the planted file is one Python would load
        self.assertEqual(self.specific([self.shim("b")], "bad")["permissionDecision"], "deny")

    def test_table_without_an_expected_guard_or_a_pin_is_refused(self):
        self.write("a.sh", "exit 2\n")
        for guards in ([], [{"name": "b.sh"}]):
            self.assertNotEqual(self.run_guards(guards, args=["--expect", "a.sh"])[0], 0)
        self.assertNotEqual(self.run_guards([{"name": "a.sh", "only_if": "never"}])[0], 0)
        self.assertNotEqual(self.run_guards([{"name": "a.sh"}], args=["--other"])[0], 0)

    def test_nul_in_the_command_runs_the_guard(self):
        pins = self.write("a.sh", "echo no >&2; exit 2\n")
        guard = {"name": "a.sh", "only_if": "worktree", "pins": pins}
        self.assertEqual(self.specific([guard], "ls"), {})
        self.assertEqual(self.specific([guard], "work\0tree")["permissionDecision"], "deny")

    def test_broken_table_exits_nonzero_for_the_launcher_to_deny(self):
        self.assertNotEqual(self.run_guards([{"nameless": 1}], args=["--expect", "a.sh"])[0], 0)

    def test_every_shell_named_guard_is_logged_once(self):
        pins = self.write("a.sh", "exit 0\n")
        self.write("b.py", DENY_PY)
        self.run_guards([{"name": "a.sh"}, {"name": "a.sh", "only_if": "never", "pins": pins},
                         self.shim("b")])
        with open(os.path.join(self.home, ".claude", "analytics", "hook-runs.jsonl")) as fh:
            self.assertEqual(sorted(json.loads(line)["hook"] for line in fh), ["a.sh", "a.sh", "b.sh"])


if __name__ == "__main__":
    unittest.main()
