#!/usr/bin/env python3
"""Regression tests for the parked-work pool's ship 2 writer guards, one per reproduced review finding: the cut
ticket clash, ledger append integrity, validation inside the lock, the join's requester and request rules, a
writer-owned `fused`, quiet CLI refusals, the rejoin message and the start's drill-down. Split from
test_admit_pool.py (already over the 800-line cap); it reuses that module's temp layout and fixtures.
Rules: ../specs/2026-12-01-parked-work-pool.md §2, §5, §7, §10."""
import contextlib
import io
import os
import sys
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from test_admit_pool import NAME, NOW, OVS, Writers, aid, payloads  # noqa: E402  (sets the temp env first)
import admit as ad  # noqa: E402
import admit_schema as sc  # noqa: E402


class CutTicket(Writers):
    def test_fused_start_refuses_a_cut_ticket_equal_to_a_fused_review_requests_ticket(self):
        for s in ("zz", "aa", "own"):
            self.live(s)
        p = self.parked("T-1")
        r = self.ask("T-2", "aa", kind="review")
        self.ovs("join", r, into=p)
        text = self.refuses(f"cut ticket T-2 is the ticket of fused review request {r}", self.start, p,
                            owner="own", cut_ticket=" T-2 ")
        self.assertIn(r, text)
        self.assertEqual(self.start(p, owner="own", cut_ticket="T-2-CUT")[0].split()[:2], [p, "admitted;"])


class LedgerIntegrity(Writers):
    def test_append_after_a_last_row_without_newline_keeps_every_row(self):
        self.live("zz")
        self.live("aa")
        p = self.parked("T-1")
        r = self.ask("T-2", "aa")
        path = sc.ledger_path(self.dir)
        with open(path, "rb") as fh:
            data = fh.read()
        with open(path, "wb") as fh:
            fh.write(data.rstrip(b"\n"))
        self.assertEqual(self.led().bad, 0)
        out = self.ovs("join", r, into=p)
        self.assertTrue(out[0].startswith(f"{r} joined → {p}"), out)
        led = self.led()
        self.assertEqual((led.bad, [x["verb"] for x in led.ids[r]]), (0, ["request", "join"]))

    def test_every_writer_refuses_a_ledger_with_a_malformed_row(self):
        self.live("zz")
        self.live("aa")
        p = self.parked("T-1")
        r = self.ask("T-2", "aa")
        with open(sc.ledger_path(self.dir), "a") as fh:
            fh.write("{not json\n")
        self.assertEqual(self.led().bad, 1)
        self.refuses("1 malformed ledger rows", self.ovs, "join", r, into=p)
        self.refuses("malformed ledger rows", self.ask, "T-3", "aa")
        self.refuses("malformed ledger rows", self.founder, "kill", r)
        self.refuses("malformed ledger rows", ad.withdraw, NOW, "", r, "x", program="aa", programs=self.dir,
                     rows=self.rows)


class InsideTheLock(Writers):
    def on_lock(self, action):
        """Run `action` once, just before the writer takes the ledger lock."""
        real, done = ad._lock, []

        def taking(programs=None):
            if not done:
                done.append(action())
            return real(programs)
        return unittest.mock.patch.object(ad, "_lock", taking)

    def test_owner_manifest_removed_before_the_lock_refuses_the_start(self):
        for s in ("zz", "aa", "own"):
            self.live(s)
        p = self.parked("T-1")
        self.ovs("join", self.ask("T-2", "aa"), into=p)
        with self.on_lock(lambda: os.remove(os.path.join(self.dir, "own.json"))):
            self.refuses("owner: own does not resolve", self.start, p, owner="own")

    def test_customer_key_removed_before_the_lock_refuses_the_request(self):
        self.live("aa")
        self.goal()
        self.ask("T-1", "aa")
        with self.on_lock(lambda: self.goal(customers=False)):
            text = self.refuses("customer: not a key", self.ask, "T-3", "aa", customer="c7")
        self.assertNotIn("c7", text)


class JoinEligibility(Writers):
    def test_a_program_cannot_join_a_request_it_filed_under_another_session(self):
        self.live("zz")
        self.live("overseer")
        p = self.parked("T-1")
        r = self.ask("T-2", "overseer")
        self.assertEqual(sc.subject(self.led().ids[r])["session"], "")
        self.refuses(f"a requester of {r} cannot decide it", self.ovs, "join", r, into=p)

    def test_founder_join_refuses_an_id_with_no_request_row(self):
        self.live("zz")
        p = self.parked("T-1")
        c = self.founder("park", new={"ticket": "T-20", "track": "core", "kind": "census", "blocks": []},
                         revisit_when="later")[0].split()[0]
        self.refuses(f"{c} has no request row", self.founder, "join", c, into=p)


class WriterOwnedKeys(Writers):
    def test_python_ruling_never_stores_a_caller_supplied_fused_or_unresolved_owner(self):
        self.live("zz")
        new = {"ticket": "T-9", "track": "core", "kind": "spec", "blocks": [], "fused": [aid(99)], "owner": "ghost",
               "cut_ticket": "T-CUT"}
        self.parked("T-1")
        self.refuses("new: only subject keys", self.founder, "admit", new=new, ceiling={"cut": "one cut"})
        self.refuses("new: only subject keys", self.founder, "admit", new={"ticket": "T-9", "track": "core",
                                                                           "kind": "spec", "blocks": [],
                                                                           "owner": "zz"})


class QuietRefusals(Writers):
    def test_a_misplaced_customer_option_never_echoes_the_value(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            ad.main(["admit", "--program", "overseer", "--id", aid(1), "--reason", "r", "--customer", NAME])
        self.assertIn("unrecognized arguments: --customer", err.getvalue())
        self.assertNotIn("Zephyr", err.getvalue())
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            ad.main(["request", "--ticket", "T", "--track", "core", "--kind", NAME, "--what", "w"])
        self.assertNotIn("Zephyr", err.getvalue())


class Rejoin(Writers):
    def test_rejoining_an_earlier_fused_request_promises_no_start_message(self):
        for s in ("zz", "aa"):
            self.live(s)
        p = self.parked("T-1")
        r = self.ask("T-2", "aa")
        self.ovs("join", r, into=p)
        self.start(p)
        self.ovs("park", p, supersede="blocked again", reason="blocked")
        msg = payloads(self.ovs("join", r, into=p, supersede="rejoin", reason="same work again"))[0]["message"]
        self.assertNotIn(f"you are told when {p} starts", msg)
        self.assertIn(f"this request did not count (covered by an earlier start on {p})", msg)
        self.assertIn(f"{p}'s earlier start covered it: no second message", msg)


class ShowFused(Writers):
    def test_show_prints_each_fused_requests_current_state(self):
        for s in ("zz", "aa", "bb"):
            self.live(s)
        p = self.parked("T-1")
        r1, r2 = self.ask("T-2", "aa"), self.ask("T-3", "bb")
        self.ovs("join", r1, into=p)
        self.ovs("join", r2, into=p)
        self.start(p)
        ad.withdraw(NOW, "", r1, "done elsewhere", program="aa", programs=self.dir, rows=self.rows)
        out = ad.show(NOW, p, programs=self.dir)
        self.assertIn(f"- fused {r1} T-2 [withdrawn]", out)
        self.assertIn(f"- fused {r2} T-3 [joined → {p} (by overseer)]", out)


if __name__ == "__main__":
    unittest.main()
