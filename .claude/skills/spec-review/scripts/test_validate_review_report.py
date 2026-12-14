#!/usr/bin/env python3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "validate_review_report.py"
sys.path.insert(0, str(SCRIPT.parent))
import validate_review_report as vrr  # noqa: E402


PASSING_REPORT = """\
## Spec Review — Final Report

### Falsifier wave: 3 dispatched over 3 CRITICAL/MAJOR — 1 REFUTED, 2 SURVIVES.

### Consensus Issues (2+ reviewers)
1. [F-1] [CRITICAL] Some issue — flagged by: completeness, codebase
   Codex confidence: 0.8 | File: foo.py:10
   Recommendation: fix it

### Edge Cases (from Edge-Case Miner — semantic boundary enumeration)
| EC-ID | Entity / Operation | Boundary | Spec Coverage | Recommended Resolution | Severity |
|---|---|---|---|---|---|
| EC-1 | Widget | max+1 | MISSING | add a cap | CRITICAL |

### Observability & Traceability Findings (from Observability Auditor)
| Obs-ID | Category | Spec Section | Gap | Severity | Recommended Resolution |
|---|---|---|---|---|---|
| Obs-1 | 3 | §4 | no correlation id | CRITICAL | add a request-threading id |

Obs-1 SURVIVES the falsifier wave — no correlation id exists yet.

### Resolved (non-issues after cross-checking)
- EC-1 — REFUTED: the spec's §3 already covers max+1 via a hard cap.
- F-1 — SURVIVES: kept as a real defect; fixed in spec prose.

## Carried obligations
| ID | Obligation | Proof | Owner | Close-by |
|---|---|---|---|---|
| Obs-1 | thread a correlation id end to end | test: `request_id_threads_through_worker` | - | - |
| F-1 | the spec-prose fix holds in the build | test: `rejects_max_plus_one` | - | - |
"""

FOLLOW_ON = """\
### Follow-on dispositions
| # | Candidate | Class | Evidence | Disposition | Tracker | Trigger |
|---|---|---|---|---|---|---|
| 1 | the worker host runs the new path too | 1 | services/worker/main.py:40 | PARALLEL-TICKET | TKT-9 | - |
| 2 | version bump for the client package | 4 | spec line 88 | OUT: published by the release job | - | - |

"""


def with_follow_on(report, block=FOLLOW_ON):
    return report.replace("## Carried obligations", block + "## Carried obligations")


CARRIED_OBS_ROW = "| Obs-1 | thread a correlation id end to end | test: `request_id_threads_through_worker` | - | - |\n"

LEGACY_CARRIED = ("| ID | Obligation | Proof | Owner | Close-by |\n|---|---|---|---|---|\n" + CARRIED_OBS_ROW
                  + "| F-1 | the spec-prose fix holds in the build | test: `rejects_max_plus_one` | - | - |\n")
SCOPED_CARRIED = ("| ID | Obligation | Scope | Proof | Repro | Owner | Close-by |\n|---|---|---|---|---|---|---|\n"
                  "| Obs-1 | thread a correlation id end to end | NOW | test: `request_id_threads_through_worker` | services/worker/main.py:40, test `request_id_threads_through_worker` fails | - | - |\n"
                  "| F-1 | the spec-prose fix holds in the build | NOW | test: `rejects_max_plus_one` | api/widget.py:10, probe `curl -s localhost/widget?n=101` returns 500 | - | - |\n")
DONE_LINE = "### Done scenario: `pytest tests/e2e/test_widget.py` on the test org -> the widget row reaches status=done"
CUT_LIST = "### Cut list\n- retention alarms -> TKT-12\n- bulk import -> dropped\n\n"
DRIVE7 = "| PRE-MERGE DRIVE | staging probe of the changed seam | NOW | drive: `probe-seam.sh` against the test org | - | the author | 2026-11-12 |\n"
BAKE7 = "| POST-DEPLOY BAKE | 24h error-rate parity | NOW | bake: alarm on the changed handler | - | the author | 2026-11-14 |\n"


