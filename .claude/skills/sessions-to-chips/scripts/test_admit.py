#!/usr/bin/env python3
"""Tests for admit.py and admit_schema.py: the admission ledger, its verbs, the week file, the seed migration, the
role-load block and the index page model (admit_views.py). Rules: ../specs/2026-11-29-overseer-admission.md
(Tests 1-22) and ../specs/2026-12-01-parked-work-pool.md (the pool's own tests: test_admit_pool.py)."""
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
# Before any store import: the store reads its paths once, at import. Never the real dir. The same temp layout as
# test_render_state and test_build_overview, so whichever module discovery imports first, every one sees one root.
TMP = os.environ.setdefault("STATE_PAGE_TEST_TMP", tempfile.mkdtemp(prefix="state-page-test-"))
for key, value in {"S2C_CLAUDE_HOME": TMP, "S2C_STORE": os.path.join(TMP, "store"),
                   "S2C_SESSION_INDEX": os.path.join(TMP, "index.json"),
                   "WORK_STATE_PROGRAMS": os.path.join(TMP, "orchestrator", "programs"),
                   "WORK_STATE_DIR": os.path.join(TMP, "ws"), "WORK_STATE_LANE_ROWS": os.path.join(TMP, "lanes.jsonl"),
                   "WORK_STATE_ANALYTICS": os.path.join(TMP, "analytics.jsonl"), "RENDER_STATE_NO_OPEN": "1"}.items():
    os.environ.setdefault(key, value)
import admit as ad  # noqa: E402
import admit_views as av  # noqa: E402
import admit_schema as sc  # noqa: E402
import jsonl_ledger as jl  # noqa: E402
import state_index as si  # noqa: E402
import work_state_store as st  # noqa: E402

NOW = dt.datetime(2026, 11, 25, 12, 0, tzinfo=dt.timezone.utc)  # a Wednesday in 2026-W48
SEED = os.path.join(HERE, "fixtures", "admissions-seed.jsonl")
OVS = "local_0e0e0e0e"


def iso(delta_s=0, now=NOW):
    return st.now_iso(now.timestamp() + delta_s)


def mrow(sid, title="[Manager] X", seen=-60):
    return {"sessionId": sid, "title": title, "lastActivityAt": iso(seen)}


def aid_of(out):
    return next(ln.split()[1] for ln in out if re.match(r"^id adm-", ln))


def payload(line):
    head, _, body = line.partition("\n")
    return json.loads(body) if head.startswith("SendMessage") else None


