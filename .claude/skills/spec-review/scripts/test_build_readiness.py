#!/usr/bin/env python3
import json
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

## Build readiness
Acceptance: `pytest tests/e2e/test_install.py::test_done` on the test org
Last run: 2026-12-14 fail — first refusal: src/install.py:88 claim ref missing
Order: the end-to-end path (walking skeleton) is built first, then hardening

### Gate walk
| Site | Guard | Status |
|---|---|---|
| src/install.py:88 | claim ref present | fail |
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
          .replace("| claim ref present | fail |", "| claim ref present | 1 schema | fail |")
          .replace("| grant approved | pass |", "| grant approved | 2 caller | unknown |")
          .replace("| Need | Status |\n|---|---|", "| Need | Ship | Status |\n|---|---|---|")
          .replace("| INSTALL_FLAG on the test org | present |", "| INSTALL_FLAG on the test org | 1 schema, 2 caller | present |\n| shared login | - | present |"))


def checks(text, root):
    return [b["check"] for b in br.check(text, root)]


class BuildReadinessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "tests" / "e2e").mkdir(parents=True)
        (self.root / "tests" / "e2e" / "test_install.py").write_text("")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_complete_section_is_ready(self):
        self.assertEqual(br.check(READY, self.root), [])

    def test_missing_section_blocks(self):
        self.assertEqual(checks("# Spec\n\n## Scope\n1. x\n", self.root), ["section"])

    def test_acceptance_path_must_exist(self):
        text = READY.replace("tests/e2e/test_install.py", "tests/e2e/test_missing.py")
        out = br.check(text, self.root)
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
        cases = (("| fail |", "| unknown |", "gate walk"), ("| ok |", "| conflict |", "lifetimes"),
                 ("| present |", "| missing |", "environment"))
        for old, new, name in cases:
            with self.subTest(name=name):
                out = br.check(READY.replace(old, new), self.root)
                self.assertEqual([b["check"] for b in out], [name])
                self.assertTrue(out[0]["next"])

    def test_an_invalid_status_blocks(self):
        self.assertEqual(checks(READY.replace("| pass |", "| maybe |"), self.root), ["gate walk"])

    def test_none_line_replaces_lifetimes_and_environment_but_not_gate_walk(self):
        text = READY.split("### Lifetimes")[0] + "### Lifetimes\nnone: no interacting lifetimes\n\n### Environment\nnone: no flags\n"
        self.assertEqual(br.check(text, self.root), [])
        text = READY.split("### Gate walk")[0] + "### Gate walk\nnone: nothing\n\n### Lifetimes\nnone: x\n\n### Environment\nnone: y\n"
        self.assertEqual(checks(text, self.root), ["gate walk"])

    def test_order_must_put_end_to_end_first(self):
        text = READY.replace("the end-to-end path (walking skeleton) is built first, then hardening", "schema first")
        self.assertEqual(checks(text, self.root), ["order"])

    def ship(self, ship, text=SCOPED, spec=SHIPS + SCOPED):
        return br.check_ship(text, spec, self.root, ship)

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

    def test_cli_ship_reads_the_ships_table_from_the_spec_and_prints_the_receipt(self):
        spec = self.root / "spec.md"
        spec.write_text("# Spec\n" + SHIPS)
        (self.root / "spec.review.md").write_text(SCOPED)
        for ship, rc in (("1 schema", 0), ("2 caller", 1), ("9", 1)):
            out = subprocess.run([sys.executable, str(SCRIPT), str(spec), "--root", str(self.root), "--ship", ship],
                                 capture_output=True, text=True)
            self.assertEqual((out.returncode, set(json.loads(out.stdout))), (rc, {"ship", "checked", "skipped", "blockers"}), out.stderr)

    def test_cli_reads_the_review_file_and_exits_on_readiness(self):
        spec = self.root / "spec.md"
        spec.write_text("# Spec\n")
        run = lambda: subprocess.run([sys.executable, str(SCRIPT), str(spec), "--root", str(self.root)],
                                     capture_output=True, text=True)
        out = run()
        self.assertEqual(out.returncode, 1)
        self.assertEqual([b["check"] for b in json.loads(out.stdout)], ["section"])
        (self.root / "spec.review.md").write_text(READY)
        out = run()
        self.assertEqual((out.returncode, json.loads(out.stdout)), (0, []), out.stderr)


if __name__ == "__main__":
    unittest.main()
