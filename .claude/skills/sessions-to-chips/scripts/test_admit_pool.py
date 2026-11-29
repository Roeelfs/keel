#!/usr/bin/env python3
"""Tests for the parked-work pool. Ship 1 (1-14, compatible readers and the read-only pool view): the new row
shapes, the `joined` state, membership, evidence, the pool view, the page and the role-load block, and the authority
rule, with rows written directly to a temp ledger. Ship 2 (15-23, the writes): join, fused starts, customer keys,
delivery dedup, the missed-start recovery and skip_pool, through admit.py's writers.
Rules: ../specs/2026-12-01-parked-work-pool.md (Tests)."""
import ast
import contextlib
import datetime as dt
import fcntl
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
# Before any store import: the same temp layout as test_admit, so the live programs dir is never read or written.
TMP = os.environ.setdefault("STATE_PAGE_TEST_TMP", tempfile.mkdtemp(prefix="state-page-test-"))
for key, value in {"S2C_CLAUDE_HOME": TMP, "S2C_STORE": os.path.join(TMP, "store"),
                   "S2C_SESSION_INDEX": os.path.join(TMP, "index.json"),
                   "WORK_STATE_PROGRAMS": os.path.join(TMP, "orchestrator", "programs"),
                   "WORK_STATE_DIR": os.path.join(TMP, "ws"), "WORK_STATE_LANE_ROWS": os.path.join(TMP, "lanes.jsonl"),
                   "WORK_STATE_ANALYTICS": os.path.join(TMP, "analytics.jsonl"), "RENDER_STATE_NO_OPEN": "1"}.items():
    os.environ.setdefault(key, value)
import admit as ad  # noqa: E402
import admit_schema as sc  # noqa: E402
import admit_views as av  # noqa: E402
import coordinate  # noqa: E402
import work_state_store as st  # noqa: E402

NOW = dt.datetime(2026, 11, 25, 12, 0, tzinfo=dt.timezone.utc)
OVS = "local_0e0e0e0e"
NAME = "Zephyr Gadgets Ltd"  # a made-up customer
KEY_RX = re.compile(r"(?<![0-9a-z])c[78](?![0-9a-z])")


def iso(delta_s=0):
    return st.now_iso(NOW.timestamp() + delta_s)


def aid(n):
    return f"adm-20261125-{n:06x}"


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.t = -86400  # rows get increasing timestamps unless a test sets one

    def manifest(self, slug, **kw):
        with open(os.path.join(self.dir, f"{slug}.json"), "w") as fh:
            json.dump(dict({"program": slug, "goal": "g", "manager_session": "local_" + slug.encode().hex()[:8],
                            "updated_at": iso(-60)}, **kw), fh)

    def put(self, **r):
        self.t += 1
        r.setdefault("ts", iso(self.t))
        r.setdefault("session", "")
        sc.validate_row(r)
        with open(sc.ledger_path(self.dir), "a") as fh:
            fh.write(json.dumps(r, sort_keys=True) + "\n")
        return r["id"]

    def req(self, i, ticket, program=None, session="", track="core", kind="spec", what="w", deadline=None, **kw):
        if program:
            kw["program"] = program
        return self.put(id=aid(i), verb="request", session=session, ticket=ticket, track=track, blocks=[], kind=kind,
                        what=what, why_now="y", smallest_cut="c", est_lanes=1, deadline=deadline or iso(86400), **kw)

    def park(self, i, **kw):
        kw.setdefault("revisit_when", "after launch")
        return self.put(id=aid(i), verb="park", decided_by="overseer", reason=kw.pop("reason", "not now"), **kw)

    def kill(self, i, **kw):
        return self.put(id=aid(i), verb="kill", decided_by="overseer", reason="dup", **kw)

    def join(self, i, into, founder=False, **kw):
        if founder:
            return self.put(id=aid(i), verb="ruling", decided_by="founder", verdict="join", into=aid(into),
                            quote="Fold it in", reason="same work", **kw)
        return self.put(id=aid(i), verb="join", decided_by="overseer", into=aid(into), reason="same work", **kw)

    def census(self, i, ticket, verdict="park", track="core", **kw):
        if verdict == "park":
            kw.setdefault("revisit_when", "after launch")
        return self.put(id=aid(i), verb="ruling", decided_by="founder", verdict=verdict, quote="Approve",
                        reason="census", ticket=ticket, track=track, blocks=[], kind="census", **kw)

    def item(self, i, ticket, program="zz", **kw):
        """A parked request: a pool item with its own requester."""
        self.req(i, ticket, program, **kw)
        return self.park(i)

    def led(self):
        return sc.Ledger(self.dir)

    def world(self, manifests=None):
        return av.view_world(NOW, self.dir, manifests)

    def ev(self, i, world=None):
        return sc.evidence(self.led(), world or self.world(), aid(i))

    def counts(self, i, world=None):
        e = self.ev(i, world)
        return (e["reasons"], e["tracks"], e["customers"], e["unknown_customers"], e["requests"])

    def bytes(self):
        with open(sc.ledger_path(self.dir), "rb") as fh:
            return fh.read()

    def cli(self, *argv):
        buf = io.StringIO()
        with unittest.mock.patch.dict(os.environ, {"WORK_STATE_PROGRAMS": self.dir}), contextlib.redirect_stdout(buf):
            rc = ad.main(list(argv))
        return rc, buf.getvalue()


