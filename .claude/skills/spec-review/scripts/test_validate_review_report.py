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

### What this spec is about
- What it is: a cap on how many widgets one customer can store.
- Who it is for: customers who import widgets in bulk.
- What changes when built: an import over the cap is refused with a clear message.

### Falsifier wave: 3 dispatched over 3 CRITICAL/MAJOR — 1 REFUTED, 2 SURVIVES.

### Consensus Issues (2+ reviewers)
1. [F-1] [CRITICAL] Some issue — flagged by: completeness, codebase
   Confidence: 0.8 | File: foo.py:10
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

### Cut from this spec
- retention alarms -> TKT-12
- bulk import -> dropped

## Carried obligations
| ID | Obligation | Proof | Owner | Close-by |
|---|---|---|---|---|
| Obs-1 | thread a correlation id end to end | test: `request_id_threads_through_worker` | - | - |
| F-1 | the spec-prose fix holds in the build | test: `rejects_max_plus_one` | - | - |
"""

FOLLOW_ON = """\
### Follow-on dispositions
| # | Candidate | Class | Evidence | Disposition |
|---|---|---|---|---|
| 1 | the worker host runs the new path too | 1 | services/worker/main.py:40 | IN |
| 2 | version bump for the client package | 4 | spec line 88 | NOTED: published by the release job |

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
CUT = "### Cut from this spec\n- retention alarms -> TKT-12\n- bulk import -> dropped\n\n"
DRIVE7 = "| PRE-MERGE DRIVE | staging probe of the changed seam | NOW | drive: `probe-seam.sh` against the test org | - | the author | 2026-11-12 |\n"
BAKE7 = "| POST-DEPLOY BAKE | 24h error-rate parity | NOW | bake: alarm on the changed handler | - | the author | 2026-11-14 |\n"


ABOUT = PASSING_REPORT[PASSING_REPORT.index("### What this spec"):PASSING_REPORT.index("### Falsifier wave")]