def week_doc(week, **kw):
    return dict({"schema": sc.WEEK_SCHEMA, "week": week, "approved_quote": "Approve", "answer_window_h": 12,
                 "lines": [{"line": "core", "finish_line": "f", "current_step": "s", "budget_lanes": 2,
                            "now": [{"ticket": "T-1"}]},
                           {"line": "A", "finish_line": "f", "current_step": "s", "budget_lanes": 1, "now": []}],
                 "burn": []}, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.rows = {}

    def manifest(self, slug, session=None, live=True, **kw):
        session = session or "local_" + (slug.encode().hex() + "00000000")[:8]
        with open(os.path.join(self.dir, f"{slug}.json"), "w") as fh:
            json.dump(dict({"program": slug, "goal": "g", "manager_session": session, "updated_at": iso(-60)}, **kw), fh)
        if live:
            self.rows[session] = mrow(session)
        return session

    def req(self, ticket="T-1", kind="spec", program="aa", session="", now=NOW, track="core", what="w"):
        return ad.request(now, session, ticket, track, kind, what, "why", "cut", 2, program=program,
                          programs=self.dir, rows=self.rows)

    def decide(self, verb, aid, now=NOW, **kw):
        kw.setdefault("revisit_when", "later" if verb == "park" else None)
        kw.setdefault("changes", "smaller" if verb == "amend" else None)
        return ad.decide(now, OVS, verb, "overseer", aid, kw.pop("reason", "r"), programs=self.dir, rows=self.rows,
                         **kw)

    def rule(self, aid=None, verdict="admit", now=NOW, new=None, **kw):
        return ad.ruling(now, OVS, verdict, "Approve", "r", aid, new, programs=self.dir, rows=self.rows, **kw)

    def led(self):
        return sc.Ledger(self.dir)

    def seed(self, migrate=True):
        shutil.copyfile(SEED, sc.ledger_path(self.dir))
        if migrate:
            ad.migrate_seed(NOW, True, self.dir)


TS, ID = "2026-11-25T12:00:00Z", "adm-20261125-abcdef"
BASE = {"ts": TS, "id": ID, "session": "local_aaaa1111"}
VALID = {
    "request": dict(BASE, verb="request", ticket="T-1", track="core", blocks=[], kind="spec", what="w", why_now="y",
                    smallest_cut="c", est_lanes=1, deadline=TS),
    "admit": dict(BASE, verb="admit", decided_by="overseer", reason="r", ceiling={"lanes_max": 2}),
    "amend": dict(BASE, verb="amend", decided_by="overseer", reason="r", changes="c"),
    "park": dict(BASE, verb="park", decided_by="overseer", reason="r", revisit_when="later", rank="NEXT"),
    "kill": dict(BASE, verb="kill", decided_by="overseer", reason="r"),
    "appeal": dict(BASE, verb="appeal", text="t"),
    "withdraw": dict(BASE, verb="withdraw", reason="r"),
    "ruling": dict(BASE, verb="ruling", decided_by="founder", verdict="admit", quote="Approve", reason="r", rank="NOW"),
}
REQUIRED = {"request": "deadline", "admit": "reason", "amend": "changes", "park": "revisit_when", "kill": "decided_by",
            "appeal": "text", "withdraw": "reason", "ruling": "quote"}
DISALLOWED = {"request": ("decided_by", "overseer"), "admit": ("text", "t"), "amend": ("verdict", "admit"),
              "park": ("ceiling", {}), "kill": ("ceiling", {}), "appeal": ("reason", "r"),
              "withdraw": ("text", "t"), "ruling": ("what", "w")}


class Schema(Base):
    def test_falsifiers_max_is_a_non_negative_int_ceiling_key_with_a_flag_on_every_verdict(self):
        for good in (0, 2):
            sc.validate_ceiling({"falsifiers_max": good})
        for bad in (-1, "2", 1.5):
            with self.assertRaises(st.SchemaError, msg=repr(bad)):
                sc.validate_ceiling({"falsifiers_max": bad})
        a = ad._parser().parse_args(["admit", "--program", "overseer", "--id", ID, "--reason", "r",
                                     "--lanes-max", "8", "--falsifiers-max", "0"])
        with unittest.mock.patch.object(ad, "decide", return_value=[]) as decide:
            ad._run(a, NOW)
        self.assertIn({"lanes_max": 8, "falsifiers_max": 0}, decide.call_args.args)

    def test_1_schema_refuses_unknown_disallowed_missing_and_mistyped_keys(self):
        for verb, row in VALID.items():
            with self.subTest(verb=verb):
                sc.validate_row(row)
                for bad in (dict(row, bogus=1), dict(row, ts=1), dict(row, session=None),
                            {k: v for k, v in row.items() if k != REQUIRED[verb]},
                            {k: v for k, v in row.items() if k != "session"},
                            dict(row, **{DISALLOWED[verb][0]: DISALLOWED[verb][1]}), dict(row, id="adm-1")):
                    with self.assertRaises(st.SchemaError, msg=str(bad)):
                        sc.validate_row(bad)
        r = VALID["request"]
        for bad in (dict(r, what="two\nlines"), dict(r, what="x" * 201), dict(r, est_lanes=0), dict(r, kind="census"),
                    dict(r, track="has space"), dict(r, blocks=["ok", "not ok"]), dict(r, deadline="2026-11-25")):
            with self.assertRaises(st.SchemaError, msg=str(bad)):
                sc.validate_row(bad)
        for bad in (dict(VALID["admit"], decided_by="founder"), dict(VALID["park"], rank="BURN"),
                    dict(VALID["admit"], ceiling={"review_tier": "huge"}), dict(VALID["admit"], ceiling={"x": 1}),
                    dict(VALID["ruling"], verdict="maybe"), dict(VALID["ruling"], verdict="amend")):
            with self.assertRaises(st.SchemaError, msg=str(bad)):
                sc.validate_row(bad)
        with self.assertRaises(st.SchemaError):
            sc.validate_row({"ts": TS, "id": ID})


class Migration(Base):
    def test_2_seed_fixture_migrates_valid_and_second_apply_is_noop(self):
        self.seed(migrate=False)
        path = sc.ledger_path(self.dir)
        with open(path, "rb") as fh:
            before = fh.read()
        dry = ad.migrate_seed(NOW, False, self.dir)
        self.assertEqual(dry[0], "dry run: would migrate 4 rows")
        self.assertIn("  requester_session -> session: 4", dry)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), before)
        out = ad.migrate_seed(NOW, True, self.dir)
        self.assertTrue(out[0].startswith("migrated 4 rows; backup "), out)
        with open(path + ".pre-migrate", "rb") as fh:
            self.assertEqual(fh.read(), before)
        led = self.led()
        self.assertEqual((led.rows, led.bad, led.legacy, led.error), (4, 0, 0, None))
        self.assertEqual(ad.show(NOW, "adm-20261129-001", self.dir)[0], "adm-20261129-001 ruled: admit")
        r2, r3, r4 = (led.ids[f"adm-20261129-00{i}"][0] for i in (2, 3, 4))
        self.assertEqual((r2["ceiling"], r2["track"], r2["revisit_when"]), ({}, "none", "after the A front ships its first slice"))
        self.assertEqual((r3["kind"], r3["rank"]), ("burn", "BURN"))
        self.assertNotIn("revisit_when", r3)
        self.assertEqual(r4["ts"], "2026-11-29T00:00:00Z")
        self.assertEqual(ad.migrate_seed(NOW, True, self.dir), ["already migrated"])
        with open(path + ".pre-migrate", "rb") as fh:
            self.assertEqual(fh.read(), before)


def R(verb, **kw):
    return dict({"verb": verb, "ts": TS, "decided_by": "founder" if verb == "ruling" else "overseer"}, **kw)


class Derived(unittest.TestCase):
    def test_3_derived_states_pending_timed_out_answered_appealed_ruled(self):
        req = R("request", deadline=iso(3600))
        later = NOW + dt.timedelta(hours=2)
        self.assertEqual(sc.state([req], NOW), "pending")
        self.assertEqual(sc.state([req], later), "timed-out")
        for verb, s in sc.STATE_OF.items():
            self.assertEqual(sc.state([req, R(verb)], later), s)  # an answer beats the timeout
        parked = [req, R("park")]
        self.assertEqual(sc.state(parked + [R("appeal")], NOW), "appealed")
        self.assertEqual(sc.state(parked + [R("appeal"), R("ruling", verdict="admit")], NOW), "ruled")
        self.assertEqual(sc.label(parked + [R("appeal"), R("ruling", verdict="kill")], NOW), "ruled: kill")
        self.assertEqual(sc.state(parked + [R("appeal"), R("ruling", verdict="admit"), R("appeal")], NOW), "appealed")
        self.assertEqual(sc.state([req, R("ruling", verdict="park"), R("park")], NOW), "parked")  # the last decision
        self.assertEqual(sc.label(parked, NOW), "parked (by overseer)")
        self.assertEqual(sc.state(parked + [R("appeal"), R("withdraw")], later), "withdrawn")  # withdrawn wins


