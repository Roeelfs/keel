#!/usr/bin/env python3
"""scope_steward.py against temporary manifests, ledgers and real git repos. No network."""
import contextlib
import datetime as dt
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import scope_steward as ss  # noqa: E402

NOW = dt.datetime(2026, 12, 14, 12, tzinfo=dt.timezone.utc)


def git(cwd, *args):
    subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                   capture_output=True)


def binding(ticket, carrier="lane", **kw):
    at = "2026-12-10T00:00:00Z"
    return {"ticket": ticket, "carriers": [{"type": carrier, "id": at if carrier == "founder" else ticket,
                                           "bound_at": at}], "bound_at": at, "bake": "required", **kw}


def entry(status="red", **kw):
    return {"id": "install", "program": "Demo", "status": status, "ticket": "T-ACC", "last_green": None, **kw}


def request(aid, ticket, ts="2026-12-12T00:00:00Z", **kw):
    return {"verb": "request", "id": aid, "ts": ts, "session": "s1", "program": "demo", "ticket": ticket,
            "track": "core", "blocks": [], "kind": "spec", "what": "w", "why_now": "n", "smallest_cut": "c",
            "est_lanes": 1, "deadline": "2026-12-20T00:00:00Z", **kw}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.programs, self.repo = os.path.join(self.tmp, "programs"), os.path.join(self.tmp, "repo")
        os.makedirs(self.programs)
        os.makedirs(self.repo)
        env = mock.patch.dict(os.environ, {"WORK_STATE_PROGRAMS": self.programs})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(ss.ENV, None)
        self.write(self.repo, "AGENTS.md", "# Repo\n\n- **Acceptance registry:** `acceptance/registry.json`\n")
        self.manifest([])
        self.registry([entry()])

    def write(self, *parts):
        path = os.path.join(*parts[:-1])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(parts[-1])
        return path

    def manifest(self, bindings, slug="demo", **kw):
        m = {"program": slug, "bindings": bindings, "repos": [{"path": self.repo}], "map": {"issue": "T-MAP"}, **kw}
        self.write(self.programs, f"{slug}.json", json.dumps(m))

    def registry(self, entries):
        return self.write(self.repo, "acceptance/registry.json", json.dumps({"entries": entries}))

    def rows(self, *rows, name="admissions.jsonl"):
        self.write(self.programs, name, "".join(json.dumps(r) + "\n" for r in rows))

    def run_ss(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = ss.main(["--program", "demo", *args], now=NOW)
        return rc, buf.getvalue()


class Wip(Base):
    def test_red_with_two_features_is_a_violation(self):
        self.manifest([binding("T-1"), binding("T-2", "session")])
        rc, out = self.run_ss()
        self.assertEqual(rc, 1, out)
        self.assertIn("VIOLATION wip: acceptance install is red with 2 features in flight (limit 1): T-1, T-2", out)

    def test_red_with_one_feature_passes_and_map_scenario_and_founder_holds_do_not_count(self):
        self.manifest([binding("T-1"), binding("T-MAP"), binding("T-ACC"), binding("T-3", "founder")])
        self.assertEqual(self.run_ss()[0], 0)

    def test_green_with_two_features_passes(self):
        self.manifest([binding("T-1"), binding("T-2")])
        self.registry([entry("green")])
        self.assertEqual(self.run_ss()[0], 0)

    def test_a_folded_programs_work_counts(self):
        self.manifest([binding("T-1")])
        self.manifest([binding("T-2")], slug="old", absorbed_by="demo")
        rc, out = self.run_ss()
        self.assertEqual(rc, 1, out)
        self.assertIn("T-1, T-2", out)

    def test_an_entry_is_owned_by_its_map_when_the_program_name_differs(self):
        self.manifest([binding("T-1"), binding("T-2")])
        self.registry([entry(program="Display Name", map="T-MAP")])
        self.assertEqual(self.run_ss()[0], 1)

    def test_parking_identifies_a_worker_bound_scenario_ticket(self):
        active = binding("T-ACC")
        second_worker = {**active["carriers"][0], "id": "signup-worker-2"}
        active = {**active, "carriers": [*active["carriers"], second_worker]}
        self.manifest([active, binding("T-SUPPORT")])
        self.manifest([binding("T-BOUND", "founder")], slug="old", absorbed_by="demo",
                      map={"issue": "T-OLD-MAP"})
        self.registry([entry(map="T-MAP"),
                       entry("green", id="next", ticket="T-NEXT", program="old",
                             unblocks=["T-READY", "T-BOUND", "T-MAP", "T-OLD-MAP"]),
                       entry("green", id="unrelated", ticket="T-OTHER", program="other")])
        rc, out = self.run_ss()
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.splitlines()[0], "scope: OK demo: acceptance red (install), 1 in flight")
        self.assertEqual(ss.parking_candidates("demo", self.programs), {"T-NEXT", "T-READY"})

    def test_parking_refuses_zero_or_multiple_active_scenarios(self):
        self.registry([entry(), entry("green", id="next", ticket="T-NEXT", unblocks=["T-READY"])])
        for tickets in (["T-SUPPORT"], ["T-ACC", "T-NEXT"], ["T-ACC", "T-READY"]):
            with self.subTest(tickets=tickets):
                self.manifest([binding(ticket) for ticket in tickets])
                with self.assertRaises(ss.CannotCheck):
                    ss.parking_candidates("demo", self.programs)

    def test_parking_uses_folded_workers_and_refuses_folded_carriers(self):
        self.manifest([binding("T-1")], slug="old", absorbed_by="demo")
        self.registry([entry(unblocks=["T-1"]), entry("green", id="next", ticket="T-2")])
        self.assertEqual(ss.parking_candidates("demo", self.programs), {"T-2"})
        self.manifest([binding("T-1"), binding("T-2", "founder")], slug="old", absorbed_by="demo")
        self.assertEqual(ss.parking_candidates("demo", self.programs), set())
        self.write(self.programs, "old.json", "{")
        with self.assertRaises(ss.CannotCheck):
            ss.parking_candidates("demo", self.programs)

    def test_a_json_file_that_is_no_manifest_is_skipped(self):
        self.manifest([binding("T-1")])
        self.registry([entry(unblocks=["T-1"]), entry("green", id="next", ticket="T-2")])
        before = self.run_ss()
        self.assertEqual(before[0], 0, before[1])
        self.write(self.programs, "demo-terminal-lanes.json", "[]")
        self.write(self.programs, "notes.json", '{"title": "no program"}')
        self.assertEqual(self.run_ss(), before)
        self.assertEqual(ss.parking_candidates("demo", self.programs), {"T-2"})

    def test_what_only_a_hold_must_prove_leaves_the_gate_alone(self):
        self.manifest([binding("T-1")])
        self.registry([entry(unblocks=["T-1"]), entry("green", id="next", ticket="T-2")])
        before = self.run_ss()
        self.assertEqual(before[0], 0, before[1])
        gone = os.path.join(self.tmp, "gone")
        old = {"program": "old", "absorbed_by": "demo"}
        for name, text in (("unmigrated", json.dumps({**old, "lanes": {}})),
                           ("bad binding", json.dumps({**old, "bindings": [{"ticket": "T-9"}]})),
                           ("missing repo", json.dumps({**old, "repos": [{"path": gone}]})),
                           ("unreadable", "{")):
            with self.subTest(name):
                self.write(self.programs, "old.json", text)
                self.assertEqual(self.run_ss(), before)
                with self.assertRaises(ss.CannotCheck):
                    ss.parking_candidates("demo", self.programs)

    def test_a_malformed_source_refuses_the_hold_instead_of_crashing(self):
        self.manifest([binding("T-1")])
        good = [entry(unblocks=["T-1"]), entry("green", id="next", ticket="T-2")]
        for old, entries in (({"map": "T-9"}, good), ({"repos": ["x"]}, good), ({"bindings": "T-9"}, good),
                             ({}, [*good, entry(id="bad", map=["T-MAP"])])):
            with self.subTest(old=old, entries=len(entries)):
                self.manifest(**{"bindings": [], "slug": "old", "absorbed_by": "demo", **old})
                self.registry(entries)
                with self.assertRaises(ss.CannotCheck):
                    ss.parking_candidates("demo", self.programs)