def tiered(head, report=PASSING_REPORT, follow_on=FOLLOW_ON):
    """A standard/critical report: done scenario and the Scope/Repro carried table."""
    r = report.replace(ABOUT, ABOUT + head + "\n" + DONE_LINE + "\n\n")
    return with_follow_on(r.replace(LEGACY_CARRIED, SCOPED_CARRIED), follow_on)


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

    def test_noted_finding_is_not_a_carried_obligation(self):
        noted = PASSING_REPORT.replace("## Carried obligations", "### Noted, not owed\n"
                                       "- Obs-1 SURVIVES: outside the acceptance path.\n\n## Carried obligations")
        self.assertTrue(any("cannot be carried" in f for f in vrr.validate(noted)[1]))
        self.assertTrue(vrr.validate(noted.replace(CARRIED_OBS_ROW, ""))[0])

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
        light = PASSING_REPORT.replace(ABOUT, ABOUT + "### Profile: light (tier light) — runtime path: none\n")
        self.assertFalse(any("Follow-on" in f for f in vrr.validate(light)[1]))
        light_rt = light.replace("runtime path: none", "runtime path: services/api")
        self.assertTrue(any("Follow-on dispositions" in f for f in vrr.validate(light_rt)[1]))
        empty = "### Follow-on dispositions\n| # | Candidate | Class | Evidence | Disposition |\n|---|---|---|---|---|---|---|\n\n"
        self.assertTrue(any("no rows" in f for f in vrr.validate(tiered(STD, follow_on=empty))[1]))
        receipt = empty + "no candidates: classes 1-6 checked, all N/A\n\n"
        self.assertTrue(vrr.validate(tiered(STD, follow_on=receipt))[0])

    def test_follow_on_rows_need_evidence_and_cannot_request_tickets(self):
        candidate = "| 2 | version bump for the client package | 4 | spec line 88 | NOTED: published by the release job |"
        def fails(row):
            return vrr.validate(with_follow_on(PASSING_REPORT, FOLLOW_ON.replace(candidate, row)))[1]
        self.assertTrue(any("one disposition" in f for f in fails("| 2 | x | 4 | spec line 9 | PARALLEL-TICKET |")))
        self.assertTrue(any("cites no evidence" in f for f in fails("| 2 | x | 4 | - | NOTED |")))
        self.assertEqual(fails("| 2 | x | 4 | spec line 9 | NOTED |"), [])

    def test_probe_rows_need_an_unknowns_table_with_probes(self):
        probe = FOLLOW_ON.replace("| NOTED: published by the release job |", "| PROBE |")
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
        block = ("### Founder decisions owed\n| D-ID | Decision | In plain words | Recommended answer | Blocks |\n|---|---|---|---|---|\n"
                 "| D-1 | default retention | How long we keep a deleted widget before it is gone for good. | 30 days | ship 1 |\n\n")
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
        self.assertTrue(any("Scope (NOW) and Repro" in f for f in self.errs(legacy)))

    def test_now_row_needs_a_repro_with_an_anchor_and_a_probe(self):
        bare = tiered(STD).replace("services/worker/main.py:40, test `request_id_threads_through_worker` fails", "-")
        self.assertTrue(any("NOW with no Repro" in f for f in self.errs(bare)))
        no_anchor = tiered(STD).replace("services/worker/main.py:40, ", "")
        self.assertTrue(any("NOW with no Repro" in f for f in self.errs(no_anchor)))

    def test_scope_must_be_now(self):
        report = tiered(STD).replace("| NOW | test: `rejects", "| FOLLOW-UP | test: `rejects")
        self.assertTrue(any("needs Scope NOW" in f for f in self.errs(report)))

    def test_in_force_rule_with_an_anchor_is_valid_repro(self):
        report = tiered(STD).replace("api/widget.py:10, probe `curl -s localhost/widget?n=101` returns 500",
                                     "in-force rule: ADR-10 forbids the fallback at api/widget.py:10")
        self.assertEqual(self.errs(report), [])

    def test_must_fix_cap_counts_distinct_ids_and_a_founder_override_lifts_it(self):
        """D7 (founder 2026-12-20): the cap counts DISTINCT finding ids (<=5), not rows; a 6th+ id passes only with
        a `Founder override:` line, and the committed verdict carries that line."""
        extra = lambda ids: "".join(f"| EC-{i} | ob {i} | NOW | test: `t{i}` | api/x.py:{i}, test `t{i}` | - | - |\n" for i in ids)
        base = tiered(STD).replace(SCOPED_CARRIED, SCOPED_CARRIED + extra(range(2, 5)))
        self.assertFalse(any("over the cap" in f for f in self.errs(base)))
        dup = tiered(STD).replace(SCOPED_CARRIED, SCOPED_CARRIED + extra([2, 3, 4, 2, 3, 4]))
        self.assertFalse(any("over the cap" in f for f in self.errs(dup)), "rows repeating an id count once")
        report = tiered(STD).replace(SCOPED_CARRIED, SCOPED_CARRIED + extra(range(2, 6)))
        self.assertTrue(any("6 distinct must-fix finding ids, over the cap of 5" in f for f in self.errs(report)))
        for bad in ("\n### Cap override: founder 2026-12-14: all six\n", "\nFounder override:\n"):
            self.assertTrue(any("over the cap of 5" in f for f in self.errs(report + bad)), bad)
        ok = report + "\nFounder override: 2026-12-20 all six block the acceptance path\n"
        self.assertFalse(any("over the cap" in f for f in self.errs(ok)))
        self.assertIn("Founder override: 2026-12-20 all six block the acceptance path", vrr.verdict(ok, "/run/review-report.md"))
        legacy = "".join(f"| EC-{i} | ob {i} | test: `t{i}` | - | - |\n" for i in range(2, 6))
        self.assertTrue(any("over the cap of 5" in f for f in vrr.validate(PASSING_REPORT.replace(LEGACY_CARRIED, LEGACY_CARRIED + legacy))[1]),
                        "the cap holds at light too, with no Scope column")

    def test_a_words_row_sits_outside_the_cap_and_needs_no_repro(self):
        five = "".join(f"| EC-{i} | ob {i} | NOW | test: `t{i}` | api/x.py:{i}, test `t{i}` | - | - |\n" for i in range(2, 6))
        head = SCOPED_CARRIED.rstrip("\n")
        own = len({i for r in vrr.carried_rows(vrr.carried_block(tiered(STD)))[1] for i in vrr.row_ids(r)})
        rows = "".join(five.splitlines(True)[:5 - own])
        words = '| F-9, LEG-2 | WORDS: terms page: replace "old" with "new" | NOW | test: `terms_page_text` | - | - | - |\n'
        self.assertEqual(self.errs(tiered(STD).replace(SCOPED_CARRIED, head + "\n" + rows + words)), [])
        unmarked = words.replace("WORDS: ", "")
        errs = self.errs(tiered(STD).replace(SCOPED_CARRIED, head + "\n" + rows + unmarked))
        self.assertTrue(any("over the cap of 5" in f for f in errs), errs)
        no_id = words.replace("F-9, LEG-2", "EC-9")
        errs = self.errs(tiered(STD).replace(SCOPED_CARRIED, head + "\n" + rows + no_id))
        self.assertTrue(any("over the cap of 5" in f for f in errs), "the mark alone buys nothing without a legal id")

    def test_verdict_carries_noted_not_owed_advisories(self):
        """Advisories (e.g. a non-one-way-door ADR conflict) reach the committed verdict."""
        report = tiered(STD) + "\n## Noted, not owed\n- ADR-1 MAJOR advisory: conflicts with ADR 0042 (not a one-way door); accepted.\n"
        self.assertIn("### Noted, not owed\n- ADR-1 MAJOR advisory", vrr.verdict(report, "/run/review-report.md"))

    def test_now_proof_rejects_deferral_phrases_except_the_bake_row(self):
        for phrase in ("at bake", "during bake", "post-deploy will confirm", "verify in prod", "Confirm live"):
            report = tiered(STD).replace("test: `rejects_max_plus_one`", f"test: `rejects_max_plus_one`, {phrase}")
            self.assertTrue(any("defers its proof" in f for f in self.errs(report)), phrase)
        bake = tiered("### Profile: full (tier critical)") + DRIVE7 + BAKE7.replace("bake: alarm", "bake: confirm live alarm")
        self.assertEqual(self.errs(bake), [])

    def test_cut_section_mandatory_at_every_tier_with_a_destination_per_line(self):
        light = PASSING_REPORT.replace(ABOUT, ABOUT + "### Profile: light (tier light) — runtime path: none\n")
        for report in (light, tiered(STD)):
            self.assertTrue(any("no '### Cut from this spec'" in f for f in vrr.validate(report.replace(CUT, ""))[1]))
            self.assertTrue(any("has no lines" in f for f in vrr.validate(report.replace(CUT, "### Cut from this spec\n\n"))[1]))
        self.assertTrue(any("needs '-> <tracker id | dropped>'" in f for f in self.errs(tiered(STD).replace("-> TKT-12", "-> later"))))
        to_file = tiered(STD).replace("-> TKT-12", "-> to-file")
        self.assertTrue(any("cut line" in f for f in vrr.validate(to_file, final=True)[1]))

    def test_verdict_is_short_and_passes_the_final_check(self):
        """D3: the committed report is a short verdict; the full report stays in the run dir."""
        full = tiered(STD) + "\n### Lane manifest\n| edge-case-miner | run | x |\n" + "lane detail\n" * 300
        v = vrr.verdict(full, "/archive/run-1/review-report.md")
        self.assertIn("### Full report: /archive/run-1/review-report.md", v)
        self.assertIn("### Cut from this spec", v)
        self.assertNotIn("lane detail", v)
        self.assertLess(len(v.encode()), len(full.encode()))
        self.assertEqual(vrr.validate(v, final=True)[1], [])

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
        owed = "### Founder decisions owed\n| D-ID | Decision | In plain words | Recommended answer | Blocks |\n|---|---|---|---|---|\n| D-1 | scope-growth: keep +40 lines? | The spec grew without adding anything the feature needs; keep the extra scope or remove it. | cut to the done scenario | spec merge |\n\n"
        self.assertEqual(self.errs(marked.replace("## Carried obligations", owed + "## Carried obligations")), [])

    def test_primitive_map_required_where_the_lane_ran(self):
        lane = "| primitive-reuse-auditor | run | general-purpose / sonnet |\n"
        report = tiered(STD) + "\n### Lane manifest\n| Lane | Status | Agent / model |\n|---|---|---|\n" + lane
        self.assertTrue(any("no '### Primitive map'" in f for f in self.errs(report)))
        pm = ("### Primitive map\n| Capability | Existing primitive (file:line) | Verdict | Reason if NEW |\n|---|---|---|---|\n"
              "| claim lease | src/leases/lease.py:12 | REUSE | - |\n| rotation hook | - | NEW | no hook runs on credential rotation today |\n\n")
        good = report.replace("### Cut from this spec", pm + "### Cut from this spec")
        self.assertEqual(self.errs(good), [])
        self.assertTrue(any("NEW with no reason" in f for f in self.errs(good.replace("no hook runs on credential rotation today", "-"))))
        self.assertTrue(any("no file:line" in f for f in self.errs(good.replace("src/leases/lease.py:12", "the lease module"))))
        skipped = report.replace("| run |", "| SKIPPED (gate: lanePlan drop) |")
        self.assertFalse(any("Primitive map" in f for f in self.errs(skipped)))

    def test_primitive_map_heading_in_report_template_is_recognized(self):
        template = SCRIPT.parent.parent / "report-template.md"
        self.assertIsNotNone(vrr.section_block(template.read_text(encoding="utf-8"), "Primitive map"))