ROW = {"ts": iso(), "session": "local_aaaa1111"}
NEW_SHAPES = [
    dict(ROW, id=aid(1), verb="request", ticket="T-1", track="core", blocks=[], kind="spec", what="w", why_now="y",
         smallest_cut="c", est_lanes=1, deadline=iso(), customer="c1"),
    dict(ROW, id=aid(1), verb="join", decided_by="overseer", reason="r", into=aid(2)),
    dict(ROW, id=aid(1), verb="join", decided_by="overseer", reason="r", into=aid(2), customer="c12", supersede="w"),
    dict(ROW, id=aid(1), verb="ruling", decided_by="founder", verdict="join", into=aid(2), quote="q", reason="r",
         customer="c999"),
    dict(ROW, id=aid(1), verb="admit", decided_by="overseer", reason="r", supersede="start", fused=[aid(3), aid(4)],
         owner="aa", cut_ticket="T-9", ceiling={"cut": "one cut"}),
    dict(ROW, id=aid(1), verb="amend", decided_by="overseer", reason="r", changes="c", fused=[aid(3)], owner="aa",
         cut_ticket="T-9", ceiling={"cut": "one cut"}),
    dict(ROW, id=aid(1), verb="ruling", decided_by="founder", verdict="amend", changes="c", quote="q", reason="r",
         fused=[aid(3)], owner="aa", cut_ticket="T-9", ceiling={"cut": "x"}),
    dict(ROW, id=aid(1), verb="admit", decided_by="overseer", reason="r", skip_pool="money"),
    dict(ROW, id=aid(1), verb="ruling", decided_by="founder", verdict="admit", quote="q", reason="r",
         skip_pool="customer-broken", fused=[aid(3)], owner="aa", cut_ticket="T-9", ceiling={"cut": "x"}),
]
REFUSED = [
    ("into on a park", dict(ROW, id=aid(1), verb="park", decided_by="overseer", reason="r", revisit_when="l",
                            into=aid(2))),
    ("into on a request", dict(NEW_SHAPES[0], into=aid(2))),
    ("into on an admit", dict(ROW, id=aid(1), verb="admit", decided_by="overseer", reason="r", into=aid(2))),
    ("into on a ruling admit", dict(ROW, id=aid(1), verb="ruling", decided_by="founder", verdict="admit", quote="q",
                                    reason="r", into=aid(2))),
    ("customer on a kill", dict(ROW, id=aid(1), verb="kill", decided_by="overseer", reason="r", customer="c1")),
    ("customer on an appeal", dict(ROW, id=aid(1), verb="appeal", text="t", customer="c1")),
    ("fused on a park", dict(ROW, id=aid(1), verb="park", decided_by="overseer", reason="r", revisit_when="l",
                             fused=[aid(3)], owner="aa", cut_ticket="T")),
    ("fused on a join", dict(NEW_SHAPES[1], fused=[aid(3)])),
    ("skip_pool on an amend", dict(NEW_SHAPES[5], skip_pool="money")),
    ("skip_pool on a ruling amend", dict(NEW_SHAPES[6], skip_pool="money")),
    ("skip_pool on a join", dict(NEW_SHAPES[1], skip_pool="money")),
    ("a join with no into", {k: v for k, v in NEW_SHAPES[1].items() if k != "into"}),
    ("a join into itself", dict(NEW_SHAPES[1], into=aid(1))),
    ("a join with a ceiling", dict(NEW_SHAPES[1], ceiling={"cut": "x"})),
    ("a ruling join with a ceiling", dict(NEW_SHAPES[3], ceiling={"cut": "x"})),
    ("an opening ruling join", dict(NEW_SHAPES[3], ticket="T-1", track="core", blocks=[], kind="spec")),
    ("a join decided by the founder", dict(NEW_SHAPES[1], decided_by="founder")),
    ("fused with no owner", {k: v for k, v in NEW_SHAPES[4].items() if k != "owner"}),
    ("fused with no cut ticket", {k: v for k, v in NEW_SHAPES[4].items() if k != "cut_ticket"}),
    ("fused with no ceiling.cut", dict(NEW_SHAPES[4], ceiling={"lanes_max": 1})),
    ("fused naming itself", dict(NEW_SHAPES[4], fused=[aid(1)])),
    ("fused empty", dict(NEW_SHAPES[4], fused=[])),
    ("fused twice", dict(NEW_SHAPES[4], fused=[aid(3), aid(3)])),
    ("a leading-zero key", dict(NEW_SHAPES[0], customer="c01")),
    ("key zero", dict(NEW_SHAPES[0], customer="c0")),
    ("a four-digit key", dict(NEW_SHAPES[0], customer="c1000")),
    ("a skip class", dict(NEW_SHAPES[7], skip_pool="urgent")),
]


class Schema(Base):
    def test_1_every_new_row_shape_validates_and_join_keys_are_refused_on_other_verbs(self):
        for r in NEW_SHAPES:
            sc.validate_row(r)
        for why, r in REFUSED:
            with self.subTest(why), self.assertRaises(st.SchemaError):
                sc.validate_row(r)
        self.item(2, "T-2")
        self.req(1, "T-1", "aa", customer="c1")
        self.join(1, 2)
        self.req(3, "T-3", "bb")
        self.join(3, 2, founder=True, customer="c2")
        self.req(4, "T-4", "cc")
        self.put(**dict(NEW_SHAPES[7], id=aid(4), ts=iso(5)))
        led = self.led()
        self.assertEqual((led.rows, led.bad, led.error), (8, 0, None))
        self.assertEqual([sc.state(led.ids[aid(i)], NOW) for i in (1, 2, 3, 4)], ["joined", "parked", "joined",
                                                                               "admitted"])
        self.assertEqual(sc.effective(sc.last_decision(led.ids[aid(3)])), "join")


class Joined(Base):
    def test_2_joined_request_leaves_the_queue_never_times_out_and_show_prints_target_and_who(self):
        self.item(2, "T-2")
        self.req(1, "T-1", "aa", deadline=iso(-3600))
        self.assertEqual(sc.state(self.led().ids[aid(1)], NOW), "timed-out")
        self.join(1, 2)
        later = NOW + dt.timedelta(days=30)
        rs = self.led().ids[aid(1)]
        self.assertEqual((sc.state(rs, later), sc.label(rs, later)), ("joined", f"joined → {aid(2)} (by overseer)"))
        self.assertEqual(sc.controller(rs), "overseer")
        self.assertNotIn(aid(1), av.queue_ids(self.led(), later))
        self.assertEqual(ad.queue(later, self.dir), ["queue (0):", "- empty"])
        m = av.page_model(later, self.dir)
        self.assertEqual((m["pending"], m["needs_you"]), ([], []))
        out = ad.show(NOW, aid(1), self.dir)
        self.assertEqual(out[0], f"{aid(1)} joined → {aid(2)} (by overseer)")
        self.assertIn(f"into: {aid(2)} parked (by overseer); 2 reasons, 1 track, 0 customers (+2 unknown), "
                      "1 request", out)
        self.req(3, "T-3", "bb")
        self.join(3, 2, founder=True)
        rs = self.led().ids[aid(3)]
        self.assertEqual((sc.label(rs, NOW), sc.controller(rs)), (f"joined → {aid(2)} (ruled)", "founder"))
        self.assertIn(aid(3), av.standing(self.led(), NOW)["unranked"])  # a ruling: join is a standing ruling
        self.put(id=aid(1), verb="appeal", program="aa", text="not the same work")
        rs = self.led().ids[aid(1)]
        self.assertEqual((sc.state(rs, NOW), sc.effective(sc.last_decision(rs))), ("appealed", "join"))
        self.assertIn(aid(1), av.queue_ids(self.led(), NOW))


