#!/usr/bin/env python3
"""The narrow reads give what a full parse of the desktop store gives, and parse only the files they need.
Run: python3 -I test_narrow_store_load.py"""
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import list_sessions  # noqa: E402
import program_family as pf  # noqa: E402
import role_brief  # noqa: E402
import state_view  # noqa: E402
from hygiene_candidates import load_family  # noqa: E402

NOW_MS = 1_790_000_000_000
HOUR = 3_600_000


def write_store(store, rng, n=25):
    names = [f"local_{i:08x}-0000" for i in range(n)]
    for i, sid in enumerate(names):
        folder = os.path.join(store, rng.choice(["a1", "a2"]), "org")
        os.makedirs(folder, exist_ok=True)
        doc = {"sessionId": sid, "cliSessionId": f"cli-{i}", "isArchived": rng.random() < .5,
               "title": rng.choice(["[Manager] A", "[Manager] B: two", "TKT-1 fix", "Plain"]),
               "lastActivityAt": NOW_MS - rng.randrange(100) * HOUR - i * 1000, "cwd": f"/w{i}",
               "postTurnSummary": {"status_category": "blocked", "needs_action": f"act {i}"},
               "interruptedAwaitingPerson": rng.random() < .5,
               "prs": [{"prNumber": k, "state": "OPEN", "autoFix": True} for k in range(rng.randrange(4))]}
        if i and rng.random() < .7:
            doc["spawnedFrom"] = {"sessionId": rng.choice(names[:i])}
        if rng.random() < .1:
            del doc["lastActivityAt"]
        with open(os.path.join(folder, sid + ".json"), "w") as fh:
            json.dump(doc, fh)


class NarrowReads(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store, self.index = os.path.join(tmp.name, "store"), os.path.join(tmp.name, "index.json")
        self.out = tmp.name
        for name, value in (("STORE", self.store), ("INDEX", self.index)):
            patch = mock.patch.object(pf, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def parsed(self, call):
        """-> (the call's result, how many store files it parsed)."""
        with mock.patch.object(json, "load", wraps=json.load) as load:
            result = call()
        return result, sum(1 for c in load.call_args_list if c.args[0].name.startswith(self.store))

    def test_the_writer_is_found_without_parsing_a_record(self):
        write_store(self.store, random.Random(1))
        pf.session_index()
        want = state_view.resolve_writer("cli-7", pf.load_store()[0])
        self.assertEqual(self.parsed(lambda: state_view.resolve_writer("cli-7", pf.session_index(write=False))), (want, 0))
        self.assertEqual(self.parsed(lambda: role_brief.own_ids("cli-7")), ({"cli-7", want[0]}, 0))

    def test_a_session_newer_than_the_index_is_found_by_parsing_only_its_file(self):
        write_store(self.store, random.Random(2))
        pf.session_index()
        with open(os.path.join(self.store, "a1", "org", "local_new.json"), "w") as fh:
            json.dump({"sessionId": "local_new", "cliSessionId": "cli-new"}, fh)
        self.assertEqual(self.parsed(lambda: role_brief.own_ids("cli-new")), ({"cli-new", "local_new"}, 1))

    def test_live_rows_candidates_and_families_match_a_full_parse(self):
        for seed in range(30):
            with self.subTest(seed=seed), tempfile.TemporaryDirectory() as store:
                write_store(store, random.Random(seed))
                full, light = pf.load_store(store)[0], pf.session_index(store, write=False)
                rows = list_sessions.load_all(store)
                self.assertEqual(list_sessions.load_live(store), [r for r in rows if not r["archived"]])
                self.assertEqual(list_sessions.newest_account(store),
                                 max(rows, key=lambda r: r["lastActivityAt"])["account"])
                since = NOW_MS - 50 * HOUR
                self.assertEqual(pf.program_candidates(light, since, {}), pf.program_candidates(full, since, {}))
                self.assertEqual(pf.families(light, []), pf.families(full, []))

    def test_files_that_are_not_session_records_are_skipped_beside_a_real_manager(self):
        folder = os.path.join(self.store, "a1", "org")
        os.makedirs(folder)
        manager = {"sessionId": "local_m", "cliSessionId": "cli-m", "title": "[Manager] A", "lastActivityAt": NOW_MS}
        for i, doc in enumerate([manager, None, [], 5, "x", {"prs": 5}, {"title": 5}, {"spawnedFrom": "x"}, {"sessionId": []}]):
            with open(os.path.join(folder, f"local_{i}.json"), "w") as fh:
                json.dump(doc, fh)
        self.assertEqual(list(pf.session_index()), ["local_m"])
        self.assertEqual(role_brief.own_ids("cli-m"), {"cli-m", "local_m"})
        self.assertEqual([r["sessionId"] for r in list_sessions.load_live(self.store)], ["local_m"])
        self.assertEqual([r["sessionId"] for r in load_family("local_m", self.store)], ["local_m"])
        self.assertEqual(len(pf.load_store()[1]), 8)  # each one is reported unreadable

    def test_a_wrong_shaped_index_is_rebuilt(self):
        write_store(self.store, random.Random(4))
        want = pf.session_index(write=False)
        for bad in (None, [], 5, {"version": pf.INDEX_VERSION, "files": 5}, {"version": pf.INDEX_VERSION, "files": {"f": 5}},
                    {"version": pf.INDEX_VERSION, "files": {f: {"key": 1, "row": None} for f in pf.index_files(write=False)}}):
            with self.subTest(bad=str(bad)[:60]):
                with open(self.index, "w") as fh:
                    json.dump(bad, fh)
                self.assertEqual(pf.session_index(write=None), want)
                self.assertEqual(self.parsed(lambda: pf.session_index(write=False)), (want, 0))

    def test_write_none_saves_only_when_no_index_was_usable(self):
        write_store(self.store, random.Random(5))
        pf.index_files(write=None)
        with open(self.index) as fh:
            first = fh.read()
        with open(os.path.join(self.store, "a1", "org", "local_new.json"), "w") as fh:
            json.dump({"cliSessionId": "cli-new"}, fh)
        self.assertEqual(len(pf.index_files(write=None)), 26)
        with open(self.index) as fh:
            self.assertEqual(fh.read(), first)

    def test_child_ledger_keeps_the_fields_the_index_lacks(self):
        write_store(self.store, random.Random(3))
        led = os.path.join(self.out, "led")
        env = dict(os.environ, S2C_STORE=self.store, S2C_SESSION_INDEX=self.index, S2C_CLAUDE_HOME=self.out)
        subprocess.run([sys.executable, "-I", os.path.join(HERE, "child_ledger.py"), "--account", "all", "--since",
                        "2020-01-01T00:00", "--out", led], env=env, check=True, capture_output=True)
        children = []
        for name in os.listdir(led):
            with open(os.path.join(led, name)) as fh:
                children += json.load(fh)["children"]
        want = {s: (r["postTurnSummary"]["needs_action"], r["interruptedAwaitingPerson"])
                for s, r in pf.load_store()[0].items() if not pf.is_manager(r) and r.get("lastActivityAt")}
        self.assertEqual({c["sessionId"]: (c["needsAction"], c["awaitingPerson"]) for c in children}, want)
        self.assertFalse(os.path.exists(self.index))  # a report never writes the shared index


if __name__ == "__main__":
    unittest.main()