class WhatThisSpecIsAboutTests(unittest.TestCase):
    """Founder 2026-12-22: a report explains the spec to a reader who has never seen it."""

    def errs(self, report):
        return [f for f in vrr.validate(report)[1] if "What this spec is about" in f]

    def test_the_section_is_required_and_comes_first(self):
        self.assertEqual(self.errs(PASSING_REPORT), [])
        self.assertTrue(self.errs(PASSING_REPORT.replace(ABOUT, "")))
        late = PASSING_REPORT.replace(ABOUT, "").replace("### Cut from this spec", ABOUT + "### Cut from this spec")
        self.assertTrue(any("must open" in f for f in self.errs(late)))

    def test_an_empty_or_partial_section_fails(self):
        self.assertEqual(len(self.errs(PASSING_REPORT.replace(ABOUT, "### What this spec is about\n\n"))), 3)
        for line in ABOUT.strip().splitlines()[1:]:
            label = line.split(":")[0]
            for bad in ("", label + ":", label + ": TBD", label + ": <one plain sentence>"):
                self.assertTrue(self.errs(PASSING_REPORT.replace(line, bad)), (label, bad))

    def test_ids_paths_and_code_names_do_not_count_as_explanation(self):
        for name in ("TKT-12", "F-1", "`widget_cap`", "api/widget.py:10"):
            self.assertTrue(any(name.strip("`") in f for f in self.errs(PASSING_REPORT.replace("a cap on how many", f"{name} limits how many"))), name)

    def test_the_committed_verdict_opens_with_it(self):
        v = vrr.verdict(tiered(STD), "/run/review-report.md")
        self.assertLess(v.index(ABOUT.strip()), v.index("### Done scenario"))
        self.assertEqual(self.errs(v), [])

    def test_a_founder_decision_is_explained_in_plain_words(self):
        row = "| D-1 | default retention | {} | 30 days | ship 1 |\n\n"
        head = "### Founder decisions owed\n| D-ID | Decision | In plain words | Recommended answer | Blocks |\n|---|---|---|---|---|\n"
        errs = lambda block: [f for f in vrr.validate(with_follow_on(PASSING_REPORT, block))[1] if "plain words" in f]
        self.assertEqual(errs(head + row.format("How long we keep a deleted widget before it is gone.")), [])
        for bad in ("-", "see F-1", "<what it means>"):
            self.assertTrue(errs(head + row.format(bad)), bad)
        self.assertTrue(errs(head.replace(" In plain words |", "").replace("|---|---|---|---|---|", "|---|---|---|---|") + "| D-1 | q | 30 days | ship 1 |\n\n"))