class Verbs(Base):
    def setUp(self):
        super().setUp()
        self.manifest("aa")
        self.manifest("bb")

    def test_4_request_prints_prior_admissions_and_still_writes_its_row(self):
        self.seed()
        out = self.req(ticket="T-101")
        self.assertIn("prior: adm-20261129-001 ruled: admit", out)
        new = aid_of(out)
        self.assertNotEqual(new, "adm-20261129-001")
        self.assertEqual(sc.state(self.led().ids[new], NOW), "pending")
        self.assertIn("prior: none", self.req(ticket="T-555"))
        self.assertEqual(self.led().rows, 6)

    def test_5_overseer_verbs_need_overseer_and_refuse_ruled_or_appealed_ids(self):
        a = aid_of(self.req("T-1"))
        with self.assertRaisesRegex(ad.Refused, "needs --program overseer"):
            ad.decide(NOW, "", "admit", "aa", a, "r", programs=self.dir, rows=self.rows)
        self.rule(a)
        with self.assertRaisesRegex(ad.Refused, "is ruled"):
            self.decide("admit", a)
        b = aid_of(self.req("T-2"))
        self.decide("park", b)
        ad.appeal(NOW, "", b, "it blocks the A front", "aa", self.dir, self.rows)
        with self.assertRaisesRegex(ad.Refused, "is appealed"):
            self.decide("admit", b, supersede="try again")
        with self.assertRaisesRegex(ad.Refused, "unknown id"):
            self.decide("admit", "adm-20261125-ffffff")

    def test_6_appeal_only_from_requester_after_amend_park_or_kill(self):
        a = aid_of(self.req("T-1"))
        with self.assertRaisesRegex(ad.Refused, "is pending"):
            ad.appeal(NOW, "", a, "t", "aa", self.dir, self.rows)
        self.decide("admit", a)
        with self.assertRaisesRegex(ad.Refused, "is admitted"):
            ad.appeal(NOW, "", a, "t", "aa", self.dir, self.rows)
        for ticket, verb in (("T-2", "amend"), ("T-3", "park"), ("T-4", "kill")):
            x = aid_of(self.req(ticket))
            self.decide(verb, x)
            with self.assertRaisesRegex(ad.Refused, "only a requester"):
                ad.appeal(NOW, "", x, "t", "bb", self.dir, self.rows)
            self.assertEqual(ad.appeal(NOW, "", x, "t", "aa", self.dir, self.rows)[0], f"{x} appealed")
            self.assertEqual(sc.state(self.led().ids[x], NOW), "appealed")

    def test_7_request_is_idempotent_for_an_open_ticket_and_kind(self):
        a = aid_of(self.req("T-1"))
        again = self.req("T-1")
        self.assertIn(f"id {a} already open; no new row", again)
        self.assertEqual(self.led().rows, 1)
        self.assertNotEqual(aid_of(self.req("T-1", kind="build")), a)
        self.decide("admit", a)
        self.assertNotEqual(aid_of(self.req("T-1")), a)  # an answered id is not open
        self.assertEqual(self.led().rows, 4)

    def test_8_doorbell_payload_or_ledger_only_with_why(self):
        out = self.req("T-1")
        self.assertIn("ledger-only: overseer no manager_session", out[-2])
        self.manifest("overseer", OVS, live=False)
        out = self.req("T-2")
        self.assertIn("ledger-only: overseer manager not present", out[-2])
        self.rows[OVS] = mrow(OVS)
        out = self.req("T-3")
        p = payload(out[-2])
        self.assertEqual((p["to"], p["notify_when_idle"]), (OVS, True))
        self.assertIn("decide with:", p["message"])
        self.manifest("overseer", "codex-run-1")
        self.rows["codex-run-1"] = mrow("codex-run-1")
        self.assertTrue(self.req("T-4")[-2].startswith("ledger-only: overseer "))
        # the verdict reaches a session-only requester through World.resolve, or says why not
        solo = "local_5e55100a"
        self.rows[solo] = mrow(solo)
        a = aid_of(self.req("T-5", program=None, session=solo))
        p = payload(self.decide("admit", a)[1])
        self.assertEqual(p["to"], solo)
        self.assertIn(f"[admission {a}] admit by overseer", p["message"])
        b = aid_of(self.req("T-6", program=None, session="local_dead0000"))
        self.assertEqual(self.decide("kill", b)[1],
                         "ledger-only: local_dead0000 unresolved manager id; the row reaches it at its next role load "
                         "(mine block)")

    def test_verdict_is_ledger_only_when_resolved_manager_is_dead(self):
        cli = "12345678-1234-1234-1234-123456789abc"
        live, dead = "local_eeeeeeee", "local_dead0000"
        self.manifest("cc", f"{cli} (formerly {dead})", live=False)
        self.rows[live] = dict(mrow(live), cliSessionId=cli)
        self.rows[dead] = dict(mrow(dead), isArchived=True)
        aid = aid_of(self.req(program="cc"))

        out = self.decide("admit", aid)

        self.assertTrue(out[1].startswith("ledger-only: cc manager not present"), out)
        self.assertEqual(sc.state(self.led().ids[aid], NOW), "admitted")

    def test_10_two_processes_same_ticket_and_kind_open_exactly_one_id(self):
        r, w = os.pipe()
        pids = []
        for program in ("aa", "bb"):
            pid = os.fork()
            if pid == 0:
                os.close(w)
                os.read(r, 1)  # both children start together when the parent closes the pipe
                try:
                    self.req("T-9", program=program)
                    os._exit(0)
                except BaseException:
                    os._exit(1)
            pids.append(pid)
        os.close(r)
        os.close(w)
        codes = [os.waitpid(p, 0)[1] for p in pids]
        self.assertEqual(codes, [0, 0])
        led = self.led()
        self.assertEqual(len(led.ids), 1)
        self.assertEqual(led.rows, 2)
        self.assertEqual({p for p, _ in sc.requesters(next(iter(led.ids.values())))}, {"aa", "bb"})

    def test_17_second_requester_joins_the_open_id_and_the_verdict_follows_a_fold_to_its_owner(self):
        cc = self.manifest("cc")
        self.manifest("bb", live=False, absorbed_by="cc")
        self.manifest("dd")
        self.manifest("ff", live=False, absorbed_by="bb")
        first = self.req("T-7", program="dd")
        a = aid_of(first)
        deadline = self.led().ids[a][0]["deadline"]
        joined = self.req("T-7", program="ff", track="A", now=NOW + dt.timedelta(hours=1))
        self.assertIn(f"id {a} joined as another requester (deadline {deadline}); track differs: core", joined)
        self.assertEqual((len(self.led().ids), self.led().rows), (1, 2))
        self.assertIn(f"id {a} already open; no new row", self.req("T-7", program="cc"))  # same fold family as ff
        out = self.decide("admit", a)
        targets = [payload(x)["to"] for x in out[1:3]]
        self.assertEqual(targets, [self.manifest_session("dd"), cc])
        self.assertTrue(any(a in ln for ln in ad.mine(NOW, "cc", programs=self.dir)))
        self.assertTrue(any(a in ln for ln in ad.mine(NOW, "ff", programs=self.dir)))

    def manifest_session(self, slug):
        with open(os.path.join(self.dir, f"{slug}.json")) as fh:
            return json.load(fh)["manager_session"]

    def test_18_overseer_refuses_timed_out_ids_and_needs_supersede_to_decide_again(self):
        old = aid_of(self.req("T-1", now=NOW - dt.timedelta(hours=48)))
        with self.assertRaisesRegex(ad.Refused, "is timed-out: the founder holds it"):
            self.decide("admit", old)
        self.assertEqual(self.rule(old)[0], f"{old} ruled: admit")
        a = aid_of(self.req("T-2"))
        self.decide("admit", a)
        rows = self.led().rows
        out = self.decide("admit", a)
        self.assertEqual(out[0], f"{a} already admitted (by overseer): identical verdict, no new row")
        self.assertEqual(self.led().rows, rows)
        with self.assertRaisesRegex(ad.Refused, "--supersede"):
            self.decide("park", a)
        self.decide("park", a, supersede="the founder reprioritised")
        self.assertEqual(sc.state(self.led().ids[a], NOW), "parked")

    def test_19_withdraw_only_by_a_requester_and_the_id_leaves_needs_you(self):
        old = aid_of(self.req("T-1", now=NOW - dt.timedelta(hours=48)))
        self.assertEqual([i["id"] for i in av.page_model(NOW, self.dir)["needs_you"]], [old])
        with self.assertRaisesRegex(ad.Refused, "only a requester"):
            ad.withdraw(NOW, "", old, "not needed", "bb", self.dir, self.rows)
        self.assertEqual(ad.withdraw(NOW, "", old, "not needed", "aa", self.dir, self.rows)[0], f"{old} withdrawn")
        self.assertEqual(av.page_model(NOW, self.dir)["needs_you"], [])
        self.assertEqual(ad.queue(NOW, self.dir), ["queue (0):", "- empty"])
        with self.assertRaisesRegex(ad.Refused, "is withdrawn"):
            self.decide("admit", old)
        solo = aid_of(self.req("T-2", program=None, session="local_5e55100a"))
        with self.assertRaisesRegex(ad.Refused, "only a requester"):
            ad.withdraw(NOW, "local_00000001", solo, "r", None, self.dir, self.rows)
        ad.withdraw(NOW, "local_5e55100a", solo, "r", None, self.dir, self.rows)
        self.assertEqual(sc.state(self.led().ids[solo], NOW), "withdrawn")