class Evidence(Base):
    def test_3_ticket_once_requester_once_and_the_items_own_requester_holds_reason_one(self):
        self.item(10, "T-1", "aa")
        for i, (ticket, prog) in enumerate([("T-2", "aa"), ("T-1", "bb"), ("T-3", "cc"), ("T-3", "dd"),
                                            ("T-4", "cc"), ("T-5", None)], start=11):
            self.req(i, ticket, prog, session="local_5e551001" if prog is None else "")
            self.join(i, 10)
        e = self.ev(10)
        self.assertEqual(e["members"], [(aid(11), False, "same requester"), (aid(12), False, "same ticket"),
                                        (aid(13), True, None), (aid(14), False, "same ticket"),
                                        (aid(15), False, "same requester"), (aid(16), True, None)])
        self.assertEqual((e["reasons"], e["requests"]), (3, 6))
        out = ad.show(NOW, aid(10), self.dir)
        self.assertIn("evidence: 3 reasons, 1 track, 0 customers (+7 unknown), 6 requests, last 23h", out)
        self.assertIn(f"- {aid(12)} T-1 core [not counted: same ticket] — w", out)
        self.assertIn(f"- {aid(13)} T-3 core [counted] — w", out)
        self.assertIn("decided by overseer: not now; revisit when: after launch", out)
        self.census(20, "T-20")
        self.req(21, "T-1", "aa")
        self.join(21, 20)
        self.assertEqual(self.ev(20)["reasons"], 2, "a census item holds reason 1 with no requester")

    def test_4_multi_request_member_adds_all_tracks_and_customers_and_at_most_one_reason(self):
        self.item(10, "T-1", "zz")
        self.req(11, "T-2", "aa", track="A", customer="c1")
        self.req(11, "T-2", "bb", track="B", customer="c2")
        self.join(11, 10)
        self.req(12, "T-3", "bb", track="core")
        self.join(12, 10)
        self.req(13, "T-4", "cc", track="none", customer="c1")
        self.join(13, 10, customer="c3")  # the join's key overrides the request's
        e = self.ev(10)
        self.assertEqual(e["members"], [(aid(11), True, None), (aid(12), False, "same requester"),
                                        (aid(13), True, None)])
        self.assertEqual(self.counts(10), (3, 3, 3, 2, 3))  # tracks core, A, B; keys c1, c2, c3; unknown: the item and 12

    def test_5_same_second_joins_count_in_ledger_order_and_a_later_fold_uses_the_snapshot(self):
        self.item(10, "T-1", "zz")
        self.req(11, "T-5", "aa")
        self.req(12, "T-5", "bb")
        self.join(12, 10, ts=iso(100))
        self.join(11, 10, ts=iso(50))  # an earlier ts on a later line: line order wins
        self.assertEqual(self.ev(10)["members"][:2], [(aid(12), True, None), (aid(11), False, "same ticket")])
        self.req(13, "T-6", "cc")
        self.join(13, 10, ts=iso(100))
        self.req(14, "T-7", "dd")
        self.join(14, 10, ts=iso(100))
        manifests = {s: {"program": s} for s in ("zz", "aa", "bb", "cc", "dd")}
        before = coordinate.World(NOW, self.dir, rows={}, manifests=manifests, ledger=[])
        led = self.led()
        self.assertEqual(sc.evidence(led, before, aid(10))["reasons"], 4)
        folded = dict(manifests, dd={"program": "dd", "absorbed_by": "cc"})
        after = coordinate.World(NOW, self.dir, rows={}, manifests=folded, ledger=[])
        self.assertEqual(sc.evidence(led, before, aid(10))["reasons"], 4, "the snapshot taken before the fold")
        e = sc.evidence(led, after, aid(10))
        self.assertEqual((e["reasons"], e["members"][-1]), (3, (aid(14), False, "same requester")))

    def test_6_appealed_withdrawn_or_superseded_member_drops_from_all_four_counts(self):
        self.item(10, "T-1", "zz")
        for i, (prog, track, key) in enumerate([("aa", "A", "c1"), ("bb", "B", "c2"), ("cc", "C", "c3")], start=11):
            self.req(i, f"T-{i}", prog, track=track, customer=key)
            self.join(i, 10)
        self.assertEqual(self.counts(10), (4, 4, 3, 1, 3))
        self.put(id=aid(11), verb="appeal", program="aa", text="different work")
        self.assertEqual(self.counts(10), (3, 3, 2, 1, 2))
        self.put(id=aid(12), verb="withdraw", program="bb", reason="done elsewhere")
        self.assertEqual(self.counts(10), (2, 2, 1, 1, 1))
        self.park(13, supersede="wrong join")
        self.assertEqual(self.counts(10), (1, 1, 0, 1, 0))
        self.assertFalse(any(sc.member(self.led(), aid(i), aid(10)) for i in (11, 12, 13)))

    def test_7_no_transitive_membership_when_the_target_is_joined_elsewhere(self):
        self.item(20, "T-20", "yy")
        self.item(10, "T-10", "zz")
        self.req(11, "T-11", "aa")
        self.join(11, 10)
        self.join(10, 20)  # the item itself joined elsewhere (no ship 1 writer; read compatibly)
        led = self.led()
        self.assertTrue(sc.member(led, aid(11), aid(10)))
        self.assertFalse(sc.member(led, aid(11), aid(20)))
        self.assertEqual([m[0] for m in self.ev(20)["members"]], [aid(10)])
        self.assertEqual(self.counts(20)[0], 2)
        self.assertFalse(sc.is_pool_item(led.ids[aid(10)]), "a joined id is never a pool item")


