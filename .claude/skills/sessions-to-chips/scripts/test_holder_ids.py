#!/usr/bin/env python3
"""A manifest's holder field resolves only the HOLDER's ids, never a session named in provenance
prose. One case per shape live manifests carry, through every reader: load_manifests / manifest_for,
role_brief.holder_live and coordinate.World.resolve."""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import coordinate  # noqa: E402
import program_family as pf  # noqa: E402
import role_brief as rb  # noqa: E402

CLI = "c1100001-0000-4000-8000-0000000000a1"
LOCAL = "10ca0002-0000-4000-8000-0000000000b2"
LIVE = f"cli {CLI} (started by overseer local_{LOCAL})"

# (stored value, the holder's ids, ids the value mentions that are NOT the holder's)
SHAPES = (
    (CLI, {CLI}, ()),
    (f"local_{LOCAL} (cli {CLI})", {LOCAL, CLI}, ()),
    (f"local_{LOCAL}", {LOCAL}, ()),
    (f"local_{LOCAL} (child calm-heron-465000)", {LOCAL}, ("465000aa",)),
    ("local_5a0003 (this account, started by local_b0b00004)", {"5a0003"}, ("b0b00004-0000",)),
    (f"brave-otter-e00e17 (local session; CLAUDE_SESSION_ID {CLI})", {CLI}, ("e00e17aa",)),
    (LIVE, {CLI}, (LOCAL,)),
    ("e0000806", {"e0000806"}, ()),
    ("codex-tkt1489-orchestrator", set(), ("tkt1489",)),
    ("local_(this session, account B)", set(), ()),
    (f"handed over by local_{LOCAL}", set(), (LOCAL,)),
    (f"local_5a0003 (started by local_b0b00004 (cli {CLI}))", {"5a0003"}, (CLI,)),
    (None, set(), ()),
)


def manifests_of(*values):
    with tempfile.TemporaryDirectory(prefix="holder-ids-") as d:
        for n, value in enumerate(values):
            with open(os.path.join(d, f"p{n}.json"), "w") as fh:
                json.dump({"program": f"p{n}", "manager_session": value}, fh)
        return pf.load_manifests(d)


class LoadManifests(unittest.TestCase):
    def test_provenance_prose_never_resolves_the_overseer(self):
        ms = manifests_of(LIVE)
        self.assertIsNone(pf.manifest_for({LOCAL}, ms))
        self.assertEqual(pf.manifest_for({CLI}, ms)["slug"], "p0")

    def test_every_shape_resolves_its_holder_and_nobody_else(self):
        for value, holder, others in SHAPES:
            with self.subTest(value=value):
                ms = manifests_of(value)
                self.assertEqual(ms[0]["ids"], holder)
                for i in holder:
                    full = i if len(i) == 36 else i + "00-full-id"
                    self.assertIsNotNone(pf.manifest_for({full}, ms))
                for i in others:
                    self.assertIsNone(pf.manifest_for({i}, ms))

    def test_both_fields_are_read(self):
        with tempfile.TemporaryDirectory(prefix="holder-ids-") as d:
            with open(os.path.join(d, "p.json"), "w") as fh:
                json.dump({"program": "p", "manager_session": CLI,
                           "orchestrator_session": "local_5a0003 (started by local_b0b00004)"}, fh)
            self.assertEqual(pf.load_manifests(d)[0]["ids"], {CLI, "5a0003"})


class OtherReaders(unittest.TestCase):
    NOW = dt.datetime(2026, 12, 8, 12, tzinfo=dt.timezone.utc)

    def setUp(self):
        self.rows = {sid: {"sessionId": sid, "cliSessionId": cli, "title": "[Manager] x",
                           "lastActivityAt": "2026-12-08T11:50:00Z"}
                     for sid, cli in (("local_0aaa0000-1", CLI), (f"local_{LOCAL}", "c1100003-overseer"))}

    def resolve(self, value):
        return coordinate.World.resolve(type("W", (), {"index": self.rows})(), value)[0]

    def test_a_cli_prefixed_holder_is_live_and_is_not_the_overseer(self):
        self.assertTrue(rb.holder_live(LIVE, {f"local_{LOCAL}"}, self.NOW, self.rows))
        self.assertFalse(rb.holder_live(LIVE, {CLI}, self.NOW, self.rows))
        self.assertEqual(self.resolve(LIVE), "local_0aaa0000-1")

    def test_a_provenance_id_is_never_a_message_target(self):
        self.assertIsNone(self.resolve(f"codex-run (started by local_{LOCAL})"))

    def test_the_worktree_shape_is_live_and_addressable(self):
        value = f"brave-otter-e00e17 (local session; CLAUDE_SESSION_ID {CLI})"
        self.assertTrue(rb.holder_live(value, (), self.NOW, self.rows))
        self.assertEqual(self.resolve(value), "local_0aaa0000-1")


if __name__ == "__main__":
    unittest.main()
