#!/usr/bin/env python3
"""inflight-registry: the join is right, and its process count does not grow with the worktree count."""
import os
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "inflight-registry.sh")
GH = "#!/bin/sh\nprintf 'feat/acme-7-held\\t11\\tHeld\\nfix/ACME-9-loose\\t12\\tLoose one\\n'\n"
COUNTED = '#!/bin/sh\necho x >> "$COUNT_FILE"\nexec "%s" "$@"\n'


class Registry(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.repo, self.bin = os.path.join(self.tmp, "repo"), os.path.join(self.tmp, "bin")
        os.mkdir(self.bin)
        self.tool("gh", GH)
        for name in ("git", "grep", "awk"):
            real = subprocess.run(["/bin/sh", "-c", "command -v " + name], capture_output=True, text=True).stdout.strip()
            self.tool(name, COUNTED % real)
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
                    "PATH": self.bin + os.pathsep + os.environ["PATH"], "COUNT_FILE": os.path.join(self.tmp, "count"),
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
        self.git("init", "-q", "-b", "main", self.repo, cwd=self.tmp)
        self.commit("one")
        self.worktree("feat/acme-7-held")
        self.worktree("idle", date="2001-01-01T00:00:00Z")
        self.git("worktree", "add", "-q", "--detach", os.path.join(self.tmp, "loose-head"))
        self.commit("two")

    def tool(self, name, text):
        path = os.path.join(self.bin, name)
        with open(path, "w") as fh:
            fh.write(text)
        os.chmod(path, 0o755)

    def git(self, *args, cwd=None, **env):
        subprocess.run(["git", *args], cwd=cwd or self.repo, check=True, env={**self.env, **env})

    def commit(self, message, cwd=None, date="2026-01-01T00:00:00Z"):
        self.git("commit", "-q", "--allow-empty", "-m", message, cwd=cwd, GIT_COMMITTER_DATE=date)

    def worktree(self, branch, date=None):
        path = os.path.join(self.tmp, "wt-" + branch.replace("/", "-"))
        self.git("worktree", "add", "-q", "-b", branch, path)
        if date:
            self.commit("old", cwd=path, date=date)

    def run_script(self, **env):
        open(self.env["COUNT_FILE"], "w").close()
        done = subprocess.run(["bash", SCRIPT], cwd=self.repo, capture_output=True, text=True, env={**self.env, **env})
        with open(self.env["COUNT_FILE"]) as fh:
            return done.stdout, len(fh.readlines())

    def test_rows_join_issue_pr_behind_and_age(self):
        self.git("update-ref", "refs/remotes/origin/main", "main")
        out, _ = self.run_script(REGISTRY_MAX_AGE_DAYS="3000")
        self.assertIn("| ACME-7 | `feat/acme-7-held` | #11 | 1 | wt-feat-acme-7-held |", out)
        self.assertIn("| — | `main` | — | 0 | repo |", out)
        self.assertIn("| — | _(detached)_ | — | — | loose-head |", out)
        self.assertIn("| ACME-9 | `fix/ACME-9-loose` | #12 | Loose one |", out)
        self.assertNotIn("`idle`", out)
        self.assertIn("1 idle >3000d", out)
        self.assertNotIn("| #11 | Held |", out)

    def test_no_trunk_ref_and_no_issue_pattern(self):
        out, _ = self.run_script(REGISTRY_MAX_AGE_DAYS="0", ISSUE_KEY_RE="")
        self.assertIn("| — | `feat/acme-7-held` | #11 | ? | wt-feat-acme-7-held |", out)
        self.assertIn("| — | `idle` | — | ? | wt-idle |", out)

    def test_process_count_is_flat(self):
        _, before = self.run_script()
        for i in range(8):
            self.worktree("more-%d" % i)
        out, after = self.run_script(REGISTRY_MAX_AGE_DAYS="0")
        self.assertIn("`more-7`", out)
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
