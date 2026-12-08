"""The post-checkout hook wires runtime links only from the MAIN clone.

Run inside a freshly added linked worktree, the wiring used to point ~/.claude links at that
worktree, and removing the worktree left them broken. Hermetic: a temp repo whose
tooling/wire-skills.sh is a stub that records where it ran.
Run: python3 tooling/test_post_checkout_hook.py
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

KEEL = Path(__file__).resolve().parent.parent
HOOK = KEEL / ".githooks" / "post-checkout"
STUB = '#!/usr/bin/env bash\nprintf "%s\\n" "$(pwd -P)" >> "$WIRE_MARKER"\n'


def git(*args, cwd):
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=cwd,
                          capture_output=True, text=True, check=True)


class PostCheckoutHook(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name).resolve()
        self.main = base / "main"
        (self.main / ".githooks").mkdir(parents=True)
        (self.main / "tooling").mkdir()
        shutil.copy(HOOK, self.main / ".githooks" / "post-checkout")
        wire = self.main / "tooling" / "wire-skills.sh"
        wire.write_text(STUB)
        wire.chmod(0o755)
        self.marker = base / "wired.txt"
        os.environ["WIRE_MARKER"] = str(self.marker)
        git("init", "-q", "-b", "master", ".", cwd=self.main)
        git("add", "-A", cwd=self.main)
        git("commit", "-qm", "seed", cwd=self.main)
        git("config", "core.hooksPath", ".githooks", cwd=self.main)
        self.base = base

    def tearDown(self):
        os.environ.pop("WIRE_MARKER", None)
        self.tmp.cleanup()

    def wired_dirs(self):
        return self.marker.read_text().splitlines() if self.marker.exists() else []

    def test_a_branch_checkout_in_the_main_clone_wires(self):
        git("checkout", "-q", "-b", "feature", cwd=self.main)
        self.assertEqual(self.wired_dirs(), [str(self.main)])

    def test_adding_a_linked_worktree_does_not_wire_and_says_so(self):
        wt = self.base / "wt"
        r = git("worktree", "add", "-q", "-b", "lane", str(wt), cwd=self.main)
        self.assertEqual(self.wired_dirs(), [], "wiring from a linked worktree points links at a dir that will be removed")
        self.assertIn("linked worktree", r.stdout + r.stderr)

    def test_a_branch_checkout_inside_a_linked_worktree_does_not_wire(self):
        wt = self.base / "wt"
        git("worktree", "add", "-q", "-b", "lane", str(wt), cwd=self.main)
        git("checkout", "-q", "-b", "lane2", cwd=wt)
        self.assertEqual(self.wired_dirs(), [])


if __name__ == "__main__":
    unittest.main()