class WeekFile(Base):
    def draft(self, doc):
        path = os.path.join(self.dir, "draft.json")
        with open(path, "w") as fh:
            json.dump(doc, fh)
        return path

    def test_9_week_set_validates_installs_atomically_and_keeps_old_file_on_refusal(self):
        out = ad.week_set(self.draft(week_doc("2026-W48")), NOW, "local_aaaa1111", self.dir)
        self.assertEqual(out[0], "installed 2026-W48")
        w, problem = sc.read_week(self.dir)
        self.assertIsNone(problem)
        self.assertEqual((w["set_at"], w["session"]), (iso(), "local_aaaa1111"))
        self.assertEqual(sc.window_h(self.dir), 12)
        with open(sc.week_path(self.dir), "rb") as fh:
            before = fh.read()
        two_core = week_doc("2026-W48")
        two_core["lines"][1]["line"] = "core"
        dup = week_doc("2026-W48", burn=[{"ticket": "T-1"}])
        for bad in (week_doc("2026-W10"), week_doc("2026-W48", answer_window_h=0), two_core, dup,
                    week_doc("2026-W48", extra=1)):
            with self.subTest(bad=bad), self.assertRaises(ad.Refused):
                ad.week_set(self.draft(bad), NOW, "", self.dir)
        with open(sc.week_path(self.dir), "rb") as fh:
            self.assertEqual(fh.read(), before)
        self.assertEqual([f for f in os.listdir(self.dir) if f.endswith(".tmp")], [])
        self.assertEqual(ad.week_set(self.draft(week_doc("2026-W49")), NOW, "", self.dir)[0], "installed 2026-W49")
        self.assertEqual(ad.week_show(self.dir)[-1], "valid: yes")
        self.manifest("aa")
        a = aid_of(self.req("T-2"))
        self.assertEqual(self.led().ids[a][0]["deadline"], iso(12 * 3600))  # the week file's window

    def test_12_page_model_sections_and_unknown_on_broken_week(self):
        self.manifest("aa")
        ad.week_set(self.draft(week_doc("2026-W48")), NOW, "", self.dir)
        with open(os.path.join(self.dir, sc.GOAL), "w") as fh:
            fh.write("# Goal\n\n## End goal\n\nfirst line\nsecond line\nthird line\n\n## Other\nx\n")
        pending = aid_of(self.req("T-1"))
        late = aid_of(self.req("T-2", now=NOW - dt.timedelta(hours=48)))
        parked, nxt = aid_of(self.req("T-3")), aid_of(self.req("T-4"))
        self.decide("park", parked, rank="PARKED", now=NOW - dt.timedelta(minutes=1))
        self.decide("park", nxt, rank="NEXT")
        m = av.page_model(NOW, self.dir)
        self.assertEqual((m["ok"], m["present"], m["goal"]), (True, True, ["first line", "second line"]))
        self.assertEqual((m["week"]["id"], m["week"]["current"], m["week"]["window_h"]), ("2026-W48", True, 12))
        self.assertEqual([ln["line"] for ln in m["lines"]], ["core", "A"])
        self.assertEqual([i["id"] for i in m["pending"]], [pending])
        self.assertEqual([i["id"] for i in m["needs_you"]], [late])
        self.assertIn("admit.py ruling --id " + late, m["needs_you"][0]["command"])
        self.assertEqual([i["id"] for i in m["pool"]], [nxt, parked])  # equal counts: newest decision first
        self.assertNotIn("parked", m)
        self.assertEqual({i["id"] for i in m["decided_week"]}, {nxt, parked})
        self.assertEqual((m["ledger_rows"], m["bad_rows"]), (6, 0))
        with open(sc.week_path(self.dir), "w") as fh:
            fh.write("{")
        m = av.page_model(NOW, self.dir)
        self.assertTrue(m["ok"])
        self.assertTrue(m["week"]["problem"].startswith("week file unreadable"), m["week"])
        self.assertEqual((m["week"]["id"], m["lines"]), (None, []))
        with open(sc.week_path(self.dir), "w") as fh:
            json.dump(week_doc("2026-W48", set_at=iso(), session=""), fh)
        self.assertIsNone(av.page_model(NOW, self.dir)["week"]["problem"])
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty)
        m = av.page_model(NOW, empty)
        self.assertEqual((m["ok"], m["present"], m["week"]["problem"]), (True, False, "no week file"))


