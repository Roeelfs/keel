#!/usr/bin/env python3
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "build_readiness.py"
sys.path.insert(0, str(SCRIPT.parent))
import build_readiness as br  # noqa: E402

READY = """\
# Install flow

## Scope
1. the claim ref

## Build readiness
Acceptance: `pytest tests/e2e/test_install.py::test_done` on the test org
Last run: 2026-12-14 fail — first refusal: src/install.py:88 claim ref missing
Order: the end-to-end path (walking skeleton) is built first, then hardening

### Gate walk
| Site | Guard | Status |
|---|---|---|
| src/install.py:88 | claim ref present | fail: scope 1 |
| src/grant.py:12 | grant approved | pass |

### Lifetimes
| Lifetime A | Value A | Lifetime B | Value B | Status |
|---|---|---|---|---|
| invite token | 7d | claim ref | 24h | ok |

### Environment
| Need | Status |
|---|---|
| INSTALL_FLAG on the test org | present |

## Out of scope
- nothing
"""


SHIPS = """\
## Ships
| Ship | Scope items | Files and contracts | blockedBy | Dependency |
|---|---|---|---|---|
| 1 schema | 1 | `db/a.sql` | - | none |
| 2 caller | 2 | `src/b.py` | 1 schema | contract |
| 3 polish | 3 | `src/c.py` | - | none |

"""
SCOPED = (READY.replace("| Site | Guard | Status |\n|---|---|---|", "| Site | Guard | Ship | Status |\n|---|---|---|---|")
          .replace("| claim ref present | fail: scope 1 |", "| claim ref present | 1 schema | fail: 1 schema |")
          .replace("| grant approved | pass |", "| grant approved | 2 caller | unknown |")
          .replace("| Need | Status |\n|---|---|", "| Need | Ship | Status |\n|---|---|---|")
          .replace("| INSTALL_FLAG on the test org | present |", "| INSTALL_FLAG on the test org | 1 schema, 2 caller | present |\n| shared login | - | present |"))

KEYS = {"ship", "done", "checked", "skipped", "runOnly", "toBuild", "blockers"}
STAGES = """\
### Run stages
| Stage | What runs | Why not earlier |
|---|---|---|
| stage 8 | the attended install on the new Org | the Org exists only after the signup |

"""
RUN_ONLY = READY.replace("| grant approved | pass |", "| grant approved | run-only: stage 8 |\n| src/a.py:1 | flag on | pass |")
RUN_ONLY = RUN_ONLY.replace("### Lifetimes", STAGES + "### Lifetimes")


def blockers(text, root, **kw):
    return br.report(text, text, root, **kw)["blockers"]


def checks(text, root):
    return [b["check"] for b in blockers(text, root)]


class BuildReadinessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "tests" / "e2e").mkdir(parents=True)
        (self.root / "tests" / "e2e" / "test_install.py").write_text("")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_complete_section_is_ready(self):
        self.assertEqual(blockers(READY, self.root), [])

    def test_missing_section_blocks(self):
        self.assertEqual(checks("# Spec\n\n## Scope\n1. x\n", self.root), ["section"])

    def test_acceptance_path_must_exist(self):
        text = READY.replace("tests/e2e/test_install.py", "tests/e2e/test_missing.py")
        out = blockers(text, self.root)
        self.assertEqual([b["check"] for b in out], ["acceptance"])
        self.assertIn("tests/e2e/test_missing.py", out[0]["next"])

    def test_acceptance_without_a_path_blocks(self):
        text = READY.replace("`pytest tests/e2e/test_install.py::test_done` on the test org", "it works")
        self.assertEqual(checks(text, self.root), ["acceptance"])

    def test_never_run_and_unnamed_failure_block(self):
        self.assertEqual(checks(READY.replace("Last run: 2026-12-14", "Ran: 2026-12-14"), self.root), ["last-run"])
        text = READY.replace(" — first refusal: src/install.py:88 claim ref missing", "")
        self.assertEqual(checks(text, self.root), ["last-run"])
        self.assertEqual(checks(text.replace("2026-12-14 fail", "2026-12-14 pass"), self.root), [])

    def test_unknown_gate_conflicting_lifetime_and_missing_env_each_block(self):
        cases = (("| fail: scope 1 |", "| unknown |", "gate walk"), ("| ok |", "| conflict |", "lifetimes"),
                 ("| present |", "| missing |", "environment"))
        for old, new, name in cases:
            with self.subTest(name=name):
                out = blockers(READY.replace(old, new), self.root)
                self.assertEqual([b["check"] for b in out], [name])
                self.assertTrue(out[0]["next"])

    def test_an_invalid_status_blocks(self):
        self.assertEqual(checks(READY.replace("| pass |", "| maybe |"), self.root), ["gate walk"])

    def test_none_line_replaces_lifetimes_and_environment_but_not_gate_walk(self):
        text = READY.split("### Lifetimes")[0] + "### Lifetimes\nnone: no interacting lifetimes\n\n### Environment\nnone: no flags\n"
        self.assertEqual(blockers(text, self.root), [])
        text = READY.split("### Gate walk")[0] + "### Gate walk\nnone: nothing\n\n### Lifetimes\nnone: x\n\n### Environment\nnone: y\n"
        self.assertEqual(checks(text, self.root), ["gate walk"])

    def test_order_must_put_end_to_end_first(self):
        text = READY.replace("the end-to-end path (walking skeleton) is built first, then hardening", "schema first")
        self.assertEqual(checks(text, self.root), ["order"])

    def ship(self, ship, text=SCOPED, spec=SHIPS + SCOPED):
        return br.report(text, spec, self.root, ship)

    def test_ship_skips_only_rows_owned_by_other_ships_and_says_so(self):
        out = self.ship("1 schema")
        self.assertEqual(out["blockers"], [], "the unknown gate belongs to ship 2")
        self.assertEqual(out["skipped"], [{"table": "Gate walk", "row": "src/grant.py:12", "ship": "2 caller"}])
        self.assertEqual(out["checked"], {"Gate walk": 1, "Lifetimes": 1, "Environment": 2})
        self.assertEqual([b["check"] for b in self.ship("2 CALLER")["blockers"]], ["gate walk"])

    def test_a_row_with_no_ship_applies_to_every_ship(self):
        for cell in ("-", "", "all", "all, 2 caller"):
            text = SCOPED.replace("| 2 caller | unknown |", f"| {cell} | unknown |")
            self.assertEqual([b["check"] for b in self.ship("1 schema", text)["blockers"]], ["gate walk"], cell)
        text = SCOPED.replace("| ok |", "| conflict |")
        self.assertEqual([b["check"] for b in self.ship("1 schema", text)["blockers"]], ["lifetimes"], "no Ship column")

    def test_an_unknown_ship_is_an_error(self):
        for bad in ("9", "", "defer"):
            out = self.ship(bad)
            self.assertEqual(([b["check"] for b in out["blockers"]], out["checked"]), (["ship"], {}), bad)
        self.assertEqual([b["check"] for b in self.ship("1", READY, READY)["blockers"]], ["ship"], "the spec names no ships")
        typo = SCOPED.replace("| 2 caller | unknown |", "| 2 calller | unknown |")
        self.assertTrue(any("unknown ship `2 calller`" in b["problem"] for b in self.ship("1 schema", typo)["blockers"]))
        self.assertEqual(self.ship("1 schema", SCOPED, SCOPED)["blockers"], [], "with no Ships table the Ship columns name the ships")

    def test_a_ship_with_nothing_to_check_is_not_ready(self):
        out = self.ship("3 polish")
        self.assertEqual([b["check"] for b in out["blockers"]], ["gate walk"])
        self.assertIn("nothing was checked", out["blockers"][0]["problem"])
        self.assertEqual(out["checked"]["Gate walk"], 0)

    def test_a_ship_still_needs_the_acceptance_path_and_a_last_run(self):
        for old, new, name in (("Acceptance:", "Accept:", "acceptance"), ("Last run:", "Ran:", "last-run")):
            self.assertEqual([b["check"] for b in self.ship("1 schema", SCOPED.replace(old, new))["blockers"]], [name])

    def test_without_the_flag_a_ship_column_changes_nothing(self):
        self.assertEqual(checks(SCOPED, self.root), ["gate walk"])

    def test_a_fail_row_blocks_unless_it_names_what_builds_it(self):
        self.assertEqual(br.report(READY, READY, self.root)["toBuild"], [{"row": "src/install.py:88", "builder": "scope 1"}])
        for bad in ("fail", "fail:", "fail: later", "fail: scope 9", "fail: scope"):
            self.assertEqual(checks(READY.replace("fail: scope 1", bad), self.root), ["gate walk"], bad)
        self.assertEqual([b["check"] for b in self.ship("1 schema", SCOPED.replace("fail: 1 schema", "fail: 9"))["blockers"]],
                         ["gate walk"], "the builder must be a real ship")

    def test_run_only_with_a_declared_stage_lets_the_build_start_and_is_reported(self):
        out = br.report(RUN_ONLY, RUN_ONLY, self.root)
        self.assertEqual((out["blockers"], out["runOnly"]), ([], [{"row": "src/grant.py:12", "stage": "stage 8"}]))

    def test_run_only_is_not_a_way_to_pass_an_unknown(self):
        row = "| run-only: stage 8 |"
        cases = {"no stage": RUN_ONLY.replace(row, "| run-only |"),
                 "undeclared stage": RUN_ONLY.replace(row, "| run-only: stage 9 |"),
                 "no stages table": RUN_ONLY.replace(STAGES, ""),
                 "stage with no reason": RUN_ONLY.replace("the Org exists only after the signup", "-"),
                 "stage with nothing to run": RUN_ONLY.replace("the attended install on the new Org", ""),
                 "plain unknown": RUN_ONLY.replace(row, "| unknown |"),
                 "unknown naming a stage": RUN_ONLY.replace(row, "| unknown: stage 8 |"),
                 "pass naming a stage": RUN_ONLY.replace(row, "| pass: stage 8 |")}
        for name, text in cases.items():
            self.assertNotEqual(text, RUN_ONLY, name)
            self.assertEqual(checks(text, self.root), ["gate walk"], name)
        text = RUN_ONLY.replace("fail: scope 1", "run-only: stage 8").replace("| flag on | pass |", "| flag on | run-only: stage 8 |")
        out = blockers(text, self.root)
        self.assertEqual([b["check"] for b in out], ["gate walk"])
        self.assertIn("every row is run-only", out[0]["problem"])

    def test_run_only_is_for_gates_only(self):
        for old, name in (("| ok |", "lifetimes"), ("| present |", "environment")):
            self.assertEqual(checks(RUN_ONLY.replace(old, "| run-only: stage 8 |"), self.root), [name])

    def test_done_needs_every_gate_passed_and_a_passing_run(self):
        self.assertEqual([b["check"] for b in blockers(RUN_ONLY, self.root, done=True)], ["last-run", "gate walk", "gate walk"])
        ran = re.sub(r"(Last run: \S+) fail.*", r"\1 pass", RUN_ONLY)
        out = blockers(ran.replace("fail: scope 1", "pass"), self.root, done=True)
        self.assertEqual([b["check"] for b in out], ["gate walk"])
        self.assertIn("stage 8", out[0]["next"])
        text = ran.replace("fail: scope 1", "pass").replace("run-only: stage 8", "pass")
        self.assertEqual(blockers(text, self.root, done=True), [])

    def test_cli_done_exits_nonzero_while_a_stage_is_owed(self):
        spec = self.root / "spec.md"
        spec.write_text(re.sub(r"(Last run: \S+) fail.*", r"\1 pass", RUN_ONLY).replace("fail: scope 1", "pass"))
        for extra, rc in (([], 0), (["--done"], 1)):
            out = subprocess.run([sys.executable, str(SCRIPT), str(spec), "--root", str(self.root), *extra],
                                 capture_output=True, text=True)
            self.assertEqual((out.returncode, set(json.loads(out.stdout))), (rc, KEYS), out.stderr)

    def test_cli_ship_reads_the_ships_table_from_the_spec_and_prints_the_receipt(self):
        spec = self.root / "spec.md"
        spec.write_text("# Spec\n" + SHIPS)
        (self.root / "spec.review.md").write_text(SCOPED)
        for ship, rc in (("1 schema", 0), ("2 caller", 1), ("9", 1)):
            out = subprocess.run([sys.executable, str(SCRIPT), str(spec), "--root", str(self.root), "--ship", ship],
                                 capture_output=True, text=True)
            self.assertEqual((out.returncode, set(json.loads(out.stdout))), (rc, KEYS), out.stderr)

    def test_cli_reads_the_review_file_and_exits_on_readiness(self):
        spec = self.root / "spec.md"
        spec.write_text("# Spec\n\n## Scope\n1. the claim ref\n")
        run = lambda: subprocess.run([sys.executable, str(SCRIPT), str(spec), "--root", str(self.root)],
                                     capture_output=True, text=True)
        out = run()
        self.assertEqual(out.returncode, 1)
        self.assertEqual([b["check"] for b in json.loads(out.stdout)["blockers"]], ["section"])
        (self.root / "spec.review.md").write_text(READY)
        out = run()
        self.assertEqual((out.returncode, json.loads(out.stdout)["blockers"]), (0, []), out.stderr)


if __name__ == "__main__":
    unittest.main()
