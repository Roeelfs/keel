"""Regression tests for admission gate selection (2026-11-30 spec §3)."""
import datetime as dt
import unittest

from test_admit import NOW, S1, S2, Base, ad, aid_of, jl, sc


class ReviewOrder(Base):
    def setUp(self):
        super().setUp()
        self.manifest("overseer", live=False)
        open(sc.ledger_path(self.dir), "a").close()

    def gate(self, ticket, session=S1, now=NOW):
        return ad.gate_view(now, session, ticket, "core", "review", "spec review: x", "why", "cut", 3,
                            programs=self.dir, rows=self.rows)

    def review_req(self, ticket):
        return aid_of(self.req(ticket, kind="review", program=None, session=S1))

    def test_gate_prefers_newer_ruling_across_review_and_named_spec_ids(self):
        review = self.review_req("T-4")
        self.decide("admit", review, ceiling={"review_tier": "standard", "lanes_max": 8})
        later = NOW + dt.timedelta(minutes=1)
        rereview = aid_of(self.req("T-4", program=None, session=S1, now=later, what="Follow-up review"))
        ceiling = {"review_tier": "light", "lanes_max": 3}
        self.rule(rereview, now=later, ceiling=ceiling)
        latest = later + dt.timedelta(minutes=1)
        writing = aid_of(self.req("T-4", program=None, session=S1, now=latest, what="Write the next spec"))
        self.decide("admit", writing, now=latest, ceiling={"lanes_max": 2})

        v = self.gate("T-4", now=latest)
        self.assertEqual((v["id"], v["state"], v["ceiling"]), (rereview, "ruled", ceiling))

    def test_gate_waits_for_review_opened_after_the_latest_decision(self):
        old = self.review_req("T-4")
        old_cap = {"review_tier": "standard", "lanes_max": 8}
        self.decide("admit", old, ceiling=old_cap)
        opened = NOW + dt.timedelta(minutes=1)
        new = aid_of(self.req("T-4", kind="review", program=None, session=S1, now=opened))
        timed_out = opened + dt.timedelta(days=2)

        for now, expected in ((opened, "pending"), (timed_out, "timed-out")):
            with self.subTest(state=expected):
                v = self.gate("T-4", now=now)
                self.assertEqual((v["id"], v["state"], v["ceiling"]), (new, expected, None))

        self.rule(old, now=timed_out, ceiling=old_cap)
        v = self.gate("T-4", now=timed_out)
        self.assertEqual((v["id"], v["state"], v["ceiling"]), (old, "ruled", old_cap))

    def test_gate_joins_the_answering_review_with_a_named_spec_also_open(self):
        old = self.review_req("T-4")
        self.decide("admit", old, ceiling={"lanes_max": 8})
        opened = NOW + dt.timedelta(minutes=1)
        review = aid_of(self.req("T-4", kind="review", program=None, session=S1, now=opened))
        request = sc.subject(self.led().ids[review])
        spec = "adm-20261125-abcdef"
        jl.append(sc.ledger_path(self.dir), dict(request, id=spec, kind="spec", what="Spec review"), sc.validate_row)

        v = self.gate("T-4", session=S2, now=opened)

        self.assertEqual((v["id"], v["state"], v["filed"], v["requester"]), (review, "pending", "joined", True))
        self.assertEqual(sc.requesters(self.led().ids[spec]), [(None, S1)])

    def test_gate_keeps_the_review_decision_when_a_newer_spec_is_pending(self):
        old = self.review_req("T-4")
        self.decide("admit", old, ceiling={"lanes_max": 8})
        later = NOW + dt.timedelta(minutes=1)
        self.req("T-4", program=None, session=S1, now=later, what="Follow-up review")

        v = self.gate("T-4", now=later)

        self.assertEqual((v["id"], v["state"], v["ceiling"]), (old, "admitted", {"lanes_max": 8}))


if __name__ == "__main__":
    unittest.main()
