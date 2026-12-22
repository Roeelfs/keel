#!/usr/bin/env python3
"""The founder's standing admission (admit_standing.py): on, a request is admitted as filed; off or malformed, it
waits for the Overseer exactly as before."""
import datetime as dt
import json
import os
import unittest

from test_admit import NOW, OVS, S1, S2, Base, ad, aid_of, av, payload, sc

import admit_standing as sa

QUOTE = "admit everything, no gating"


class Standing(Base):
    def setUp(self):
        super().setUp()
        self.overseer = self.manifest("overseer")
        self.manifest("aa")
        open(sc.ledger_path(self.dir), "a").close()

    def on(self, quote=QUOTE, program="overseer"):
        return sa.run(NOW, program, True, False, quote, self.dir)

    def off(self):
        return sa.run(NOW, "overseer", False, True, None, self.dir)

    def gate(self, ticket="T-9", session=S1, now=NOW, **kw):
        return ad.gate_view(now, session, ticket, "core", "review", "spec review: x", "why", "cut", 3,
                            programs=self.dir, rows=self.rows, **kw)

    def state(self, aid, now=NOW):
        return sc.state(self.led().ids[aid], now)

    def rings(self, out):
        return [p for p in map(payload, out) if p and p["to"] == self.overseer]

    def test_new_request_is_admitted_at_once_by_an_ordinary_overseer_row(self):
        self.on()
        out = self.req()
        aid = aid_of(out)
        self.assertEqual(self.state(aid), "admitted")
        self.assertIn(f"{aid} admitted", out)
        self.assertEqual([p for p in map(payload, out) if p], [])  # no doorbell, and no message to the filer
        row = self.led().ids[aid][-1]
        sc.validate_row(row)
        self.assertEqual((row["verb"], row["decided_by"]), ("admit", "overseer"))
        self.assertIn(QUOTE, row["reason"])
        self.assertNotIn("ceiling", row)

    def test_gate_view_returns_admitted_on_the_first_call(self):
        self.on()
        v = self.gate()
        self.assertEqual((v["state"], v["verdict"], v["filed"], v["doorbell"]), ("admitted", "admit", "new", None))
        self.assertEqual(v["ledger_rows"], 2)
        again = self.gate()
        self.assertEqual((again["id"], again["filed"], again["ledger_rows"]), (v["id"], None, 2))

    def test_an_id_already_open_is_admitted_when_asked_again_pending_joined_or_timed_out(self):
        mine, theirs, late = (self.gate(t)["id"] for t in ("T-1", "T-2", "T-3"))
        joined = aid_of(self.req("T-4"))
        self.manifest("bb")
        self.on()
        self.assertEqual((self.gate("T-1")["id"], self.state(mine)), (mine, "admitted"))
        v = self.gate("T-2", session=S2)
        self.assertEqual((v["id"], v["filed"], v["state"]), (theirs, "joined", "admitted"))
        later = NOW + dt.timedelta(days=3)
        self.assertEqual(self.state(late, later), "timed-out")
        self.assertEqual((self.gate("T-3", now=later)["id"], self.state(late, later)), (late, "admitted"))
        out = self.req("T-4", program="bb")
        self.assertEqual(self.state(joined), "admitted")
        told = [p for p in map(payload, out) if p]
        self.assertEqual(len(told), 1)  # the first requester hears; the filer reads its own output
        self.assertIn(f"[admission {joined}] admit by overseer", told[0]["message"])

    def test_an_answered_id_is_never_decided_again(self):
        ids = {}
        for ticket, verb in (("T-1", "park"), ("T-2", "kill")):
            ids[ticket] = self.gate(ticket)["id"]
            self.decide(verb, ids[ticket])
        ids["T-3"] = self.gate("T-3")["id"]
        self.rule(ids["T-3"], verdict="kill")
        self.on()
        before = self.led().rows
        for ticket, state in (("T-1", "parked"), ("T-2", "killed"), ("T-3", "ruled")):
            with self.subTest(ticket=ticket):
                v = self.gate(ticket)
                self.assertEqual((v["id"], v["state"], v["filed"]), (ids[ticket], state, None))
        self.assertEqual(self.led().rows, before)

    def test_absent_file_keeps_the_wait_and_the_doorbell(self):
        out = self.req()
        self.assertEqual(self.state(aid_of(out)), "pending")
        self.assertEqual(len(self.rings(out)), 1)
        v = self.gate()
        self.assertEqual(v["state"], "pending")
        self.assertEqual(payload(v["doorbell"])["to"], self.overseer)

    def test_no_file_never_admits(self):
        self.gate()
        self.on()
        before = self.led().rows
        self.assertEqual((self.gate(file=False)["state"], self.led().rows), ("pending", before))

    def test_malformed_file_fails_closed_with_one_warning(self):
        for i, text in enumerate(("not json", "[]", "{}", json.dumps({"quote": " ", "since": "2026-11-25T12:00:00Z"}),
                                  json.dumps({"quote": QUOTE, "since": "today"}), json.dumps({"quote": QUOTE}))):
            with self.subTest(text=text):
                with open(sa.path(self.dir), "w") as fh:
                    fh.write(text)
                out = self.req(f"T-{i}")
                self.assertEqual(self.state(aid_of(out)), "pending")
                self.assertEqual(len([ln for ln in out if ln.startswith("warning: standing admission ignored")]), 1)
                self.assertEqual(len(self.rings(out)), 1)
                v = self.gate(f"R-{i}")
                self.assertEqual((v["state"], v["doorbell"].count("warning:")), ("pending", 1))

    def test_clear_restores_the_wait_and_only_the_overseer_switches_it(self):
        for args in (("aa", True, False, QUOTE), (None, False, True, None)):
            with self.assertRaisesRegex(ad.Refused, "need --program overseer"):
                sa.run(NOW, *args, self.dir)
        for args in ((True, False, None), (True, False, " "), (True, True, QUOTE), (False, False, QUOTE)):
            with self.subTest(args=args), self.assertRaises(ad.Refused):
                sa.run(NOW, "overseer", *args, self.dir)
        self.assertFalse(os.path.exists(sa.path(self.dir)))
        self.assertIn("standing admission ON", self.on()[0])
        self.assertIn("standing admission ON", sa.run(NOW, programs=self.dir)[0])
        for view in ("\n".join(ad.queue(NOW, self.dir)), av.admissions_block("overseer", OVS, NOW, self.dir)):
            self.assertEqual(view.count("standing admission ON"), 1)
        self.assertNotIn("standing admission", av.admissions_block("aa", "", NOW, self.dir))
        self.assertIn("standing admission OFF", self.off()[0])
        self.assertEqual(self.off(), sa.run(NOW, programs=self.dir))
        self.assertEqual(self.state(aid_of(self.req())), "pending")
        self.assertNotIn("standing admission", "\n".join(ad.queue(NOW, self.dir)))

    def test_cli_flags_reach_the_verb(self):
        a = ad._parser().parse_args(["standing", "--program", "overseer", "--set", "--quote", QUOTE])
        self.assertEqual((a.program, a.set_, a.clear, a.quote), ("overseer", True, False, QUOTE))


if __name__ == "__main__":
    unittest.main()