def tiered(head, report=PASSING_REPORT, follow_on=FOLLOW_ON):
    """A standard/critical report: done scenario, cut list and the Scope/Repro carried table."""
    r = report.replace("## Spec Review — Final Report", "## Spec Review — Final Report\n" + head + "\n" + DONE_LINE)
    return with_follow_on(r.replace(LEGACY_CARRIED, SCOPED_CARRIED), follow_on + CUT_LIST)


STD = "### Profile: standard (tier standard) — runtime path: none"


def strip_falsifier_line(text):
    return "\n".join(
        line for line in text.splitlines() if "Falsifier wave" not in line
    )


class ValidateReviewReportTests(unittest.TestCase):
    def test_passing_report_is_ok(self):
        ok, failures, summary = vrr.validate(PASSING_REPORT)
        self.assertTrue(ok, failures)
        self.assertEqual(failures, [])

    def test_missing_canonical_line_fails(self):
        report = strip_falsifier_line(PASSING_REPORT)
        ok, failures, _ = vrr.validate(report)
        self.assertFalse(ok)
        self.assertTrue(any("canonical falsifier-wave line" in f for f in failures))

    def test_zero_dispatched_while_majors_exist_fails(self):
        report = PASSING_REPORT.replace(
            "### Falsifier wave: 3 dispatched over 3 CRITICAL/MAJOR — 1 REFUTED, 2 SURVIVES.",
            "### Falsifier wave: 0 dispatched over 3 CRITICAL/MAJOR — 0 REFUTED, 0 SURVIVES.",
        )
        ok, failures, _ = vrr.validate(report)
        self.assertFalse(ok)
        self.assertTrue(any("dispatched N=0" in f for f in failures))

    def test_critical_finding_without_verdict_fails(self):
        report = PASSING_REPORT.replace(
            "- EC-1 — REFUTED: the spec's §3 already covers max+1 via a hard cap.\n", ""
        )
        ok, failures, _ = vrr.validate(report)
        self.assertFalse(ok)
        self.assertTrue(any("EC-1" in f for f in failures))

    def test_surviving_obs_critical_without_carried_block_is_rejected(self):
        report = PASSING_REPORT.split("## Carried obligations")[0]
        ok, failures, _ = vrr.validate(report)
        self.assertFalse(ok)
        self.assertTrue(any("Carried obligations" in f for f in failures))

    def test_surviving_obs_critical_with_bare_carried_heading_is_rejected(self):
        # A heading with no matching row must also fail (not just a missing section).
        report = PASSING_REPORT.replace(CARRIED_OBS_ROW, "")
        ok, failures, _ = vrr.validate(report)
        self.assertFalse(ok)
        self.assertTrue(any("Obs-1" in f and "Carried obligations" in f for f in failures))

    def test_surviving_finding_from_any_lane_is_carried(self):
        report = PASSING_REPORT.replace("| F-1 | the spec-prose fix holds in the build | test: `rejects_max_plus_one` | - | - |\n", "")
        ok, failures, _ = vrr.validate(report)
        self.assertFalse(ok)
        self.assertTrue(any("missing: F-1" in f for f in failures))

    def test_carried_row_without_a_proof_is_rejected(self):
        report = PASSING_REPORT.replace("test: `request_id_threads_through_worker`", "TBD")
        self.assertTrue(any("no named proof" in f for f in vrr.validate(report)[1]))
        bulleted = PASSING_REPORT.split("| ID |")[0] + "- Obs-1, F-1 — tracked as a follow-up\n"
        self.assertTrue(any("Proof column" in f for f in vrr.validate(bulleted)[1]))

    def test_follow_up_row_needs_a_backlog_ticket_id(self):
        base = "test: `request_id_threads_through_worker`"
        ok_report = PASSING_REPORT.replace(base, "follow-up: ABC-123")
        self.assertFalse(any("follow-up" in f for f in vrr.validate(ok_report)[1]))
        bare = PASSING_REPORT.replace(base, "follow-up: later")
        self.assertTrue(any("no backlog ticket id" in f for f in vrr.validate(bare)[1]))

    def test_critical_tier_needs_a_drive_and_a_bake_row_with_owner_and_date(self):
        report = tiered("### Profile: full (tier critical)")
        failures = vrr.validate(report)[1]
        self.assertTrue(any("PRE-MERGE DRIVE" in f for f in failures) and any("POST-DEPLOY BAKE" in f for f in failures))
        rows = DRIVE7 + BAKE7
        self.assertTrue(vrr.validate(report + rows)[0], vrr.validate(report + rows)[1])
        undated = report + rows.replace("2026-11-14", "after deploy")
        self.assertTrue(any("close-by date" in f for f in vrr.validate(undated)[1]))

    def test_standard_tier_runtime_path_needs_a_drive_row(self):
        head = "### Profile: standard (tier standard) — runtime path: services/api/handler"
        report = tiered(head)
        self.assertTrue(any("PRE-MERGE DRIVE" in f for f in vrr.validate(report)[1]))
        self.assertTrue(vrr.validate(report + DRIVE7)[0], vrr.validate(report + DRIVE7)[1])
        none = tiered(head.replace("services/api/handler", "none"))
        self.assertFalse(any("PRE-MERGE DRIVE" in f for f in vrr.validate(none)[1]))

    def test_follow_on_section_required_where_the_census_runs(self):
        std = tiered(STD, follow_on="")
        self.assertTrue(any("Follow-on dispositions" in f for f in vrr.validate(std)[1]))
        self.assertTrue(vrr.validate(tiered(STD))[0], vrr.validate(tiered(STD))[1])
        light = PASSING_REPORT.replace("## Spec Review — Final Report", "## Spec Review — Final Report\n### Profile: light (tier light) — runtime path: none")
        self.assertFalse(any("Follow-on" in f for f in vrr.validate(light)[1]))
        light_rt = light.replace("runtime path: none", "runtime path: services/api")
        self.assertTrue(any("Follow-on dispositions" in f for f in vrr.validate(light_rt)[1]))
        empty = "### Follow-on dispositions\n| # | Candidate | Class | Evidence | Disposition | Tracker | Trigger |\n|---|---|---|---|---|---|---|\n\n"
        self.assertTrue(any("no rows" in f for f in vrr.validate(tiered(STD, follow_on=empty))[1]))
        receipt = empty + "no candidates: classes 1-6 checked, all N/A\n\n"
        self.assertTrue(vrr.validate(tiered(STD, follow_on=receipt))[0])

    def test_follow_on_rows_need_disposition_evidence_tracker_and_trigger(self):
        def fails(row):
            return vrr.validate(with_follow_on(PASSING_REPORT, FOLLOW_ON.replace(
                "| 2 | version bump for the client package | 4 | spec line 88 | OUT: published by the release job | - | - |", row)))[1]
        self.assertTrue(any("one disposition" in f for f in fails("| 2 | x | 4 | spec line 9 | MAYBE | - | - |")))
        self.assertTrue(any("cites no evidence" in f for f in fails("| 2 | x | 4 | - | OUT | - | - |")))
        self.assertTrue(any("no tracker id" in f for f in fails("| 2 | x | 4 | spec line 9 | PARALLEL-TICKET | - | - |")))
        self.assertTrue(any("no trigger" in f for f in fails("| 2 | x | 4 | spec line 9 | DEFER -> later map | TKT-3 | - |")))
        self.assertEqual(fails("| 2 | x | 4 | spec line 9 | DEFER -> later map | TKT-3 | first paying tenant |"), [])
        to_file = with_follow_on(PASSING_REPORT, FOLLOW_ON.replace("| TKT-9 |", "| to-file |"))
        self.assertTrue(vrr.validate(to_file)[0], vrr.validate(to_file)[1])
        self.assertTrue(any("no tracker id" in f for f in vrr.validate(to_file, final=True)[1]))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.review.md"
            path.write_text(to_file)
            final = subprocess.run([sys.executable, str(SCRIPT), "--final", str(path)], capture_output=True, text=True)
            self.assertEqual(final.returncode, 1, final.stdout)

    def test_probe_rows_need_an_unknowns_table_with_probes(self):
        probe = FOLLOW_ON.replace("| OUT: published by the release job | - | - |", "| PROBE | - | - |")
        self.assertTrue(any("no '### Unknowns'" in f for f in vrr.validate(with_follow_on(PASSING_REPORT, probe))[1]))
        unknowns = ("### Unknowns\n| U-ID | Claim | Why unproven | Probe | Time-box | Blocks ship |\n|---|---|---|---|---|---|\n"
                    "| U-1 | the queue accepts 256 KB | never measured | `aws sqs get-queue-attributes` on staging, expect 262144 | 1h | ship 2 |\n\n")
        self.assertTrue(vrr.validate(with_follow_on(PASSING_REPORT, probe + unknowns))[0])
        self.assertTrue(any("empty time-box" in f for f in vrr.validate(with_follow_on(PASSING_REPORT, probe + unknowns.replace("| 1h |", "| - |")))[1]))

    def test_unknowns_cap_probes_at_three_unless_overridden_with_a_reason(self):
        head = "### Unknowns\n| U-ID | Claim | Why unproven | Probe | Time-box | Blocks ship |\n|---|---|---|---|---|---|\n"
        rows = lambda n: "".join(f"| U-{i} | claim {i} | never measured | `probe {i}`, expect ok | 1h | ship 1 |\n" for i in range(1, n + 1))
        self.assertTrue(vrr.validate(with_follow_on(PASSING_REPORT, head + rows(3) + "\n"))[0])
        over = vrr.validate(with_follow_on(PASSING_REPORT, head + rows(4) + "\n"))
        self.assertTrue(any("over the cap of 3" in f for f in over[1]), over[1])
        self.assertTrue(any("over the cap of 3" in f for f in vrr.validate(with_follow_on(PASSING_REPORT, head + rows(4) + "\nprobe cap override:\n\n"))[1]),
                        "an override with no reason is refused")
        ok = vrr.validate(with_follow_on(PASSING_REPORT, head + rows(4) + "\nprobe cap override: four independent vendor limits, no shared seam\n\n"))
        self.assertTrue(ok[0], ok[1])

    def test_founder_decisions_need_a_recommended_answer(self):
        block = ("### Founder decisions owed\n| D-ID | Decision | Recommended answer | Blocks |\n|---|---|---|---|\n"
                 "| D-1 | default retention | 30 days | ship 1 |\n\n")
        self.assertTrue(vrr.validate(with_follow_on(PASSING_REPORT, block))[0])
        self.assertTrue(any("no recommended answer" in f for f in vrr.validate(with_follow_on(PASSING_REPORT, block.replace("30 days", "-")))[1]))

    def test_prints_per_lane_verdict_counts(self):
        _, _, summary = vrr.validate(PASSING_REPORT)
        joined = "\n".join(summary)
        for family in ("EC-N", "Sec-N", "Obs-N", "LE-N", "F-N"):
            self.assertIn(family, joined)

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            good = Path(d) / "good.review.md"
            bad = Path(d) / "bad.review.md"
            good.write_text(PASSING_REPORT)
            bad.write_text(strip_falsifier_line(PASSING_REPORT))

            r_good = subprocess.run(
                [sys.executable, str(SCRIPT), str(good)], capture_output=True, text=True
            )
            self.assertEqual(r_good.returncode, 0, r_good.stdout + r_good.stderr)
            self.assertIn("PASS", r_good.stdout)

            r_bad = subprocess.run(
                [sys.executable, str(SCRIPT), str(bad)], capture_output=True, text=True
            )
            self.assertEqual(r_bad.returncode, 1)
            self.assertIn("FAIL", r_bad.stdout)