class Reading(Base):
    def test_11_corrupt_and_orphan_lines_counted_never_fatal(self):
        self.manifest("aa")
        a = aid_of(self.req("T-1"))
        with open(sc.ledger_path(self.dir), "a") as fh:
            fh.write("not json\n")
            fh.write(json.dumps(dict(VALID["admit"], id="adm-20261125-000001")) + "\n")  # orphan
            fh.write(json.dumps(dict(VALID["ruling"], id=a, ticket="T-1", track="core", blocks=[], kind="spec"))
                     + "\n")  # subject keys on an existing id
            fh.write(json.dumps(dict(VALID["admit"], id=a, bogus=1)) + "\n")
        led = self.led()
        self.assertEqual((led.rows, led.bad, led.error), (1, 4, None))
        self.assertIn("4 unreadable rows skipped", ad.queue(NOW, self.dir))
        self.assertEqual(av.page_model(NOW, self.dir)["bad_rows"], 4)
        with open(sc.ledger_path(self.dir), "rb") as fh:
            before = fh.read()
        with self.assertRaisesRegex(ad.Refused, "4 malformed ledger rows"):  # reads tolerate them; writers refuse
            self.req("T-2")  # (pool spec 2026-12-01 §2)
        with open(sc.ledger_path(self.dir), "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_15_reader_tells_missing_empty_malformed_and_unreadable_apart_and_writers_refuse_on_error(self):
        path = os.path.join(self.dir, "x.jsonl")
        self.assertEqual(jl.read(path, sc.validate_row), ([], 0, None))
        open(path, "w").close()
        self.assertEqual(jl.read(path, sc.validate_row), ([], 0, None))
        with open(path, "w") as fh:
            fh.write(json.dumps(VALID["kill"]) + "\n{bad\n\n")
        rows, bad, err = jl.read(path, sc.validate_row, (ValueError, st.SchemaError))
        self.assertEqual((len(rows), bad, err), (1, 1, None))
        rows, bad, err = jl.read(self.dir, sc.validate_row)
        self.assertEqual(rows, [])
        self.assertTrue(err and "Error" in err, err)

        class MidRead:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def __iter__(self):
                yield json.dumps(VALID["kill"]) + "\n"
                raise OSError(5, "EIO")
        with unittest.mock.patch("jsonl_ledger.open", create=True, return_value=MidRead()):
            rows, bad, err = jl.read(path, sc.validate_row, (ValueError, st.SchemaError))
        self.assertEqual(len(rows), 1)
        self.assertIn("EIO", err)
        self.manifest("aa")
        os.mkdir(sc.ledger_path(self.dir))
        with self.assertRaisesRegex(ad.Refused, "ledger unreadable"):
            self.req("T-1")
        with self.assertRaisesRegex(ad.Refused, "ledger unreadable"):
            self.rule(new={"ticket": "T-1", "track": "core", "kind": "spec", "blocks": []})
        with self.assertRaisesRegex(ad.Refused, "ledger unreadable"):
            ad.queue(NOW, self.dir)
        m = av.page_model(NOW, self.dir)
        self.assertFalse(m["ok"])
        self.assertTrue(m["why"].startswith("ledger unreadable"))
        with self.assertRaisesRegex(RuntimeError, "ledger unreadable"):
            av.admissions_block("aa", "", NOW, self.dir)

    def test_16_writers_refuse_until_the_seed_is_migrated(self):
        self.manifest("aa")
        self.seed(migrate=False)
        with self.assertRaisesRegex(ad.Refused, re.escape(sc.NOT_MIGRATED)):
            self.req("T-1")
        with self.assertRaisesRegex(ad.Refused, re.escape(sc.NOT_MIGRATED)):
            self.rule("adm-20261129-001")
        m = av.page_model(NOW, self.dir)
        self.assertEqual((m["ok"], m["why"]), (False, sc.NOT_MIGRATED))
        self.assertIn(sc.NOT_MIGRATED, ad.queue(NOW, self.dir))
        open(sc.ledger_path(self.dir) + ".pre-migrate", "w").close()
        with open(sc.ledger_path(self.dir), "rb") as fh:
            before = fh.read()
        with self.assertRaisesRegex(ad.Refused, "already exists; it is never overwritten"):
            ad.migrate_seed(NOW, True, self.dir)
        with open(sc.ledger_path(self.dir), "rb") as fh:
            self.assertEqual(fh.read(), before)
        os.remove(sc.ledger_path(self.dir) + ".pre-migrate")
        ad.migrate_seed(NOW, True, self.dir)
        self.assertIn("id ", " ".join(self.req("T-1")))

    def test_20_standing_rulings_by_rank_survive_the_week_rollover(self):
        self.seed()
        w48, w49 = dt.datetime(2026, 11, 29, 12, tzinfo=dt.timezone.utc), dt.datetime(2026, 11, 30, 12,
                                                                                    tzinfo=dt.timezone.utc)
        self.assertEqual(len(av.page_model(w48, self.dir)["decided_week"]), 4)
        self.assertEqual(ad.rulings(w49, programs=self.dir)[0], "standing rulings (4): NOW 1, NEXT 1, PARKED 1, BURN 1")
        m = av.page_model(w49, self.dir)
        self.assertEqual({k: len(v) for k, v in m["standing"].items()}, {"NOW": 1, "NEXT": 1, "PARKED": 1, "BURN": 1})
        self.assertEqual(m["decided_week"], [])
        self.assertEqual({i["id"] for i in m["pool"]}, {"adm-20261129-002", "adm-20261129-004"})
        self.assertNotIn("parked", m)
        self.assertEqual(ad.queue(w49, self.dir), ["queue (0):", "- empty"])


class Block(Base):
    def test_13_admissions_block_caps_own_by_program_or_bound_ticket_and_overseer_queue_uncut(self):
        self.manifest("aa", bindings=[{"ticket": "T-B"}])
        self.manifest("bb")
        bound = self.rule(new={"ticket": "T-B", "track": "core", "kind": "build", "blocks": []})[0].split()[0]
        for i in range(10):
            self.decide("admit", aid_of(self.req(f"T-{i}")))
        other = aid_of(self.req("T-X", program="bb"))
        text = av.admissions_block("aa", "", NOW, self.dir)
        self.assertIn("Decided this week (11):", text)
        self.assertIn("- +3 more: admit.py mine --program aa", text)
        self.assertEqual(sum(1 for ln in text.splitlines() if re.match(r"^- adm-\S+ spec T-\d ", ln)), 7)
        self.assertIn(bound, text)  # the binding's ticket counts as the program's own
        self.assertNotIn(other, text)
        self.assertIn("This week's NOW: none (no week file", text)
        self.assertIn("request --program aa", text)
        pend = [aid_of(self.req(f"T-Q{i}", program="bb")) for i in range(12)]
        for i in range(12):  # the pool overflows its top 10; the queue never cuts
            self.decide("park", aid_of(self.req(f"T-P{i}", program="bb")))
        ov = av.admissions_block("overseer", OVS, NOW, self.dir)
        self.assertIn("Queue (13), decide all in one batched turn:", ov)
        for a in pend + [other]:
            self.assertIn(a, ov)
        self.assertIn("Pool (12), read before deciding:", ov)
        self.assertEqual(sum(1 for ln in ov.splitlines() if re.match(r"^- adm-\S+ spec T-P\d+ core \[PARKED\] ", ln)), 10)
        self.assertEqual(re.findall(r"more: .*", ov), ["more: admit.py pool --all"])

    def test_22_block_prints_fixed_lines_and_reports_over_budget_instead_of_cutting(self):
        self.manifest("aa")
        ids = [aid_of(self.req(f"T-{i}", what="x" * 200)) for i in range(60)]
        text = av.admissions_block("overseer", OVS, NOW, self.dir)
        lines = text.splitlines()
        rx = re.compile(r"^- (adm-\d{8}-[0-9a-f]{6}) spec T-\d+ core 0m \[pending\] — (x{77}\.\.\.)$")
        hits = [rx.match(ln) for ln in lines if ln.startswith("- adm-")]
        self.assertEqual(len(hits), 60)
        self.assertTrue(all(hits))
        self.assertEqual({h.group(1) for h in hits}, set(ids))
        self.assertTrue(lines[-1].startswith("over budget: "))
        self.assertGreater(int(lines[-1].split(": ")[1]), sc.BLOCK_BUDGET)
        self.manifest("bb")
        self.assertNotIn("over budget", av.admissions_block("bb", "", NOW, self.dir))


class Index(Base):
    def test_14_build_index_carries_overseer_and_a_problem_row_on_failure(self):
        x = si.build_index(NOW, {}, self.dir)
        self.assertTrue(x["overseer"]["ok"])
        self.assertFalse([p for p in x["problems"] if p["source"] == "Overseer"])
        with unittest.mock.patch.object(av, "page_model", side_effect=RuntimeError("boom")):
            x = si.build_index(NOW, {}, self.dir)
        self.assertEqual(x["overseer"], {"ok": False, "why": "RuntimeError: boom"})
        self.assertEqual([p["detail"] for p in x["problems"] if p["source"] == "Overseer"],
                         ["unknown: RuntimeError: boom"])
        self.seed(migrate=False)
        x = si.build_index(NOW, {}, self.dir)
        self.assertEqual((x["overseer"]["ok"], x["overseer"]["why"]), (False, sc.NOT_MIGRATED))
        self.assertTrue([p for p in x["problems"] if p["source"] == "Overseer"])

    def test_21_index_written_under_the_lock_carries_the_ledger_row_count(self):
        import render_state
        self.manifest("aa")
        lock = sc.ledger_path(self.dir) + ".lock"
        held, real = [], render_state.write_index

        def spy(path, now):
            held.append(lock in jl.Lock._held)
            return real(path, now, pool_source=lambda _: [])
        with unittest.mock.patch.object(st, "PROGRAMS", self.dir), \
                unittest.mock.patch.object(render_state, "write_index", side_effect=spy):
            out = self.req("T-1")
            out2 = self.decide("park", aid_of(out))
        page = os.path.join(self.dir, "index.state.html")
        self.assertEqual(out[-1], "index: " + page)
        self.assertEqual(out2[-1], "index: " + page)
        self.assertEqual(held, [True, True])
        with open(page, encoding="utf-8") as fh:
            html = fh.read()
        m = re.search(r'<script id="state-payload" type="application/json">(.*?)</script>', html, re.S)
        data = json.loads(m.group(1))
        self.assertEqual(data["overseer"]["ledger_rows"], 2)
        self.assertEqual([i["id"] for i in data["overseer"]["pool"]], [aid_of(out)])
        self.assertNotIn("parked", data["overseer"])
        self.assertTrue(ad.write_index(NOW, self.dir).startswith("index: not written: programs dir is not the store's"))


S1, S2 = "local_5e551001", "local_5e551002"


class Gate(Base):
    """The spec-review gate's read (spec 2026-11-30-spec-review-admission-check.md §3, §4, §6, §7)."""

    def ready(self):
        self.manifest("overseer", live=False)
        open(sc.ledger_path(self.dir), "a").close()

    def gate(self, ticket="T-9", session=S1, now=NOW):
        return ad.gate_view(now, session, ticket, "core", "review", "spec review: x", "why", "cut", 3,
                            programs=self.dir, rows=self.rows)

    def census(self, ticket, verdict="park", **kw):
        if verdict == "park":
            kw.setdefault("revisit_when", "later")
            kw.setdefault("rank", "PARKED")
        out = self.rule(verdict=verdict, new={"ticket": ticket, "track": "core", "kind": "census", "blocks": []}, **kw)
        return out[0].split()[0]

    def review_req(self, ticket, session=S1):
        return aid_of(ad.request(NOW, session, ticket, "core", "review", "w", "why", "cut", 2, programs=self.dir,
                                 rows=self.rows))

    def ledger_bytes(self):
        p = sc.ledger_path(self.dir)
        if os.path.isdir(p):
            return "dir"
        with open(p, "rb") as fh:
            return fh.read()

    def test_23_gate_view_resolves_review_id_then_standing_ruling_then_none(self):
        self.ready()
        v = self.gate("T-1")
        self.assertEqual((v["state"], v["filed"], v["rule"], v["subject_kind"]), ("pending", "new", "id", "review"))
        cid = self.census("T-2", verdict="admit", rank="NOW")
        v = self.gate("T-2")
        self.assertEqual((v["id"], v["rule"], v["state"], v["verdict"], v["decided_by"]),
                         (cid, "standing", "ruled", "admit", "founder"))
        rid = self.review_req("T-2", session=S2)
        self.decide("park", rid, reason="not now", revisit_when="next week")
        v = self.gate("T-2")
        self.assertEqual((v["id"], v["rule"], v["state"], v["revisit_when"]), (rid, "id", "parked", "next week"))
        pid = self.census("T-3")
        wid = self.review_req("T-3")
        ad.withdraw(NOW, S1, wid, "dropped", programs=self.dir, rows=self.rows)
        v = self.gate("T-3")
        self.assertEqual((v["id"], v["rule"], v["state"], v["verdict"], v["rank"]), (pid, "standing", "ruled", "park", "PARKED"))

    def test_24_gate_view_reads_a_spec_verdict_for_a_review_and_ignores_a_build_verdict(self):
        self.ready()
        sid = aid_of(self.req("T-4", kind="spec", program=None, session=S2))
        self.decide("admit", sid)
        self.rule(new={"ticket": "T-4", "track": "core", "kind": "build", "blocks": []})
        v = self.gate("T-4")
        self.assertEqual((v["id"], v["state"], v["filed"], v["subject_kind"]), (sid, "admitted", None, "spec"))

    def test_gate_prefers_newer_ruling_across_review_and_named_spec_ids(self):
        self.ready()
        review = self.review_req("T-4")
        self.decide("admit", review, ceiling={"review_tier": "standard", "lanes_max": 8})
        later = NOW + dt.timedelta(minutes=1)
        rereview = aid_of(self.req("T-4", program=None, session=S1, now=later, what="Critical re-review"))
        ceiling = {"review_tier": "critical", "lanes_max": 20}
        self.decide("amend", rereview, now=later, ceiling=ceiling)
        latest = later + dt.timedelta(minutes=1)
        writing = aid_of(self.req("T-4", program=None, session=S1, now=latest, what="Write the next spec"))
        self.decide("admit", writing, now=latest, ceiling={"lanes_max": 2})

        v = self.gate("T-4", now=latest)
        self.assertEqual((v["id"], v["state"], v["ceiling"]), (rereview, "amended", ceiling))

    def test_gate_cli_keeps_open_review_ids_scoped_to_their_ticket(self):
        self.ready()
        first = self.review_req("T-4")
        second = aid_of(self.req("T-5", kind="review", program=None, session=S1,
                                 now=NOW + dt.timedelta(minutes=1)))
        for ticket, expected in (("T-4", first), ("T-5", second)):
            with self.subTest(ticket=ticket):
                result = subprocess.run(
                    [sys.executable, os.path.join(HERE, "admit.py"), "gate", "--json",
                     "--session", S1, "--ticket", ticket, "--kind", "review",
                     "--what", "review", "--why-now", "why", "--smallest-cut", "cut", "--est-lanes", "2"],
                    env=dict(os.environ, WORK_STATE_PROGRAMS=self.dir), capture_output=True, text=True, timeout=60,
                )
                self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
                self.assertEqual(json.loads(result.stdout)["id"], expected)

    def test_25_decide_refuses_a_requester_session_and_an_empty_session(self):
        self.ready()
        aid = self.review_req("T-5", session=S1)
        for session in (S1, ""):
            with self.subTest(session=session), self.assertRaisesRegex(ad.Refused, f"a requester of {aid} cannot decide it"):
                ad.decide(NOW, session, "admit", "overseer", aid, "r", programs=self.dir, rows=self.rows)
        self.assertEqual(sc.state(self.led().ids[aid], NOW), "pending")
        self.decide("admit", aid)
        self.assertEqual(sc.state(self.led().ids[aid], NOW), "admitted")

    def test_26_gate_writes_nothing_on_an_answer_or_a_refusal_and_names_each_source_outcome(self):
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty)
        v = ad.gate_view(NOW, S1, "T-6", "core", "review", "w", "y", "c", 1, programs=empty, rows={})
        self.assertEqual((v["source"], v["state"]), ("no_overseer", "none"))
        self.assertEqual(os.listdir(empty), [])
        self.manifest("overseer", live=False)
        with self.assertRaises(ad.GateRefused) as cm:
            self.gate("T-6")
        self.assertEqual((cm.exception.source, str(cm.exception)),
                         ("ledger_missing", "ledger missing while the overseer program exists"))
        self.assertFalse(os.path.exists(sc.ledger_path(self.dir)))
        open(sc.ledger_path(self.dir), "a").close()
        v = self.gate("T-6")
        self.assertEqual((v["source"], v["filed"], v["ledger_rows"]), ("ok", "new", 1))
        aid = v["id"]
        before = self.ledger_bytes()
        self.assertEqual((self.gate("T-6")["filed"], self.ledger_bytes()), (None, before))
        self.decide("admit", aid)
        before = self.ledger_bytes()
        v = self.gate("T-6", session=S2)
        self.assertEqual((v["state"], self.ledger_bytes()), ("admitted", before))
        def malformed():
            with open(sc.ledger_path(self.dir), "a") as fh:
                fh.write("not json\n")
        cases = {"no_identity": lambda: None, "malformed_rows": malformed,
                 "not_migrated": lambda: shutil.copyfile(SEED, sc.ledger_path(self.dir)),
                 "ledger_unreadable": lambda: (os.remove(sc.ledger_path(self.dir)), os.mkdir(sc.ledger_path(self.dir)))}
        for source, setup in cases.items():
            with self.subTest(source=source):
                setup()
                before = self.ledger_bytes()
                with self.assertRaises(ad.GateRefused) as cm:
                    self.gate("T-7", session="" if source == "no_identity" else S1)
                self.assertEqual(cm.exception.source, source)
                self.assertEqual(self.ledger_bytes(), before)
        env = dict(os.environ, WORK_STATE_PROGRAMS=self.dir)
        args = [sys.executable, os.path.join(HERE, "admit.py"), "gate", "--json", "--session", S1, "--ticket", "T-7",
                "--what", "w", "--why-now", "y", "--smallest-cut", "c", "--est-lanes", "1"]
        p = subprocess.run(args, capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(p.returncode, 1)
        out = json.loads(p.stdout)
        self.assertEqual((out["ok"], out["source"]), (False, "ledger_unreadable"))
        self.assertTrue(out["output"][0].startswith("refused: ledger unreadable: "))
        p = subprocess.run(args, capture_output=True, text=True, env=dict(env, WORK_STATE_PROGRAMS=empty), timeout=60)
        self.assertEqual((p.returncode, json.loads(p.stdout)["source"], json.loads(p.stdout)["ok"]), (0, "no_overseer", True))

    def test_27_gate_files_once_when_a_verdict_lands_first_and_joins_a_second_requester(self):
        self.ready()
        a = self.gate("T-8")["id"]
        self.decide("admit", a)
        v = self.gate("T-8", session=S2)
        self.assertEqual((v["id"], v["state"], v["filed"]), (a, "admitted", None))
        self.assertEqual([x for x, rs in self.led().ids.items() if sc.subject(rs)["ticket"] == "T-8"], [a])
        b = self.gate("T-9")["id"]
        v = self.gate("T-9", session=S2)
        self.assertEqual((v["id"], v["state"], v["filed"], v["requester"]), (b, "pending", "joined", True))
        self.assertEqual(sc.requesters(self.led().ids[b]), [(None, S1), (None, S2)])
        self.assertIsNone(self.gate("T-9", session=S2)["filed"])
        with self.assertRaisesRegex(ad.Refused, "cannot decide it"):
            ad.decide(NOW, S2, "admit", "overseer", b, "r", programs=self.dir, rows=self.rows)
        self.assertEqual(len([x for x, rs in self.led().ids.items() if sc.subject(rs)["ticket"] == "T-9"]), 1)
        out = self.decide("admit", b)
        self.assertEqual(len([ln for ln in out if ln.startswith("ledger-only: local_5e5510")]), 2)

    def test_28_expired_ceiling_reads_as_none(self):
        self.ready()
        old = self.gate("T-10")["id"]
        self.decide("admit", old, ceiling={"expires": "2026-11-24"})
        v = self.gate("T-10")
        self.assertEqual((v["state"], v["filed"]), ("pending", "new"))
        self.assertNotEqual(v["id"], old)
        again = self.gate("T-10")
        self.assertEqual((again["id"], again["state"], again["filed"]), (v["id"], "pending", None))
        self.assertEqual(sc.state(self.led().ids[old], NOW), "admitted")
        today = self.gate("T-11")["id"]
        self.decide("amend", today, ceiling={"expires": "2026-11-25", "lanes_max": 3})
        v = self.gate("T-11")
        self.assertEqual((v["id"], v["state"], v["ceiling"]), (today, "amended", {"expires": "2026-11-25", "lanes_max": 3}))


if __name__ == "__main__":
    unittest.main()