class ChangesAppliedTests(unittest.TestCase):
    FINDINGS = ("### Security Findings (from Security Miner)\n| Sec-ID | Violation | Severity |\n|---|---|---|\n"
                "| Sec-2 | staging not named | MINOR |\n| Sec-3 | open endpoint | MAJOR |\n\n")
    CHANGES = ("### Changes Applied\n| Round-1 topic | Round-1 severity | Result | Where |\n|---|---|---|---|\n"
               "| Staging missing from the pre-reads | MAJOR | Fixed | Sec-2 |\n| Open endpoint | CRITICAL | Fixed | Sec-3 |\n\n")

    def test_a_round_1_severity_is_never_read_as_the_severity_of_a_round_2_id(self):
        for text in (self.FINDINGS + self.CHANGES, self.CHANGES + self.FINDINGS):
            self.assertEqual(vrr.find_critical_major_ids(text), {"Sec-3": "MAJOR"})

    def test_a_real_major_still_needs_a_verdict_beside_a_changes_applied_row(self):
        [missing] = [f for f in vrr.validate(self.FINDINGS + self.CHANGES)[1] if "with no verdict" in f]
        self.assertTrue(missing.endswith(": Sec-3"), missing)


class FalsifierCapTests(unittest.TestCase):
    def failures(self, aside):
        line = f"### Falsifier wave: 0 dispatched over 3 CRITICAL/MAJOR{aside} — 0 REFUTED, 0 SURVIVES.\n"
        return [f for f in vrr.validate(line)[1] if "N=0" in f]

    def test_zero_dispatch_passes_only_when_the_line_declares_the_cap(self):
        self.assertEqual(self.failures(" (falsifiers_max 0)"), [])
        self.assertTrue(self.failures(""))

    def test_zero_dispatch_passes_when_the_line_declares_nothing_was_owed(self):
        self.assertEqual(self.failures(" (0 owed)"), [])
        self.assertTrue(self.failures(" (2 corroborated)"))

    def test_unfalsified_is_a_verdict_that_still_counts_as_surviving(self):
        self.assertTrue(vrr.id_has_verdict_elsewhere("F-1", "[F-1] [CRITICAL] UNFALSIFIED"))
        self.assertFalse(vrr._id_verdict_is("F-1", "[F-1] [CRITICAL] UNFALSIFIED", ("REFUTED",)))


if __name__ == "__main__":
    unittest.main()
