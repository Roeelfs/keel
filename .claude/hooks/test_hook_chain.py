#!/usr/bin/env python3
"""hook-chain: one process gives the answers the separate hooks gave, and one broken hook stays one hook."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CONTEXT = "import json\nprint(json.dumps({'hookSpecificOutput': {'hookEventName': 'Stop', 'additionalContext': %r}}))\n"
BLOCK = "import json\nprint(json.dumps({'decision': 'block', 'reason': %r}))\n"


class Chain(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        self.hooks = os.path.join(self.home, ".claude", "hooks")
        os.makedirs(self.hooks)
        os.makedirs(os.path.join(self.home, ".claude", "analytics"))
        for name in ("bash-guards.py", "hook-chain.py"):  # as installed: a link to this directory
            os.symlink(os.path.join(HERE, name), os.path.join(self.hooks, name))

    def write(self, name, text):
        path = os.path.join(self.hooks, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)

    def chain(self, *args, event="Stop"):
        payload = json.dumps({"hook_event_name": event, "session_id": "s1"})
        done = subprocess.run([sys.executable, "-I", os.path.join(self.hooks, "hook-chain.py"), *args], input=payload,
                              capture_output=True, text=True, timeout=30, env={**os.environ, "HOME": self.home})
        return done.returncode, json.loads(done.stdout) if done.stdout else None, done.stderr

    def test_silent_hooks_print_nothing_and_each_reads_the_payload(self):
        self.write("a.py", "import json, os, sys\nopen(os.path.expanduser('~/seen'), 'a').write(json.load(sys.stdin)['session_id'])\n")
        self.assertEqual(self.chain("a.py", "a.py=5"), (0, None, ""))
        with open(os.path.join(self.home, "seen")) as fh:
            self.assertEqual(fh.read(), "s1s1")

    def test_a_single_answer_is_passed_through_as_it_is(self):
        said = {"decision": "block", "reason": "r", "stopReason": "x", "hookSpecificOutput": {"other": 1}}
        self.write("a.py", "print(%r)\n" % json.dumps(said))
        self.write("b.py", "")
        self.assertEqual(self.chain("b.py", "a.py"), (0, said, ""))

    def test_a_block_and_contexts_from_several_hooks_are_all_kept(self):
        for name, text in {"a.py": CONTEXT % "one", "b.py": BLOCK % "no", "c.py": BLOCK % "nor this",
                           "d.py": CONTEXT % "two"}.items():
            self.write(name, text)
        rc, said, _ = self.chain("a.py", "b.py", "c.py", "d.py")
        self.assertEqual((rc, said["decision"], said["reason"]), (0, "block", "no\n\nnor this"))
        self.assertEqual(said["hookSpecificOutput"], {"hookEventName": "Stop", "additionalContext": "one\n\ntwo"})

    def test_continue_false_wins(self):
        self.write("a.py", 'print(\'{"continue": false, "stopReason": "halt"}\')')
        self.write("b.py", 'print(\'{"continue": true, "systemMessage": "m"}\')')
        self.assertEqual(self.chain("a.py", "b.py")[1], {"continue": False, "stopReason": "halt", "systemMessage": "m"})

    def test_exit_2_blocks_with_every_text(self):
        self.write("a.py", "import sys\nprint('stop there', file=sys.stderr)\nsys.exit(2)\n")
        self.write("b.py", CONTEXT % "also this")
        self.assertEqual(self.chain("a.py", "b.py"), (2, None, "stop there\n\nalso this\n"))

    def test_a_crash_a_parse_error_and_a_timeout_leave_the_others_and_are_named(self):
        self.write("crash.py", "raise RuntimeError('boom')\n")
        self.write("parse.py", "def (\n")
        self.write("slow.py", "import subprocess\ntry:\n    subprocess.run(['sleep', '20'])\nexcept Exception:\n    pass\n")
        self.write("ok.py", BLOCK % "still judged")
        rc, said, _ = self.chain("crash.py", "parse.py", "gone.py", "slow.py=0.3", "ok.py")
        self.assertEqual((rc, said["reason"]), (0, "still judged"))
        for name in ("crash.py", "parse.py", "gone.py", "slow.py did not finish (timed out)"):
            self.assertIn(name, said["systemMessage"])

    def test_a_hook_finds_its_own_siblings_from_another_folder(self):
        self.write("../scripts/helper_x.py", "WORD = 'found'\n")
        self.write("../scripts/a.py", "import json, helper_x\n" + "print(json.dumps({'systemMessage': helper_x.WORD + __file__}))\n")
        said = self.chain("../scripts/a.py=5")[1]
        self.assertEqual(said["systemMessage"], "found" + os.path.join(self.home, ".claude", "scripts", "a.py"))

    def test_permission_decisions_are_never_joined_here(self):
        self.write("a.py", "")
        self.assertEqual(self.chain("a.py", event="PreToolUse")[0], 0)
        rc, _, err = self.chain("a.py", "a.py", event="PreToolUse")
        self.assertEqual(rc, 1)
        self.assertIn("bash-guards.py", err)


class RunShim(unittest.TestCase):
    def test_run_sh_logs_the_name_and_hands_the_payload_on(self):
        with tempfile.TemporaryDirectory() as home:
            hooks = os.path.join(home, ".claude", "hooks")
            os.makedirs(hooks)
            with open(os.path.join(hooks, "a.sh"), "w") as fh:
                fh.write("cat\nexit 2\n")
            for analytics in (False, True):  # a log that cannot be written changes nothing
                if analytics:
                    os.makedirs(os.path.join(home, ".claude", "analytics"))
                done = subprocess.run(["bash", os.path.join(HERE, "_run.sh"), "a.sh"], input="payload",
                                      capture_output=True, text=True, env={**os.environ, "HOME": home})
                self.assertEqual((done.returncode, done.stdout, done.stderr), (2, "payload", ""))
            with open(os.path.join(home, ".claude", "analytics", "hook-runs.jsonl")) as fh:
                self.assertEqual([json.loads(line)["hook"] for line in fh], ["a.sh"])


class CaptureSessionId(unittest.TestCase):
    def run_hook(self, cwd, raw=None):
        with tempfile.TemporaryDirectory() as tmp:
            env_file = os.path.join(tmp, "env")
            done = subprocess.run(["sh", os.path.join(HERE, "capture-session-id.sh")], capture_output=True, text=True,
                                  input=raw or json.dumps({"session_id": "abc-1", "cwd": cwd}),
                                  env={**os.environ, "CLAUDE_ENV_FILE": env_file})
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            exported = ""
            if os.path.exists(env_file):
                with open(env_file) as fh:
                    exported = fh.read()
            return exported, done.stdout

    def test_id_is_exported_and_only_a_linked_worktree_is_told_the_literal_id(self):
        export = "export CLAUDE_SESSION_ID=abc-1\n"
        with tempfile.TemporaryDirectory() as tmp:
            repo, linked = os.path.join(tmp, "my repo"), os.path.join(tmp, "linked")
            git = ["git", "-c", "user.name=t", "-c", "user.email=t", "-c", "core.hooksPath=/dev/null"]
            subprocess.run([*git, "init", "-q", repo], check=True)
            subprocess.run([*git, "-C", repo, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
            subprocess.run([*git, "-C", repo, "worktree", "add", "-q", linked], check=True)
            os.makedirs(os.path.join(repo, "sub"))
            self.assertEqual(self.run_hook(repo), (export, ""))
            self.assertEqual(self.run_hook(os.path.join(repo, "sub")), (export, ""))
            self.assertEqual(self.run_hook(tmp), (export, ""))
            exported, said = self.run_hook(linked)
            self.assertEqual(exported, export)
            self.assertIn('--trailer "Session-Id: abc-1"', said)

    def test_bad_payload_is_silent(self):
        self.assertEqual(self.run_hook("", raw="not json"), ("", ""))


if __name__ == "__main__":
    unittest.main()
