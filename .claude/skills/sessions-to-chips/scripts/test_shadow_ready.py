"""Shadow readiness cases from the fixed Stop sample, with synthetic work and ids."""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_work_state import (NOW, FakeRunner, child, flagged, iso, setUpModule, st,
                             tracker_of, write_manifest, ws)
from work_state_shadow import ready_items

AID = "adm-20000101-ffffff"


def admission(program, *, kind="review", decision="admit", decision_at=-10, **extra):
    opening = dict(id=AID, program=program, verb="request", kind=kind, ticket="T-1", track="core",
                   ts=iso(-20), session="manager", blocks=[], est_lanes=1, deadline=iso(60),
                   what="Work on the proposal", why_now="Accepted milestone", smallest_cut="One phase")
    return [opening, dict(id=AID, verb=decision, ts=iso(decision_at), session="reviewer",
                          decided_by="overseer", reason="Scope checked", **extra)]


class ShadowReady(unittest.TestCase):
    def setUp(self):
        self.programs = self.enterContext(tempfile.TemporaryDirectory())
        self.slug = "shadow-" + Path(self.programs).name
        self.enterContext(mock.patch.object(st, "PROGRAMS", self.programs))
        self.tracker = tracker_of([child("T-1", 0, "Proposal", "unstarted", "task")])

    def guard(self, rows=(), *, holds=(), next_action="", dispatches=(), completed=()):
        path = Path(self.programs) / "admissions.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        write_manifest(self.slug)
        snapshot, snapshot_rc = ws.run_snapshot(self.slug, refresh=True, now=NOW,
                                               programs=self.programs, runner=FakeRunner(self.tracker))
        guard, guard_rc = ws.run_snapshot(
            self.slug, mode="guard", now=NOW, programs=self.programs,
            stdin_facts={"state_facts": {"holds": holds}})
        self.assertEqual((snapshot_rc, guard_rc), (4, 4))
        self.assertEqual(flagged(snapshot, "READY_NOT_DISPATCHED"), ["T-1"])
        self.assertEqual(flagged(guard, "READY_NOT_DISPATCHED"), ["T-1"])
        self.assertEqual([b["flag"] for b in guard["blocking"]], ["READY_NOT_DISPATCHED"])
        return ready_items(self.slug, [b["item"] for b in guard["blocking"]],
                           {"holds": holds, "next": next_action, "dispatches": dispatches, "completed": completed},
                           programs=self.programs, now=dt.datetime.fromtimestamp(NOW, dt.timezone.utc))

    def test_true_cases(self):
        self.assertEqual(self.guard(next_action="read T-1 bake numbers"), ["T-1"])
        prior = [{"ticket": "T-1", "ts": iso(-21)}]
        wait = {"ticket": "T-1", "reason": "review",
                "raw": f"T-1 review waits on {AID} (Overseer); no build before the review; spec in proposal.md"}
        self.assertEqual(self.guard(admission(self.slug), dispatches=prior, holds=[wait]), ["T-1"])
        self.assertEqual(self.guard(admission(self.slug)), ["T-1"])

    def test_fixed_sample_false_cases_with_same_legacy_ready_flag(self):
        rows = admission(self.slug)
        founder_hold = {"ticket": "T-1", "reason": "waits", "raw": "T-1 waits for details"}
        group_hold = {"ticket": "T-9", "reason": "T-1", "raw": "T-9, T-1 awaiting triage"}
        # The repeated turns share the same failure mechanism. Numbers identify sample rows only.
        for sample_rows, changed in (
            ((2, 3), {"rows": [], "next_action": "T-1 bake read; choose interpretation"}),
            ((4,), {"dispatches": [{"ticket": "T-1", "ts": iso(-9)}]}),
            ((6,), {"holds": [{"ticket": "T-1", "reason": "review", "raw": "T-1 review lane running"}]}),
            ((7, 8, 9, 15, 16, 17), {"completed": ["T-1"]}),
            ((10, 11, 12, 18, 19, 20, 24, 25), {"holds": [group_hold]}),
            ((14,), {"dispatches": [{"admission": AID, "ts": iso(-8)}]}),
            ((21, 22, 23), {"holds": [founder_hold]}),
            ((26, 27, 28, 32, 33, 34), {"rows": []}),
            ((30, 31), {"rows": admission("other-program")}),
        ):
            with self.subTest(sample_rows=sample_rows):
                self.assertEqual(self.guard(**dict({"rows": rows}, **changed)), [])

    def test_future_and_expired_decisions_grant_no_authority(self):
        self.assertEqual(self.guard(admission(self.slug, decision_at=1)), [])
        self.assertEqual(self.guard(admission(self.slug, ceiling={"expires": "2000-01-01"})), [])

    def test_admission_does_not_clear_an_additional_hold(self):
        hold = {"ticket": "T-1", "reason": "review",
                "raw": f"T-1 review waits on {AID}; awaiting confirmation"}
        self.assertEqual(self.guard(admission(self.slug), holds=[hold]), [])