class Specs(Base):
    def test_a_spec_request_while_red_is_a_violation(self):
        self.rows(request("adm-20261212-aaaaaa", "T-9"))
        rc, out = self.run_ss()
        self.assertEqual(rc, 1, out)
        self.assertIn("VIOLATION spec-while-red", out)
        self.assertIn("T-9 (2026-12-12)", out)

    def test_a_spec_that_unblocks_the_red_scenario_is_allowed(self):
        self.rows(request("adm-20261212-aaaaaa", "T-9"), request("adm-20261212-bbbbbb", "T-ACC"))
        self.registry([entry(unblocks=["T-9"])])
        self.assertEqual(self.run_ss()[0], 0)
        self.registry([entry(unblocks=["T-7"])])
        rc, out = self.run_ss()
        self.assertEqual(rc, 1, out)
        self.assertIn("1 open specs", out)

    def test_only_harness_red_exempts_product_specs(self):
        self.rows(request("adm-20261212-aaaaaa", "T-9"))
        for details, expected in (({}, 1), ({"red_reason": "product"}, 1),
                                  ({"red_reason": "unknown"}, 1), ({"red_reason": "harness"}, 0)):
            with self.subTest(details=details):
                self.registry([entry(**details)])
                self.assertEqual(self.run_ss()[0], expected)
        self.registry([entry(id="ci", red_reason="harness", unblocks=["T-9"]), entry(red_reason="product")])
        self.assertEqual(self.run_ss()[0], 1)
        self.registry([entry(id="ci", red_reason="harness"), entry(red_reason="product", unblocks=["T-9"])])
        self.assertEqual(self.run_ss()[0], 0)

    def test_scope_freeze_requires_a_founder_ruling_for_the_raised_tier(self):
        self.registry([entry("green")])
        req = request("adm-20261212-aaaaaa", "T-9")
        start = {"id": req["id"], "verb": "admit", "ts": "2026-12-12T01:00:00Z", "session": "s2",
                 "decided_by": "overseer", "reason": "fixture", "ceiling": {"review_tier": "light"}}
        amend = {**start, "verb": "amend", "ts": "2026-12-12T02:00:00Z", "changes": "widen path",
                 "ceiling": {"review_tier": "standard"}}
        ruled = {**amend, "verb": "ruling", "verdict": "amend", "decided_by": "founder",
                 "quote": "Approve the standard tier", "ts": "2026-12-12T03:00:00Z"}
        self.rows(req, start)
        self.assertEqual(self.run_ss()[0], 0)
        self.rows(req, start, amend)
        rc, out = self.run_ss()
        self.assertEqual(rc, 1, out)
        self.assertIn("light -> standard", out)
        self.assertIn("ruling --id adm-20261212-aaaaaa --verdict amend --review-tier standard", out)
        for reason, expected in (("join", 0), ("absorb", 0), ("split", 1), ("unrelated", 1)):
            with self.subTest(reason=reason):
                self.rows(req, start, amend, {**ruled, "reason": reason})
                self.assertEqual(self.run_ss()[0], expected)
        self.rows(req, start, amend, {**ruled, "reason": "absorb"},
                  {**amend, "ts": "2026-12-12T04:00:00Z", "ceiling": {"review_tier": "critical"}})
        self.assertIn("standard -> critical", self.run_ss()[1])

    def test_green_other_program_and_other_kind_pass(self):
        self.rows(request("adm-20261212-aaaaaa", "T-9", program="other"),
                  request("adm-20261212-bbbbbb", "T-8", kind="build"))
        self.assertEqual(self.run_ss()[0], 0)
        self.rows(request("adm-20261212-aaaaaa", "T-9"))
        self.registry([entry("green")])
        self.assertEqual(self.run_ss()[0], 0)

    def test_killed_and_retired_specs_are_closed_but_a_retire_before_the_request_is_not(self):
        req = request("adm-20261212-aaaaaa", "T-9")
        kill = {"verb": "kill", "id": req["id"], "ts": "2026-12-12T01:00:00Z", "session": "s2",
                "decided_by": "overseer", "reason": "no"}
        ss.adm.validate_row(kill)
        self.rows(req, kill)
        self.assertEqual(self.run_ss()[0], 0)
        self.rows(req)
        for ts, want in (("2026-12-13T00:00:00Z", 0), ("2026-12-11T00:00:00Z", 1)):
            self.rows({"event": "binding-retired", "lane": "T-9", "ts": ts}, name="demo.events.jsonl")
            self.assertEqual(self.run_ss()[0], want, ts)

    def test_last_green_date_excludes_specs_started_before_it(self):
        self.rows(request("adm-20261212-aaaaaa", "T-9"))
        for day, want in (("2026-12-13", 0), ("2026-12-12", 1)):
            self.registry([entry(last_green={"date": day, "log": "x"})])
            self.assertEqual(self.run_ss()[0], want, day)

    def test_a_bound_spec_artifact_counts_without_a_request(self):
        self.manifest([binding("T-1", artifact="/wt/docs/specs/2026-12-10-x.md")])
        rc, out = self.run_ss()
        self.assertEqual(rc, 1, out)
        self.assertIn("T-1 (2026-12-10)", out)


