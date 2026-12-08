#!/usr/bin/env python3
"""Behavioral tests for spawn-lane.sh's admission check: a mission declaring `Role: fix` runs only on an admitted
fix or review request, or as the one fix lane an admitted build carries (founder 2026-12-08; admit.py lane-check,
then lane-claim at launch). The lane is a stub `claude` on PATH, never a real one; the ledger lives in a temp
WORK_STATE_PROGRAMS and its bytes are compared before and after every spawn that must not write."""
import concurrent.futures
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
STUB = ('#!/bin/bash\n[ "${1:-}" = auth ] && exit 1\nprintf "%s\\n" "$@" > "$STUB_OUT"\nprintf "{}"\n'
        'exit "${STUB_RC:-0}"\n')
TS, FUTURE = "2026-11-30T10:00:00Z", "2099-01-01T00:00:00Z"


def git(*args, cwd):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=cwd, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def request(aid, kind="fix"):
    return {"ts": TS, "id": aid, "verb": "request", "session": "s1", "ticket": "T-1", "track": "core", "blocks": [],
            "kind": kind, "what": "fix round", "why_now": "findings", "smallest_cut": "one lane", "est_lanes": 1,
            "deadline": FUTURE}


def decide(aid, verb, **extra):
    row = {"ts": TS, "id": aid, "verb": verb, "session": "o1", "decided_by": "overseer", "reason": "r", **extra}
    return dict(row, revisit_when="later") if verb == "park" else row


BUILD, SPEC, BURN = "adm-20261130-eeeeee", "adm-20261130-111111", "adm-20261130-222222"
EXPIRED, PENDING_BUILD = "adm-20261130-333333", "adm-20261130-444444"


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
                          request(BUILD, "build"), decide(BUILD, "admit"),
                          request(SPEC, "spec"), decide(SPEC, "admit"),
                          request(BURN, "burn"), decide(BURN, "admit"),
                          request(EXPIRED, "build"), decide(EXPIRED, "admit", ceiling={"expires": "2026-01-01"}),
                          request(PENDING_BUILD, "build"))

    def write_ledger(self, *rows):
        import admit_schema as sc
        for r in rows:
            sc.validate_row(r)  # a fixture the real reader would skip proves nothing
        self.ledger.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def digest(self):
        return hashlib.sha256(self.ledger.read_bytes()).hexdigest() if self.ledger.exists() else None

    def env(self, out, **extra):
        env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", HOME=str(self.root / "home"),
                   STUB_OUT=str(out), WORK_STATE_PROGRAMS=str(self.programs), **extra)
        for k in ("CLAUDE_SESSION_ID", "S2C_CLAUDE_HOME", "WORK_STATE_LANE_ROWS", "SPAWN_LANE_POOL_MEASUREMENTS"):
            env.pop(k, None)
        return env

    def launch(self, role, extra, out, tag="m", **env):
        mission = self.root / f"{tag}.md"
        mission.write_text(f"Role: {role}\nModel: opus. Effort: medium.\n\nDo the round.\n")
        out.unlink(missing_ok=True)
        return subprocess.run([str(SCRIPT), "--mission", str(mission), "--cwd", str(self.base), "--runtime", "claude",
                               *extra], capture_output=True, text=True, env=self.env(out, **env))

    def spawn(self, role, *extra, writes=False, **env):
        """One lane. Unless `writes` (a build's fix lane claiming its allowance), the ledger bytes must not move."""
        before = self.digest()
        r = self.launch(role, extra, self.out, **env)
        if not writes:
            self.assertEqual(self.digest(), before, "the check must never write the ledger")
        return r

    def lane_rows(self, aid):
        rows = [json.loads(l) for l in self.ledger.read_text().splitlines() if l.strip()]
        return [r for r in rows if r.get("id") == aid and r.get("verb") == "lane"]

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

    def test_build_admission_carries_exactly_one_fix_lane(self):
        r = self.spawn("fix", "--admission", BUILD, writes=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.out.exists(), "a build's first fix lane launches")
        used = self.lane_rows(BUILD)
        self.assertEqual([(u["role"], u["verb"]) for u in used], [("fix", "lane")], "one use, in the ledger")
        line = self.refused(self.spawn("fix", "--admission", BUILD), "one fix lane is used",
                            "admit.py request --kind fix --ticket <ticket>")
        self.assertIn(used[0]["lane"], line, "the refusal names the lane that used it")
        self.assertEqual(len(self.lane_rows(BUILD)), 1)

    def test_build_fix_lane_race_admits_one(self):
        outs = [self.root / f"argv{i}.txt" for i in range(4)]
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            runs = list(pool.map(lambda i: self.launch("fix", ("--admission", BUILD), outs[i], f"m{i}"), range(4)))
        self.assertEqual(sorted(r.returncode for r in runs), [0, 2, 2, 2], [r.stderr for r in runs])
        self.assertEqual(sum(o.exists() for o in outs), 1, "exactly one lane reaches the model")
        self.assertEqual(len(self.lane_rows(BUILD)), 1)

    def test_refused_build_fix_lane_does_not_consume(self):
        r = self.spawn("fix", "--admission", BUILD, "--effort", "bogus")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.lane_rows(BUILD), [], "a lane refused before launch keeps the allowance")
        r = self.spawn("fix", "--admission", BUILD, writes=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_failed_build_fix_lane_says_the_allowance_is_spent(self):
        r = self.spawn("fix", "--admission", BUILD, writes=True, STUB_RC="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(f"admission {BUILD}: its one fix lane is spent", r.stderr)
        self.assertIn("admit.py request --kind fix", r.stderr)

    def test_spec_and_burn_admissions_still_refused(self):
        for aid, kind in ((SPEC, "spec"), (BURN, "burn")):
            with self.subTest(kind=kind):
                self.refused(self.spawn("fix", "--admission", aid), f"is a {kind} admission")

    def test_expired_or_pending_build_refused(self):
        self.refused(self.spawn("fix", "--admission", PENDING_BUILD), "is pending, not admitted")
        self.refused(self.spawn("fix", "--admission", EXPIRED), "not admitted")

    def test_fix_admission_writes_nothing_and_is_not_capped_at_one(self):
        for _ in range(2):
            r = self.spawn("fix", "--admission", "adm-20261130-aaaaaa")
            self.assertEqual(r.returncode, 0, r.stderr)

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