class Pool(Base):
    def test_8_pool_holds_parked_appealed_ruled_park_and_killed_in_evidence_order(self):
        self.item(1, "T-1", "zz")
        self.req(9, "T-9", "aa")
        self.join(9, 1)  # P1: 2 reasons
        self.req(2, "T-2", "yy")
        self.park(2)
        self.put(id=aid(2), verb="appeal", program="yy", text="it blocks launch")  # appealed park
        self.census(3, "T-3", track="none")  # ruled park, no track
        self.req(4, "T-4", "xx", customer="c1")
        self.kill(4)  # killed, one customer
        self.req(5, "T-5", "ww", ts=iso(-200000))
        self.park(5, ts=iso(-200000))  # like P2, but older evidence
        self.req(6, "T-6", "vv")
        self.put(id=aid(6), verb="admit", decided_by="overseer", reason="go")
        self.req(7, "T-7", "uu")  # pending
        self.item(8, "T-8", "tt")
        self.put(id=aid(8), verb="withdraw", program="tt", reason="gone")
        self.census(12, "T-12", "admit")
        self.req(13, "T-13", "ss")
        self.put(id=aid(13), verb="amend", decided_by="overseer", reason="r", changes="c")
        self.put(id=aid(13), verb="appeal", program="ss", text="t")
        led = self.led()
        order = [a for a, _ in av.pool_items(led, self.world())]
        self.assertEqual(order, [aid(1), aid(4), aid(2), aid(5), aid(3)])
        lines = ad.pool(NOW, programs=self.dir)
        self.assertEqual(lines[0], "Pool (5); details: admit.py show --id <id>")
        self.assertEqual([ln.split()[1] for ln in lines[1:]], order)
        self.assertIn("[killed] 1 reason, 1 track, 1 customer, 0 requests", lines[2])
        self.assertIn("[PARKED] 2 reasons", lines[1])
        self.assertTrue(lines[1].endswith("; revisit: after launch"))

    def test_9_default_pool_cuts_after_order_counts_hidden_by_class_and_all_finds_item_past_80(self):
        self.assertEqual(ad.pool(NOW, programs=self.dir), ["Pool (0)"])
        for i in range(1, 91):
            self.req(i, f"T-{i}", "zz", what="x" * 120)
            self.park(i, ts=iso(-1000 - i), revisit_when="y" * 100)
        for i in range(100, 103):
            self.req(i, f"T-{i}", "zz")
            self.kill(i, ts=st.now_iso(NOW.timestamp() - 100 * 86400))
        self.req(103, "T-103", "zz")
        self.kill(103, ts=st.now_iso(NOW.timestamp() - 100 * 86400))
        self.req(104, "T-104", "aa")
        self.join(104, 103)  # an old kill with a member stays in the default view, and ranks first
        self.req(105, "T-105", "zz")
        self.kill(105, ts=iso(-500))
        lines = ad.pool(NOW, programs=self.dir)
        self.assertEqual(lines[0], "Pool (95); details: admit.py show --id <id>")
        self.assertEqual(lines[1].split()[1], aid(103))
        self.assertEqual(len(lines), 1 + 80 + 1)
        self.assertEqual(lines[-1], "+15 more (3 older kills, 12 past 80 lines): admit.py pool --all")
        self.assertTrue(all(len(ln) <= 160 for ln in lines), max(len(ln) for ln in lines))
        self.assertNotIn(aid(90), " ".join(lines))
        everything = ad.pool(NOW, all_=True, programs=self.dir)
        self.assertEqual(len(everything), 96)
        self.assertIn(aid(90), everything[-4])  # the oldest park, then the three old kills
        rc, out = self.cli("pool", "--json")
        data = json.loads(out)
        self.assertEqual((rc, data["ok"], len(data["items"]), data["hidden"]), (0, True, 80, 15))
        self.assertEqual(set(data["items"][0]), {"id", "kind", "ticket", "track", "state", "reasons", "tracks",
                                                  "customers", "unknown_customers", "requests", "last"})

    def test_10_counts_are_identical_across_cli_page_role_load_and_fused(self):
        self.manifest("zz")
        self.manifest("aa")
        self.manifest("bb")
        self.item(10, "T-1", "zz")
        self.req(11, "T-2", "aa", track="A", customer="c1")
        self.join(11, 10)
        self.req(12, "T-3", "bb")
        self.join(12, 10)
        self.req(13, "T-2", "bb")
        self.join(13, 10)
        led, world = self.led(), self.world()
        ev = sc.evidence(led, world, aid(10))
        want = {k: ev[k] for k in ("reasons", "tracks", "customers", "unknown_customers", "requests")}
        self.assertEqual(want, {"reasons": 3, "tracks": 2, "customers": 1, "unknown_customers": 3, "requests": 3})
        _, out = self.cli("pool", "--json")
        cli = json.loads(out)["items"][0]
        page = av.page_model(NOW, self.dir)["pool"][0]
        for src in (cli, page):
            self.assertEqual({k: src[k] for k in want}, want)
        text = sc.counts_text(ev)
        self.assertIn(text, av.admissions_block("overseer", OVS, NOW, self.dir))
        self.assertIn(f"{aid(10)}: {text}]", av.admissions_block("aa", "", NOW, self.dir))
        self.assertIn(f"evidence: {text}", " ".join(ad.show(NOW, aid(10), self.dir)))
        fused = [a for a in led.ids if sc.member(led, a, aid(10))]
        self.assertEqual(fused, [m[0] for m in ev["members"]])
        self.assertEqual(len(fused), want["requests"])
        self.put(id=aid(10), verb="admit", decided_by="overseer", reason="enough reasons", supersede="start",
                 fused=fused, owner="zz", cut_ticket="T-CUT", ceiling={"cut": "one cut"})
        led = self.led()
        self.assertEqual([a for a, _ in av.pool_items(led, self.world())], [])
        self.assertEqual(self.counts(10)[-1], 0, "fused ids never count again")
        block = av.admissions_block("bb", "", NOW, self.dir)
        self.assertIn("Covered by a start (2):", block)
        self.assertIn("Parked or joined (0):", block)
        for a in (aid(12), aid(13)):
            self.assertIn(f"- {a} ", block)
        self.assertIn(f"covered by {aid(10)} admitted (by overseer): admit.py show --id {aid(10)}]", block)
        mine = ad.mine(NOW, "aa", all_=True, programs=self.dir)
        self.assertIn(f"- {aid(11)} covered by a start on {aid(10)}: admit.py show --id {aid(10)}", mine)


class Authority(Base):
    def test_11_overseer_mutation_on_a_founder_join_is_refused_and_ledger_bytes_unchanged(self):
        self.item(10, "T-1", "zz")
        self.req(11, "T-2", "aa")
        self.join(11, 10, founder=True)
        before = self.bytes()
        for verb in ad.VERDICTS:
            for supersede in (None, "re-decide"):
                with self.subTest(verb=verb, supersede=supersede), \
                        self.assertRaisesRegex(ad.Refused, "is joined, controlled by a founder ruling"):
                    ad.decide(NOW, OVS, verb, "overseer", aid(11), "r", changes="c", revisit_when="l",
                              supersede=supersede, programs=self.dir, rows={})
        self.assertEqual(self.bytes(), before)
        self.req(12, "T-3", "bb")
        self.join(12, 10)  # an Overseer join: the Overseer may re-decide it with --supersede
        with self.assertRaisesRegex(ad.Refused, "already answered"):
            ad.decide(NOW, OVS, "park", "overseer", aid(12), "r", revisit_when="l", programs=self.dir, rows={})
        out = ad.decide(NOW, OVS, "park", "overseer", aid(12), "r", revisit_when="l", supersede="wrong join",
                        programs=self.dir, rows={})
        self.assertEqual(out[0], f"{aid(12)} parked")
        self.assertFalse(sc.member(self.led(), aid(12), aid(10)))
        before = self.bytes()
        with self.assertRaisesRegex(ad.Refused, "join needs --into"):
            ad.decide(NOW, OVS, "join", "overseer", aid(12), "r", supersede="x", programs=self.dir, rows={})
        with self.assertRaisesRegex(ad.Refused, "join needs --into"):
            ad.ruling(NOW, OVS, "join", "q", "r", aid(12), programs=self.dir, rows={})
        self.assertEqual(self.bytes(), before)