class CompletionRuleTests(unittest.TestCase):
    """S1-S7: the review produces completion (done scenario, capped NOW with repros, cut list), not scope."""

    def errs(self, report):
        return vrr.validate(report)[1]

    def test_tiered_report_passes(self):
        self.assertEqual(self.errs(tiered(STD)), [])

    def test_done_scenario_required_at_standard_and_critical(self):
        self.assertTrue(any("Done scenario" in f for f in self.errs(tiered(STD).replace(DONE_LINE + "\n", ""))))
        self.assertFalse(any("Done scenario" in f for f in self.errs(PASSING_REPORT)), "light/untiered reports need none")

    def test_scope_and_repro_columns_required_at_standard(self):
        legacy = tiered(STD).replace(SCOPED_CARRIED, LEGACY_CARRIED)
        self.assertTrue(any("Scope (NOW|FOLLOW-UP) and Repro" in f for f in self.errs(legacy)))

    def test_now_row_needs_a_repro_with_an_anchor_and_a_probe(self):
        bare = tiered(STD).replace("services/worker/main.py:40, test `request_id_threads_through_worker` fails", "-")
        self.assertTrue(any("NOW with no Repro" in f for f in self.errs(bare)))
        no_anchor = tiered(STD).replace("services/worker/main.py:40, ", "")
        self.assertTrue(any("NOW with no Repro" in f for f in self.errs(no_anchor)))

    def test_scope_must_be_now_or_follow_up(self):
        self.assertTrue(any("needs Scope NOW or FOLLOW-UP" in f for f in self.errs(tiered(STD).replace("| NOW | test: `rejects", "| LATER | test: `rejects"))))

    def test_critical_is_never_follow_up(self):
        row = "| F-1 | the spec-prose fix holds in the build | FOLLOW-UP | follow-up: TKT-4 | - | - | - |\n"
        report = tiered(STD).replace(SCOPED_CARRIED.splitlines(True)[-1], row)
        self.assertTrue(any("never downgraded" in f for f in self.errs(report)))

    def test_follow_up_major_with_ticket_passes(self):
        report = tiered(STD).replace("| F-1 | the spec-prose fix holds in the build | NOW | test: `rejects_max_plus_one` | api/widget.py:10, probe `curl -s localhost/widget?n=101` returns 500 | - | - |\n",
                                     "| UX-1 | hardening copy | FOLLOW-UP | follow-up: TKT-4 | - | - | - |\n| F-1 | fix holds | NOW | test: `t` | api/widget.py:10, test `t` | - | - |\n")
        self.assertEqual(self.errs(report), [])
        self.assertTrue(any("is FOLLOW-UP: its Proof" in f for f in self.errs(report.replace("follow-up: TKT-4", "test: `x`"))))

    def test_now_rows_capped_at_five_unless_founder_override(self):
        extra = "".join(f"| EC-{i} | ob {i} | NOW | test: `t{i}` | api/x.py:{i}, test `t{i}` | - | - |\n" for i in range(2, 7))
        report = tiered(STD).replace(SCOPED_CARRIED, SCOPED_CARRIED + extra)
        self.assertTrue(any("over the cap of 5" in f for f in self.errs(report)))
        self.assertTrue(any("over the cap of 5" in f for f in self.errs(report + "\n### Cap override: seven is fine\n")),
                        "an override that quotes no founder ruling is refused")
        ok = report + "\n### Cap override: founder 2026-12-14: \"all seven block the first install\"\n"
        self.assertFalse(any("over the cap" in f for f in self.errs(ok)))

    def test_now_proof_rejects_deferral_phrases_except_the_bake_row(self):
        for phrase in ("at bake", "during bake", "post-deploy will confirm", "verify in prod", "Confirm live"):
            report = tiered(STD).replace("test: `rejects_max_plus_one`", f"test: `rejects_max_plus_one`, {phrase}")
            self.assertTrue(any("defers its proof" in f for f in self.errs(report)), phrase)
        bake = tiered("### Profile: full (tier critical)") + DRIVE7 + BAKE7.replace("bake: alarm", "bake: confirm live alarm")
        self.assertEqual(self.errs(bake), [])

    def test_cut_list_required_with_a_destination_per_line(self):
        self.assertTrue(any("no '### Cut list'" in f for f in self.errs(tiered(STD).replace(CUT_LIST, ""))))
        self.assertTrue(any("has no lines" in f for f in self.errs(tiered(STD).replace(CUT_LIST, "### Cut list\n\n"))))
        self.assertTrue(any("needs '-> <tracker id | dropped>'" in f for f in self.errs(tiered(STD).replace("-> TKT-12", "-> later"))))
        to_file = tiered(STD).replace("-> TKT-12", "-> to-file")
        self.assertEqual(self.errs(to_file), [])
        self.assertTrue(any("cut list line" in f for f in vrr.validate(to_file, final=True)[1]))

    def test_re_review_needs_a_spec_delta_line(self):
        r2 = tiered(STD).replace(DONE_LINE, DONE_LINE + "\n### Review round: 2")
        self.assertTrue(any("Spec delta" in f for f in self.errs(r2)))
        self.assertEqual(self.errs(r2.replace("### Review round: 2", "### Review round: 2\n### Spec delta: +12/-10 lines, 0 NOW items added")), [])
        self.assertEqual(self.errs(r2.replace("### Review round: 2", "### Review round: 2\n### Spec delta: +40/-3 lines, 1 NOW items added")), [])
        self.assertFalse(any("Spec delta" in f for f in self.errs(tiered(STD))), "round 1 needs none")

    def test_scope_growth_needs_the_marker_and_a_founder_decision(self):
        r2 = tiered(STD).replace(DONE_LINE, DONE_LINE + "\n### Review round: 3\n### Spec delta: +40/-3 lines, 0 NOW items added")
        failures = self.errs(r2)
        self.assertTrue(any("must say 'scope-growth'" in f for f in failures) and any("Founder decisions owed" in f for f in failures))
        marked = r2.replace("0 NOW items added", "0 NOW items added — scope-growth")
        owed = "### Founder decisions owed\n| D-ID | Decision | Recommended answer | Blocks |\n|---|---|---|---|\n| D-1 | scope-growth: keep +40 lines? | cut to the done scenario | spec merge |\n\n"
        self.assertEqual(self.errs(marked.replace("## Carried obligations", owed + "## Carried obligations")), [])

    def test_primitive_map_required_where_the_lane_ran(self):
        lane = "| primitive-reuse-auditor | run | codex-dispatch / class verify |\n"
        report = tiered(STD) + "\n### Lane manifest\n| Lane | Status | Agent / model |\n|---|---|---|\n" + lane
        self.assertTrue(any("no '### Primitive map'" in f for f in self.errs(report)))
        pm = ("### Primitive map\n| Capability | Existing primitive (file:line) | Verdict | Reason if NEW |\n|---|---|---|---|\n"
              "| claim lease | src/leases/lease.py:12 | REUSE | - |\n| rotation hook | - | NEW | no hook runs on credential rotation today |\n\n")
        good = report.replace("### Cut list", pm + "### Cut list")
        self.assertEqual(self.errs(good), [])
        self.assertTrue(any("NEW with no reason" in f for f in self.errs(good.replace("no hook runs on credential rotation today", "-"))))
        self.assertTrue(any("no file:line" in f for f in self.errs(good.replace("src/leases/lease.py:12", "the lease module"))))
        skipped = report.replace("| run |", "| SKIPPED (gate: lanePlan drop) |")
        self.assertFalse(any("Primitive map" in f for f in self.errs(skipped)))


class FalsifierCapTests(unittest.TestCase):
    def failures(self, aside):
        line = f"### Falsifier wave: 0 dispatched over 3 CRITICAL/MAJOR{aside} — 0 REFUTED, 0 SURVIVES.\n"
        return [f for f in vrr.validate(line)[1] if "N=0" in f]

    def test_zero_dispatch_passes_only_when_the_line_declares_the_cap(self):
        self.assertEqual(self.failures(" (falsifiers_max 0)"), [])
        self.assertTrue(self.failures(""))

    def test_unfalsified_is_a_verdict_that_still_counts_as_surviving(self):
        self.assertTrue(vrr.id_has_verdict_elsewhere("F-1", "[F-1] [CRITICAL] UNFALSIFIED"))
        self.assertFalse(vrr._id_verdict_is("F-1", "[F-1] [CRITICAL] UNFALSIFIED", ("REFUTED",)))


if __name__ == "__main__":
    unittest.main()
