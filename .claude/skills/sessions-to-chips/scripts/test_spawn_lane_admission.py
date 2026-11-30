#!/usr/bin/env python3
"""Behavioral tests for spawn-lane.sh's admission check: a mission declaring `Role: fix` runs only on an admitted
fix or review request (admit.py lane-check). The lane is a stub `claude` on PATH, never a real one; the ledger lives
in a temp WORK_STATE_PROGRAMS and its bytes are compared before and after every spawn."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
SCRIPT = HERE / "spawn-lane.sh"
STUB = '#!/bin/bash\n[ "${1:-}" = auth ] && exit 1\nprintf "%s\\n" "$@" > "$STUB_OUT"\nprintf "{}"\n'
TS, FUTURE = "2026-11-30T10:00:00Z", "2099-01-01T00:00:00Z"


def git(*args, cwd):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=cwd, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def request(aid, kind="fix"):
    return {"ts": TS, "id": aid, "verb": "request", "session": "s1", "ticket": "T-1", "track": "core", "blocks": [],
            "kind": kind, "what": "fix round", "why_now": "findings", "smallest_cut": "one lane", "est_lanes": 1,
            "deadline": FUTURE}


def decide(aid, verb):
    row = {"ts": TS, "id": aid, "verb": verb, "session": "o1", "decided_by": "overseer", "reason": "r"}
    return dict(row, revisit_when="later") if verb == "park" else row


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / "bin"; self.bin.mkdir()
        (self.bin / "claude").write_text(STUB); (self.bin / "claude").chmod(0o755)
        self.programs = self.root / "programs"; self.programs.mkdir()
        self.ledger = self.programs / "admissions.jsonl"
        self.base = self.root / "base"; self.base.mkdir()
        git("init", "-q", ".", cwd=self.base)
        git("commit", "-q", "--allow-empty", "-m", "seed", cwd=self.base)
        self.out = self.root / "argv.txt"
        self.write_ledger(request("adm-20261130-aaaaaa"), decide("adm-20261130-aaaaaa", "admit"),
                          request("adm-20261130-bbbbbb", "review"), decide("adm-20261130-bbbbbb", "admit"),
                          request("adm-20261130-cccccc"),
                          request("adm-20261130-dddddd"), decide("adm-20261130-dddddd", "kill"),
                          request("adm-20261130-eeeeee", "build"), decide("adm-20261130-eeeeee", "admit"))

    def write_ledger(self, *rows):
        import admit_schema as sc
        for r in rows:
            sc.validate_row(r)  # a fixture the real reader would skip proves nothing
        self.ledger.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def digest(self):
        return hashlib.sha256(self.ledger.read_bytes()).hexdigest() if self.ledger.exists() else None

    def spawn(self, role, *extra):
        mission = self.root / "m.md"
        mission.write_text(f"Role: {role}\nModel: opus. Effort: medium.\n\nDo the round.\n")
        self.out.unlink(missing_ok=True)
        env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", HOME=str(self.root / "home"),
                   STUB_OUT=str(self.out), WORK_STATE_PROGRAMS=str(self.programs))
        for k in ("CLAUDE_SESSION_ID", "S2C_CLAUDE_HOME", "WORK_STATE_LANE_ROWS", "SPAWN_LANE_POOL_MEASUREMENTS"):
            env.pop(k, None)
        before = self.digest()
        r = subprocess.run([str(SCRIPT), "--mission", str(mission), "--cwd", str(self.base), "--runtime", "claude",
                            *extra], capture_output=True, text=True, env=env)
        self.assertEqual(self.digest(), before, "the check must never write the ledger")
        return r

    def refused(self, r, *needles):
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertFalse(self.out.exists(), "a refused lane must never launch")
        line = next(l for l in r.stderr.splitlines() if "refused:" in l)
        for n in needles:
            self.assertIn(n, line)
        return line

    def test_refused_without_admission(self):
        line = self.refused(self.spawn("fix"), "none given", "admit.py request --kind fix --ticket <ticket>")
        self.assertIn("needs --admission <id> of an admitted fix or review request", line)

    def test_refused_with_unknown_id(self):
        self.refused(self.spawn("fix", "--admission", "adm-20261130-ffffff"), "unknown id adm-20261130-ffffff",
                     "admit.py request")

    def test_refused_with_pending_request(self):
        self.refused(self.spawn("fix", "--admission", "adm-20261130-cccccc"), "is pending, not admitted")

    def test_refused_with_killed_request(self):
        self.refused(self.spawn("fix", "--admission", "adm-20261130-dddddd"), "is killed (by overseer)")

    def test_refused_with_build_admission(self):
        self.refused(self.spawn("fix", "--admission", "adm-20261130-eeeeee"), "is a build admission")

    def test_refused_when_ledger_missing(self):
        self.ledger.unlink()
        self.refused(self.spawn("fix", "--admission", "adm-20261130-aaaaaa"), "no admission ledger")

    def test_refused_when_ledger_has_malformed_rows(self):
        with self.ledger.open("a") as fh:
            fh.write("{not json\n")
        self.refused(self.spawn("fix", "--admission", "adm-20261130-aaaaaa"), "1 malformed ledger rows")

    def test_allowed_with_admitted_fix(self):
        r = self.spawn("fix", "--admission", "adm-20261130-aaaaaa")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.out.exists(), "an admitted lane launches")
        self.assertIn("admission adm-20261130-aaaaaa (fix, admitted (by overseer), lane cap 1) covers it", r.stderr)

    def test_allowed_with_admitted_review(self):
        r = self.spawn("fix", "--admission", "adm-20261130-bbbbbb")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.out.exists())

    def test_other_roles_unaffected(self):
        self.ledger.unlink()  # not even a ledger: only Role: fix consults it
        for role in ("implementation", "spec"):
            with self.subTest(role=role):
                r = self.spawn(role)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertTrue(self.out.exists())
                self.assertNotIn("admission", r.stderr)


if __name__ == "__main__":
    unittest.main()