class FailClosed(Base):
    def refused(self, needle, *args):
        rc, out = self.run_ss(*args)
        self.assertEqual(rc, 2, out)
        self.assertIn("CANNOT CHECK demo (not a pass)", out)
        self.assertIn(needle, out)

    def test_no_declared_registry(self):
        self.write(self.repo, "AGENTS.md", "# Repo\n")
        self.refused("no acceptance registry is declared")

    def test_missing_malformed_and_unknown_status(self):
        path = self.registry([entry("amber")])
        self.refused("status red|green")
        for text in ("{", "[]", '{"entries": {}}'):
            self.write(path, text)
            self.refused("acceptance registry")
        os.remove(path)
        self.refused("declared acceptance registry is missing")
        self.refused("unreadable", "--registry", os.path.join(self.tmp, "none.json"))

    def test_missing_manifest(self):
        os.remove(os.path.join(self.programs, "demo.json"))
        self.refused("program manifest unreadable")

    def test_no_entry_is_a_pass_only_with_nothing_in_flight(self):
        self.registry([entry(program="other")])
        self.assertEqual(self.run_ss()[0], 0)
        self.manifest([binding("T-1")])
        self.refused("no entry in the acceptance registry")


class Source(Base):
    def test_env_path_overrides_agents_md(self):
        self.manifest([binding("T-1"), binding("T-2")])
        green = self.write(self.tmp, "green.json", json.dumps({"entries": [entry("green")]}))
        with mock.patch.dict(os.environ, {ss.ENV: green}):
            self.assertEqual(self.run_ss()[0], 0)
        self.assertEqual(self.run_ss()[0], 1)

    def test_the_origin_default_branch_beats_a_local_edit(self):
        self.manifest([binding("T-1"), binding("T-2")])
        origin = os.path.join(self.tmp, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "init")
        git(self.repo, "remote", "add", "origin", origin)
        git(self.repo, "push", "-q", "-u", "origin", "main")
        git(self.repo, "remote", "set-head", "origin", "main")
        self.registry([entry("green")])  # uncommitted
        rc, out = self.run_ss()
        self.assertEqual(rc, 1, out)
        self.assertIn("origin/main:acceptance/registry.json", out)


class Wired(unittest.TestCase):
    def test_the_wake_steps_and_the_contract_name_the_check(self):
        for name in ("role.md", "manager-contract.md"):
            with open(os.path.join(HERE, "..", "references", name), encoding="utf-8") as fh:
                self.assertIn("scope_steward.py --program <slug>", fh.read(), name)


if __name__ == "__main__":
    unittest.main()