class Disclosure(Base):
    def test_12_customer_name_never_appears_outside_ledger_and_show_including_refusals(self):
        self.manifest("zz")
        self.manifest("aa")
        self.manifest("overseer")
        with open(os.path.join(self.dir, sc.GOAL), "w") as fh:
            fh.write(f"# Goal\n\n## End goal\n\nship it\n\n## Customers\n\n- c7: {NAME}\n- c8: Quorra Labs\n- bad: x\n")
        self.assertEqual(sc.customer_keys(self.dir), frozenset({"c7", "c8"}))
        self.item(10, "T-1", "zz", customer="c7")
        self.req(11, "T-2", "aa", customer="c7")
        self.join(11, 10, founder=True, customer="c8")
        self.req(12, "T-3", "aa", kind="review")
        views = [ad.pool(NOW, programs=self.dir), ad.pool(NOW, True, True, self.dir), av.page_model(NOW, self.dir),
                 av.admissions_block("overseer", OVS, NOW, self.dir), av.admissions_block("aa", "", NOW, self.dir),
                 ad.mine(NOW, "aa", all_=True, programs=self.dir), ad.queue(NOW, self.dir),
                 ad.rulings(NOW, programs=self.dir),
                 ad.gate_view(NOW, "local_5e551001", "T-2", "core", "spec", "w", "y", "c", 1, self.dir, {})]
        try:
            ad.decide(NOW, OVS, "admit", "overseer", aid(11), "r", supersede="x", programs=self.dir, rows={})
        except ad.Refused as exc:
            views.append(str(exc))
        try:
            sc.validate_row(dict(NEW_SHAPES[0], customer=NAME))
        except st.SchemaError as exc:
            views.append(str(exc))
        self.assertEqual(len(views), 11)
        for v in views:
            text = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
            self.assertNotIn(NAME, text)
            self.assertNotIn("Quorra", text)
            self.assertIsNone(KEY_RX.search(text), text[:300])
        shown = "\n".join(ad.show(NOW, aid(11), self.dir))
        self.assertNotIn(NAME, shown)
        self.assertIsNotNone(KEY_RX.search(shown), "show may print a key, never a name")
        self.assertIn("2 customers", shown)


class Page(Base):
    def test_13_page_payload_has_pool_in_evidence_order_no_parked_key_and_block_fits_budget(self):
        self.manifest("zz")
        self.manifest("aa")
        for i in range(1, 31):
            self.req(i, f"T-{i}", "zz", what="x" * 150)
            self.park(i, revisit_when="r" * 150)
        self.req(40, "T-40", "aa", customer="c1")
        self.join(40, 30)
        for i in range(41, 44):
            self.req(i, f"T-{i}", "aa", what="q" * 150)  # a small open queue
        m = av.page_model(NOW, self.dir)
        self.assertNotIn("parked", m)
        led = self.led()
        self.assertEqual([i["id"] for i in m["pool"]], [a for a, _ in av.pool_items(led, self.world())])
        self.assertEqual(m["pool"][0]["id"], aid(30))
        self.assertEqual((m["pool"][0]["reasons"], m["pool"][0]["requests"], m["pool_hidden"]), (2, 1, 0))
        self.assertTrue(all("members" not in i and "customer" not in i for i in m["pool"]))
        self.assertEqual([i["into"] for i in m["decided_week"] if i["id"] == aid(40)], [aid(30)])
        for slug, session in (("overseer", OVS), ("aa", ""), ("zz", "")):
            text = av.admissions_block(slug, session, NOW, self.dir)
            self.assertNotIn("over budget", text)
            self.assertLessEqual(len(text.encode("utf-8")), sc.BLOCK_BUDGET, slug)
        ov = av.admissions_block("overseer", OVS, NOW, self.dir)
        self.assertIn("Pool (30), read before deciding:", ov)
        self.assertIn("- +20 more: admit.py pool --all", ov)
        self.assertLess(ov.index("Queue (3)"), ov.index("Pool (30)"))
        self.assertIn(f"Parked or joined (1):\n- {aid(40)} ", av.admissions_block("aa", "", NOW, self.dir))


class Shape(unittest.TestCase):
    def test_14_views_module_never_imports_admit_and_old_definitions_are_gone(self):
        def tree(name):
            with open(os.path.join(HERE, name), encoding="utf-8") as fh:
                return ast.parse(fh.read())
        imports = set()
        for n in ast.walk(tree("admit_views.py")):
            if isinstance(n, ast.Import):
                imports |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                imports.add(n.module)
        self.assertNotIn("admit", imports)
        moved = {"admissions_block", "page_model", "goal_lines", "_item", "_now_lines", "_capped", "own_ids",
                 "_family", "_manifests", "queue_ids", "standing"}
        defs = {n.name for n in tree("admit.py").body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
        self.assertEqual(defs & (moved | {"_parked_sort"}), set())
        views = {n.name for n in tree("admit_views.py").body if isinstance(n, ast.FunctionDef)}
        self.assertLessEqual(moved | {"pool"}, views)
        self.assertNotIn("_parked_sort", views)
        for name, attr in (("role_brief.py", "admissions_block"), ("state_index.py", "page_model")):
            calls = {(n.value.id, n.attr) for n in ast.walk(tree(name))
                     if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
            self.assertIn(("admit_views", attr), calls)
            self.assertNotIn(("admit", attr), calls)
        for name in ("admit.py", "admit_views.py", "admit_schema.py"):
            with open(os.path.join(HERE, name), encoding="utf-8") as fh:
                self.assertLess(sum(1 for _ in fh), 800, name)
        self.assertIn("join", ad.VERDICTS)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):  # the join verb exists; --into required
            ad.main(["join", "--program", "overseer", "--id", aid(1), "--reason", "r"])
        self.assertIn("the following arguments are required: --into", err.getvalue())


# ---------- ship 2: the writes, through admit.py's writers ----------

FRI = dt.datetime(2026, 11, 27, 15, 0, tzinfo=dt.timezone.utc)
MON = dt.datetime(2026, 11, 30, 9, 0, tzinfo=dt.timezone.utc)  # the next ISO week
SOLO = "local_5e55100a"


def payloads(out):
    return [json.loads(ln.partition("\n")[2]) for ln in out if ln.startswith("SendMessage")]


class Writers(Base):
    """Rows written through admit.py's writers; a fake session index makes the named managers present."""

    def setUp(self):
        super().setUp()
        self.rows = {}

    def live(self, slug, present=True, **kw):
        sid = "local_" + (slug.encode().hex() + "00000000")[:8]
        self.manifest(slug, manager_session=sid, **kw)
        if present:
            self.rows[sid] = {"sessionId": sid, "title": "[Manager] X", "lastActivityAt": iso(-60)}
        return sid

    def goal(self, customers=True):
        section = f"## Customers\n\n- c7: {NAME}\n- c8: Quorra Labs\n" if customers else ""
        with open(os.path.join(self.dir, sc.GOAL), "w") as fh:
            fh.write(f"# Goal\n\n## End goal\n\nship it\n\n{section}")

    def ask(self, ticket, program=None, session="", kind="spec", now=NOW, **kw):
        out = ad.request(now, session, ticket, "core", kind, "w", "why", "cut", 1, program=program,
                         programs=self.dir, rows=self.rows, **kw)
        return next(ln.split()[1] for ln in out if ln.startswith("id adm-"))

    def ovs(self, verb, a, now=NOW, **kw):
        kw.setdefault("revisit_when", "after launch" if verb == "park" else None)
        return ad.decide(now, OVS, verb, "overseer", a, kw.pop("reason", "same work"), programs=self.dir,
                         rows=self.rows, **kw)

    def founder(self, verdict, a=None, now=NOW, **kw):
        return ad.ruling(now, OVS, verdict, "Do it", "r", a, kw.pop("new", None), programs=self.dir, rows=self.rows,
                         **kw)

    def parked(self, ticket, program="zz", **kw):
        p = self.ask(ticket, program, **kw)
        self.ovs("park", p, reason="not now")
        return p

    def start(self, p, now=NOW, **kw):
        kw.setdefault("supersede", "enough reasons")
        kw.setdefault("owner", "zz")
        kw.setdefault("cut_ticket", "T-CUT")
        kw.setdefault("ceiling", {"cut": "one cut"})
        return self.ovs("admit", p, now=now, reason="start", **kw)

    def refuses(self, pattern, fn, *a, **kw):
        before = self.bytes()
        with self.assertRaisesRegex(ad.Refused, pattern) as cm:
            fn(*a, **kw)
        self.assertEqual(self.bytes(), before, pattern)
        return str(cm.exception)

    def last(self, a):
        return sc.last_decision(self.led().ids[a])

    def counts_of(self, a):
        e = sc.evidence(self.led(), self.world(), a)
        return (e["reasons"], e["tracks"], e["customers"], e["unknown_customers"], e["requests"])


class Join(Writers):
    def test_15_join_needs_overseer_a_pending_request_and_a_pool_target_never_itself(self):
        self.live("zz")
        self.live("aa")
        p = self.parked("T-1")
        r = self.ask("T-2", "aa")
        other = self.ask("T-3", "aa")
        mine = self.ask("T-4", session=SOLO)
        self.refuses("join needs --program overseer", ad.decide, NOW, OVS, "join", "aa", r, "r", into=p,
                     programs=self.dir, rows=self.rows)
        self.refuses("cannot decide it", ad.decide, NOW, SOLO, "join", "overseer", mine, "r", into=p,
                     programs=self.dir, rows=self.rows)
        self.refuses("cannot join itself", self.ovs, "join", r, into=r)
        self.refuses(f"{other} is pending: not in the pool", self.ovs, "join", r, into=other)
        self.refuses("unknown pool item adm-20991231-abcdef", self.ovs, "join", r, into="adm-20991231-abcdef")
        late = self.ask("T-5", "aa", now=NOW - dt.timedelta(days=2))
        self.refuses("timed-out: the founder holds it", self.ovs, "join", late, into=p)
        out = self.ovs("join", r, into=p, reason="same work as the parked item")
        self.assertEqual(out[0], f"{r} joined → {p} (by overseer); {p} now has 2 reasons, 1 track, 0 customers "
                                 "(+2 unknown), 1 request")
        msg = payloads(out)[0]
        self.assertEqual(msg["to"], self.live("aa"))
        self.assertIn(f"[admission {r}] joined into {p} (T-1, parked (by overseer)) by overseer: same work as the "
                      f"parked item; {p} now has 2 reasons", msg["message"])
        self.assertIn(f"this request counted; next: stop; you are told when {p} starts", msg["message"])
        self.assertIn(f"appeal|withdraw --id {r}", msg["message"])
        self.assertEqual(sc.state(self.led().ids[r], NOW + dt.timedelta(days=9)), "joined")
        self.assertIn("identical verdict, no new row", self.ovs("join", r, into=p, reason="same work as the "
                                                                "parked item")[0])
        q = self.parked("T-6", "aa")
        self.refuses("already answered", self.ovs, "join", r, into=q)
        self.assertEqual(self.ovs("join", r, into=q, supersede="closer match")[0].split()[:3], [r, "joined", "→"])
        self.assertEqual((sc.evidence(self.led(), self.world(), p)["requests"], sc.evidence(self.led(), self.world(), q)["requests"]), (0, 1))

    def test_16_join_refuses_same_ticket_review_target_with_members_and_started_target_inside_lock(self):
        for s in ("zz", "aa", "bb"):
            self.live(s)
        p = self.parked("T-1")
        review = self.ask("T-1", "aa", kind="review")
        self.refuses("reviews .* own ticket T-1: decide it through the review gate", self.ovs, "join", review,
                     into=p)
        q = self.parked("T-5", "bb")
        m = self.ask("T-6", "aa")
        self.ovs("join", m, into=q)
        self.refuses(f"{q} is a pool item with joined requests", self.ovs, "join", q, into=p, supersede="fold")
        r = self.ask("T-2", "aa")
        real = ad._world

        def racing(now, programs, rows):  # another writer starts the target after this one read its world
            world = real(now, programs, rows)
            self.put(id=p, verb="admit", decided_by="overseer", reason="go", supersede="start")
            return world
        with unittest.mock.patch.object(ad, "_world", racing), \
                self.assertRaisesRegex(ad.Refused, f"{p} is admitted \\(by overseer\\): not in the pool"):
            self.ovs("join", r, into=p)
        self.assertEqual([x["verb"] for x in self.led().ids[r]], ["request"], "the target is read inside the lock")
        self.refuses("not in the pool", self.ovs, "join", r, into=p)
        p2, r2, blocked = self.parked("T-7", "bb"), self.ask("T-8", "aa"), []
        real_check = ad.ap.check_join

        def contended(led, rid, into, now):  # a lock-respecting writer tries to start the target mid-decision
            with open(sc.ledger_path(self.dir) + ".lock", "a") as fh:
                try:
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    blocked.append(into)
                else:
                    self.put(id=p2, verb="admit", decided_by="overseer", reason="go", supersede="start")
                    fcntl.flock(fh, fcntl.LOCK_UN)
            return real_check(led, rid, into, now)
        with unittest.mock.patch.object(ad.ap, "check_join", contended):
            self.ovs("join", r2, into=p2)
        self.assertEqual(blocked, [p2], "the decision holds the ledger lock from its read to its append")
        self.assertTrue(sc.is_pool_item(self.led().ids[p2]))

    def test_17_founder_ruling_joins_a_timed_out_request_and_a_requester_may_appeal_or_withdraw(self):
        for s in ("zz", "aa", "bb"):
            self.live(s)
        p = self.parked("T-1")
        late = self.ask("T-2", "aa", now=NOW - dt.timedelta(days=2))
        self.assertEqual(sc.state(self.led().ids[late], NOW), "timed-out")
        self.refuses("the founder holds it", self.ovs, "join", late, into=p)
        out = self.founder("join", late, into=p)
        self.assertEqual(out[0], f"{late} joined → {p} (ruled); {p} now has 2 reasons, 1 track, 0 customers "
                                 "(+2 unknown), 1 request")
        self.assertIn("by founder", payloads(out)[0]["message"])
        self.assertEqual(sc.controller(self.led().ids[late]), "founder")
        self.refuses("controlled by a founder ruling", self.ovs, "join", late, into=p, supersede="x")
        other = self.ask("T-3", "bb")
        self.ovs("join", other, into=p)
        self.assertEqual(sc.evidence(self.led(), self.world(), p)["requests"], 2)
        self.assertEqual(ad.appeal(NOW, "", late, "different work", program="aa", programs=self.dir,
                                   rows=self.rows)[0], f"{late} appealed")
        self.assertEqual(sc.evidence(self.led(), self.world(), p)["requests"], 1)
        self.assertEqual(ad.withdraw(NOW, "", other, "done elsewhere", program="bb", programs=self.dir,
                                     rows=self.rows)[0], f"{other} withdrawn")
        self.assertEqual(self.counts_of(p), (1, 1, 0, 1, 0))
        self.refuses("is withdrawn", self.founder, "join", other, into=p)
        self.refuses("an opening ruling cannot join", self.founder, "join",
                     new={"ticket": "T-9", "track": "core", "kind": "spec", "blocks": []}, into=p)

    def test_18_customer_key_off_the_page_or_with_no_section_is_refused_without_a_name(self):
        self.live("zz")
        self.live("aa")
        p = self.parked("T-1")
        r = self.ask("T-2", "aa")
        texts = [self.refuses("customer: not a key", self.ask, "T-3", "aa", customer="c7")]  # no goal page
        self.goal(customers=False)
        texts.append(self.refuses("customer: not a key", self.ovs, "join", r, into=p, customer="c7"))
        self.goal()
        texts.append(self.refuses("customer: not a key", self.ask, "T-3", "aa", customer="c9"))
        texts.append(self.refuses("customer: not a key", self.founder, "join", r, into=p, customer="c12"))
        rc, out = self.cli("request", "--session", SOLO, "--ticket", "T-4", "--track", "core", "--kind", "spec",
                           "--what", "w", "--why-now", "y", "--smallest-cut", "c", "--est-lanes", "1",
                           "--customer", "c9")
        texts.append(out)
        self.assertEqual(rc, 1)
        for t in texts:
            self.assertNotIn(NAME, t)
            self.assertNotIn("Quorra", t)
            self.assertIsNone(re.search(r"(?<![0-9a-z])c(7|8|9|12)(?![0-9a-z])", t), t)
        s = self.ask("T-3", "aa", customer="c7")
        self.ovs("join", s, into=p, customer="c8")
        self.assertEqual(self.led().ids[s][0]["customer"], "c7")
        self.assertEqual(self.last(s)["customer"], "c8")
        self.assertEqual(self.counts_of(p)[2:4], (1, 1))  # c8 overrides c7; the item is unknown
        with open(sc.ledger_path(self.dir)) as f:
            self.assertNotIn(NAME, f.read())

    def test_19_fused_start_needs_a_resolved_owner_and_cut_ticket_and_records_members(self):
        for s in ("zz", "aa", "bb", "own"):
            self.live(s)
        self.live("own2", present=False, absorbed_by="own")
        p = self.parked("T-1")
        r1, r2 = self.ask("T-2", "aa"), self.ask("T-3", "bb")
        self.ovs("join", r1, into=p)
        self.ovs("join", r2, into=p)
        self.refuses("has 2 joined requests: a fused start needs --owner, --cut-ticket and --cut", self.start, p,
                     owner=None)
        self.refuses("fused start needs", self.start, p, cut_ticket=None)
        self.refuses("fused start needs", self.start, p, ceiling={"lanes_max": 2})
        self.refuses("owner: ghost does not resolve to one terminal program", self.start, p, owner="ghost")
        self.refuses("--owner and --cut-ticket go on a start", self.ovs, "park", r1, supersede="x", owner="zz")
        out = self.start(p, owner="own2")
        self.assertEqual(out[0], f"{p} admitted; fused {r1}, {r2}; owner own; cut ticket T-CUT")
        d = self.last(p)
        self.assertEqual((d["fused"], d["owner"], d["cut_ticket"], d["ceiling"]["cut"]), ([r1, r2], "own", "T-CUT",
                                                                                          "one cut"))
        led = self.led()
        self.assertEqual([sc.state(led.ids[x], NOW) for x in (r1, r2)], ["joined", "joined"])
        self.assertEqual([a for a, _ in av.pool_items(led, self.world())], [])
        r3 = self.ask("T-4", "aa")
        self.refuses("not in the pool", self.ovs, "join", r3, into=p)
        c = self.founder("park", new={"ticket": "T-20", "track": "core", "kind": "census", "blocks": []},
                         revisit_when="later")[0].split()[0]
        self.ovs("join", r3, into=c)
        self.refuses("controlled by a founder ruling", self.start, c)
        rc, out = self.cli("ruling", "--session", OVS, "--id", c, "--verdict", "admit", "--quote", "Start it",
                           "--reason", "enough", "--owner", "own", "--cut-ticket", "T-20-CUT", "--cut", "one cut")
        self.assertEqual(rc, 0, out)
        self.assertEqual((self.last(c)["fused"], self.last(c)["owner"]), ([r3], "own"))
        self.assertTrue(out.startswith(f"{c} ruled: admit; fused {r3}; owner own; cut ticket T-20-CUT"), out)

    def test_20_folded_requesters_on_one_destination_get_one_message_listing_every_id(self):
        for s in ("zz", "cc", "dd"):
            self.live(s)
        self.live("bb", present=False, absorbed_by="cc")
        self.rows[SOLO] = {"sessionId": SOLO, "title": "[Manager] solo", "lastActivityAt": iso(-60)}
        cc = self.live("cc")
        self.manifest("ee", manager_session=cc)  # another family whose manager is cc's session
        p = self.parked("T-1")
        r1, r2, r3 = self.ask("T-2", "cc"), self.ask("T-3", "bb"), self.ask("T-4", session=SOLO)
        r4, r5 = self.ask("T-5", "ee"), self.ask("T-6", session=cc)  # distinct identities, cc's destination
        for r in (r1, r2, r3, r4, r5):
            self.ovs("join", r, into=p)
        sent = payloads(self.start(p))
        self.assertEqual([m["to"] for m in sent], [self.live("zz"), cc, SOLO])
        by = {m["to"]: m["message"] for m in sent}
        self.assertIn(f"[admission {p}] started (admit by overseer) and covers your {r1}, {r2}, {r4}, {r5}: start; "
                      "owner zz; "
                      "cut ticket T-CUT; ceiling {\"cut\": \"one cut\"}; next: do not start these separately",
                      by[self.live("cc")])
        self.assertIn(f"covers your {p}:", by[self.live("zz")])
        self.assertIn(f"covers your {r3}:", by[SOLO])
        two = self.ask("T-8", "dd")
        self.put(id=two, verb="request", program="cc", ticket="T-8", track="core", blocks=[], kind="spec", what="w",
                 why_now="y", smallest_cut="c", est_lanes=1, deadline=iso(86400))
        self.live("dd", present=False, absorbed_by="cc")  # folded after both requested: one destination now
        out = self.ovs("kill", two, reason="dup")
        self.assertEqual([m["to"] for m in payloads(out)], [self.live("cc")])

    def test_21_missed_start_shows_at_monday_role_load_after_friday_start_and_fold(self):
        self.live("zz")
        self.live("aa", present=False)
        self.live("bb")
        p = self.parked("T-1")
        r = self.ask("T-2", "aa")
        s = self.ask("T-3", session="local_dead0000")
        self.ovs("join", r, into=p)
        self.ovs("join", s, into=p)
        out = self.start(p, now=FRI)
        self.assertTrue(any(ln.startswith("ledger-only: aa manager not present") for ln in out), out)
        self.assertTrue(any(ln.startswith("ledger-only: local_dead0000 unresolved") for ln in out), out)
        self.live("aa", present=False, absorbed_by="bb")  # the requester folds over the weekend
        block = av.admissions_block("bb", "", MON, self.dir)
        self.assertIn("Covered by a start (1):", block)
        self.assertIn(f"- {r} ", block)
        self.assertIn(f"[covered by {p} admitted (by overseer): admit.py show --id {p}]", block)
        self.assertIn(f"- {r} covered by a start on {p}: admit.py show --id {p}",
                      ad.mine(MON, "bb", all_=True, programs=self.dir))
        self.assertIn(f"- {s} covered by a start on {p}: admit.py show --id {p}",
                      ad.mine(MON, session="local_dead0000", all_=True, programs=self.dir))
        import role_brief
        loaded = "\n".join(role_brief.admissions_lines("bb", "local_dead0000", MON, self.dir)[0])
        self.assertIn("Covered by a start (2):", loaded)
        self.assertIn(f"- {s} ", loaded)
        self.ovs("park", p, now=MON, supersede="paused", reason="paused")
        self.assertIn("Covered by a start (0):", av.admissions_block("bb", "", MON, self.dir))

    def test_22_reparked_item_never_recounts_or_remessages_earlier_fused_ids(self):
        for s in ("zz", "aa", "bb"):
            self.live(s)
        p = self.parked("T-1")
        r1 = self.ask("T-2", "aa")
        self.ovs("join", r1, into=p)
        self.start(p)
        self.ovs("park", p, supersede="blocked again", reason="blocked")
        self.assertEqual(self.counts_of(p), (1, 1, 0, 1, 0))
        self.ovs("join", r1, into=p, supersede="rejoin", reason="same work again")
        self.assertEqual(self.counts_of(p), (1, 1, 0, 1, 0), "an earlier fused id never counts again")
        r2 = self.ask("T-3", "bb")
        self.ovs("join", r2, into=p)
        self.assertEqual(self.counts_of(p), (2, 1, 0, 2, 1))
        out = self.start(p, supersede="unblocked")
        self.assertEqual(self.last(p)["fused"], [r2])
        self.assertEqual([m["to"] for m in payloads(out)], [self.live("zz"), self.live("bb")])
        self.assertNotIn(r1, " ".join(m["message"] for m in payloads(out)))


class Skip(Writers):
    def test_23_skip_pool_on_pending_ruling_and_override_and_refused_on_a_pool_item(self):
        self.live("zz")
        self.live("aa")
        r = self.ask("T-2", "aa")
        self.assertEqual(self.ovs("admit", r, skip_pool="money")[0], f"{r} admitted; skip: money")
        self.assertEqual(self.last(r)["skip_pool"], "money")
        late = self.ask("T-3", "aa", now=NOW - dt.timedelta(days=2))
        self.assertEqual(self.founder("admit", late, skip_pool="customer-broken")[0],
                         f"{late} ruled: admit; skip: customer-broken")
        c = self.founder("park", new={"ticket": "T-9", "track": "core", "kind": "census", "blocks": []},
                         revisit_when="later")[0].split()[0]
        rc, out = self.cli("ruling", "--json", "--session", OVS, "--new", "--ticket", "T-9", "--track", "core",
                           "--kind", "review", "--verdict", "admit", "--quote", "Prod is down", "--reason", "override",
                           "--skip-pool", "money")
        self.assertEqual(rc, 0, out)
        new = json.loads(out)["output"][0].split()[0]
        self.assertEqual((self.last(new)["skip_pool"], sc.state(self.led().ids[c], NOW)), ("money", "ruled"))
        self.assertTrue(sc.is_pool_item(self.led().ids[c]), "the census park stands")
        p = self.parked("T-1")
        self.refuses(f"skip_pool: {p} was a pool item; starting it is a fused start", self.ovs, "admit", p,
                     supersede="urgent", skip_pool="money")
        self.refuses("was a pool item", self.founder, "admit", p, skip_pool="customer-broken")
        self.refuses("was a pool item", self.founder, "admit", c, skip_pool="money")
        q = self.ask("T-4", "aa")
        self.refuses("skip_pool: on an admit only", self.ovs, "amend", q, changes="c", skip_pool="money")
        decided = {i["id"]: i["skip_pool"] for i in av.page_model(NOW, self.dir)["decided_week"]}
        self.assertEqual((decided[r], decided[late], decided[new]), ("money", "customer-broken", "money"))


if __name__ == "__main__":
    unittest.main()
