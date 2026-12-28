#!/usr/bin/env python3
"""Tests for run_dir.py: template filling, placeholder guard, question assignment and the
envelope / report mechanical checks the Workflow script relies on."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_dir  # noqa: E402

PROMPTS = HERE.parent / "prompts"
MANIFEST = run_dir.load_manifest()
ALL_VALUES = {k: "X" for k in (
    "SPEC_PATH", "PROJECT_ROOT", "ARCH_LENS_PATH", "LEARNINGS_LIST", "DOSSIER_CONTENT", "CONTEXT_BLOCK", "GOAL", "TRIGGER", "TARGET_OUTCOME",
    "OUT_OF_SCOPE", "DECISIONS_JSON_PATH", "RUNTIME", "LANE", "SEVERITY", "FINDING_TEXT", "CITED_EVIDENCE",
    "PROPOSED_FIX", "DRIFT_ID", "SCOUT_FINDING", "TARGETED_PATHS", "NARROW_QUESTION", "SPEC_PATH_REL",
    "DOSSIER_PATH", "FOCUS_TEXT")}


def call(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = run_dir.main(list(argv))
    return rc, json.loads(buf.getvalue())


def make_run(tmp, questions=None):
    run = Path(tmp)
    for d in ("inputs", "lanes", "envelopes", "falsifiers", "prompts"):
        (run / d).mkdir(exist_ok=True)
    (run / "inputs" / "context.md").write_text("Goal: g\nTrigger: t\nTarget outcome: o\nScope boundaries: s\n")
    (run / "inputs" / "root.txt").write_text(str(HERE))
    (run / "inputs" / "learnings.txt").write_text(str(HERE.parent / "LEARNINGS.md"))
    (run / "dossier.md").write_text("# Dossier\n" + "fact\n" * 80)
    qs = questions or [
        {"id": "Q1", "lane": "edge-case", "text": "what about max+1?"},
        {"id": "Q2", "lane": "security", "text": "authz source?"},
        {"id": "Q3", "lane": "adversarial", "text": "race on retry?"},
        {"id": "Q4", "lane": "made-up-tag", "text": "orphan question"},
    ]
    (run / "questions.json").write_text(json.dumps(qs))
    return run


GATES_OFF = {g: {"run": False, "reason": "n/a"} for g in MANIFEST["gates"]}


def gates(**fired):
    return {g: {"run": g in fired, "reason": (fired[g] + " (apps/x/y.ts:1)") if g in fired else "n/a"} for g in MANIFEST["gates"]}


def plan(tier, g=None, add=(), drop=(), reasons=None, m=MANIFEST, **scope):
    return run_dir.plan_lanes(m, tier, g or GATES_OFF, {"add": list(add), "drop": list(drop), "reasons": reasons or {}}, scope or None)


ABOUT = ("### What this spec is about\n"
         "- What it is: a cap on how many widgets one customer can store.\n"
         "- Who it is for: customers who import widgets in bulk.\n"
         "- What changes when built: an import over the cap is refused with a clear message.\n\n")


class LanePlanTests(unittest.TestCase):
    def test_tier_default_sets_and_gate_lanes(self):
        p, errs = plan("standard", gates(security="adds authz"))
        self.assertEqual(errs, [])
        self.assertEqual({e["label"] for e in p["run"]}, {"completeness-reviewer", "codebase-verifier", "edge-case-miner", "frontier-judge", "security-miner",
                                                          "constraint-reconciler", "primitive-reuse-auditor"})
        self.assertEqual((p["planned"], p["overBudget"]), (7, []))
        self.assertEqual(p["laneReasons"]["security-miner"], "gate security fired: adds authz (apps/x/y.ts:1)")

    def test_fired_gate_reason_must_quote_evidence(self):
        for bad in ("touches prod", "adds authz", "n/a"):
            _, errs = plan("standard", {**GATES_OFF, "liveSurface": {"run": True, "reason": bad}})
            self.assertTrue(any("must quote the evidence" in e and "liveSurface" in e for e in errs), bad)
        for good in ("edits apps/backend/src/x.ts:12", "changes `handler_wrapper`", "flips runtimeWiring flag", "table org_erasure"):
            self.assertEqual(plan("standard", {**GATES_OFF, "cutover": {"run": True, "reason": good}})[1], [], good)
        # the narrowed liveSurface still needs a quoted runtime surface when fired
        for bad in ("changes request handler behavior", "merging deploys it"):
            _, errs = plan("standard", {**GATES_OFF, "liveSurface": {"run": True, "reason": bad}})
            self.assertTrue(any("must quote the evidence" in e and "liveSurface" in e for e in errs), bad)
        self.assertEqual(plan("standard", {**GATES_OFF, "liveSurface": {"run": True, "reason": "changes webhook dispatch in apps/backend/src/webhook.ts:40"}})[1], [])
        # an unfired gate needs no evidence
        self.assertEqual(plan("standard", {**GATES_OFF, "liveSurface": {"run": False, "reason": "spec-only"}})[1], [])

    def test_critical_needs_a_floor_domain_in_a_cynap_repo(self):
        self.assertTrue(any("R4" in e for e in plan("critical")[1]), "R4: no floor domain")
        self.assertEqual(plan("critical", gates(security="adds authz"))[1], [])
        self.assertEqual(plan("critical", floorDomain="money")[1], [])
        self.assertTrue(any("R4" in e for e in plan("critical", gates(legalSurface="pii"))[1]), "the legal gate is no floor")
        self.assertTrue(any("R2" in e for e in plan("critical", gates(security="x"), harnessOnly=True)[1]))
        self.assertTrue(any("R3" in e for e in plan("critical", repo="keel")[1]))
        self.assertTrue(any("R3" in e for e in plan("critical", gates(legalSurface="pii"), repo="keel")[1]))
        self.assertEqual(plan("critical", gates(security="x"), repo="keel")[1], [])
        self.assertEqual(plan("standard", harnessOnly=True)[1], [])

    def test_fable_judge_runs_only_when_added_at_critical_with_a_strong_reason(self):
        # 2026-11-29 (founder): Fable needs a very good reason to activate.
        g = gates(security="adds authz")
        p, errs = plan("critical", g)
        self.assertEqual(errs, [])
        self.assertNotIn("fable-frontier-judge", {e["label"] for e in p["run"]}, "never in a default set")
        good = ("Opus 5.6 and the frontier judge split on the tenancy boundary in a prior round; a third "
                "top-tier ruling is needed before this money-path cutover ships.")
        p, errs = plan("critical", g, add=["fable-frontier-judge"], reasons={"fable-frontier-judge": good})
        self.assertEqual(errs, [])
        judge = next(e for e in p["run"] if e["label"] == "fable-frontier-judge")
        self.assertEqual(judge["fableWhy"], good)
        self.assertNotIn("fableWhy", next(e for e in p["run"] if e["label"] == "frontier-judge"))
        for tier, why in (("critical", "extra rigor"), ("critical", "x" * 100), ("standard", good)):
            _, errs = plan(tier, g, add=["fable-frontier-judge"], reasons={"fable-frontier-judge": why})
            self.assertTrue(any("Fable" in e for e in errs), (tier, why))

    def test_cynap_only_lanes_are_skipped_in_other_repos_even_when_their_gate_fired(self):
        g = gates(legalSurface="pii", operatorSurface="op", security="authz")
        p, errs = plan("standard", g, repo="keel")
        self.assertEqual(errs, [])
        labels = {e["label"] for e in p["run"]}
        self.assertNotIn("legal-auditor", labels)
        self.assertNotIn("operator-plane-architect", labels)
        self.assertIn("security-miner", labels)
        why = {s["label"]: s["reason"] for s in p["skipped"]}
        self.assertIn("cynap-only", why["legal-auditor"])
        p, _ = plan("standard", g)
        self.assertIn("legal-auditor", {e["label"] for e in p["run"]})

    def test_skip_reason_is_real_never_gate_none(self):
        p, _ = plan("standard", gates(security="x"))
        why = {s["label"]: s["reason"] for s in p["skipped"]}
        self.assertEqual(why["legal-auditor"], "gate: legalSurface not fired")
        self.assertEqual(why["architecture-auditor"], "gate: not in tier standard (profile standard)")
        self.assertFalse([r for r in why.values() if "none" in r or "n/a" in r])

    def test_light_is_refused_only_by_a_floor_gate_or_floor_domain(self):
        """D3 (founder 2026-12-20): a one-way-door ADR, security, cutover or floor domain floors light; other gates add their lane."""
        for g in (gates(adrTouched="changes docs/adr/0007-x.md, a one-way door"), gates(security="adds `api_keys` table")):
            self.assertTrue(any("below the floor" in e for e in plan("light", g)[1]))
        self.assertTrue(any("below the floor" in e for e in plan("light", floorDomain="money")[1]))
        p, errs = plan("light", gates(liveSurface="touches `handler.ts`"))
        self.assertEqual(errs, [])
        self.assertIn("performance-architect", {e["label"] for e in p["run"]})
        self.assertEqual(plan("light")[1], [])

    def test_floor_domains_money_tenancy_security_personal_data_floor_critical(self):
        """Restored floor (pre-b4a6814): these domains floor critical; any other floorDomain floors standard."""
        for d in ("money", "tenancy", "security", "personal-data"):
            self.assertEqual(run_dir._floor(MANIFEST, GATES_OFF, {"floorDomain": d})[0], "critical", d)
        self.assertEqual(run_dir._floor(MANIFEST, GATES_OFF, {"floorDomain": "architecture"})[0], "standard")
        self.assertEqual(run_dir.default_tier(MANIFEST, GATES_OFF, {"repo": "keel", "floorDomain": "money"}), "standard",
                         "critical is refused outside a cynap repo (R3), so the default tops out at standard")

    def test_legal_surface_forces_its_lane_at_every_tier_and_floors_nothing(self):
        g = gates(legalSurface="changes `privacy_page`")
        self.assertEqual(run_dir._floor(MANIFEST, g, {})[0], "light")
        for tier, scope in (("light", {}), ("standard", {}), ("critical", {"floorDomain": "personal-data"})):
            p, errs = plan(tier, g, **scope)
            self.assertEqual(errs, [], tier)
            self.assertIn("legal-auditor", {e["label"] for e in p["run"]}, tier)
            self.assertTrue(plan(tier, g, drop=["legal-auditor"], reasons={"legal-auditor": "not needed here"}, **scope)[1], tier)

    def test_critical_with_the_legal_gate_unfired_lists_the_lane_as_skipped(self):
        p, errs = plan("critical", floorDomain="money")
        self.assertEqual(errs, [])
        self.assertNotIn("legal-auditor", {e["label"] for e in p["run"]})
        self.assertEqual({s["label"]: s["reason"] for s in p["skipped"]}["legal-auditor"], "gate: legalSurface not fired")

    def test_money_erasure_tenancy_paths_never_plan_light(self):
        for path, cls in (("apps/backend/src/lib/assistant/credit-cap.ts", "billing-ledger"),
                          ("apps/backend/src/lib/automation/erasure-closure-model.ts", "erasure"),
                          ("apps/backend/src/lib/tenancy/org-scope.ts", "tenancy"),
                          ("apps/backend/src/lib/export/personal-data-export.ts", "personal-data")):
            with tempfile.TemporaryDirectory() as tmp:
                run, root = Path(tmp) / "run", Path(tmp) / "root"
                root.mkdir()
                frame, spec = Path(tmp) / "frame.json", Path(tmp) / "spec.md"
                frame.write_text(json.dumps({"repo": "cynap-monorepo-next", "gates": GATES_OFF, "lanePlan": {}}))
                spec.write_text(f"# Spec\nEdits `{path}`.\n")
                rc, out = call("plan", "--run", str(run), "--root", str(root), "--input", str(frame), "--spec", str(spec))
                self.assertFalse(rc == 0 and out.get("tier") == "light", (path, out))
                self.assertEqual(run_dir._floor(MANIFEST, GATES_OFF, {"specPaths": [path]}), ("critical", f"path class {cls}"), path)
                self.assertTrue(any(cls in e for e in plan("light", specPaths=[path])[1]), path)
        self.assertEqual(plan("light", specPaths=["apps/web/src/credentialed-ui/accredit.ts"])[1][:0], [])

    def test_drop_rules(self):
        self.assertTrue(plan("critical", drop=["research-auditor"], reasons={"research-auditor": "x"})[1])
        self.assertTrue(any("non-droppable" in e for e in plan("standard", drop=["frontier-judge"], reasons={"frontier-judge": "x"})[1]))
        _, errs = plan("standard", gates(security="s"), drop=["security-miner"], reasons={"security-miner": "x"})
        self.assertTrue(any("non-droppable" in e for e in errs))
        p, errs = plan("standard", drop=["edge-case-miner"], reasons={"edge-case-miner": "no edge surface"})
        self.assertEqual(errs, [])
        self.assertIn("edge-case-miner", [s["label"] for s in p["skipped"]])
        _, errs = plan("standard", gates(dependencyChange="pins `zod`"), drop=["dependency-currency"], reasons={"dependency-currency": "x"})
        self.assertTrue(any("non-droppable" in e for e in errs))

    def test_external_shape_gate_runs_live_evidence_at_any_tier(self):
        p, errs = plan("standard", gates(externalShape="asserts the `ListObjects` response body"))
        self.assertEqual(errs, [])
        self.assertIn("live-evidence-auditor", {e["label"] for e in p["run"]})
        self.assertIn("gate externalShape fired", p["laneReasons"]["live-evidence-auditor"])
        _, errs = plan("standard", gates(externalShape="`x_y`"), drop=["live-evidence-auditor"], reasons={"live-evidence-auditor": "x"})
        self.assertTrue(any("non-droppable" in e for e in errs))
        p, errs = plan("light", gates(externalShape="`x_y`"))
        self.assertEqual(errs, [])
        self.assertIn("live-evidence-auditor", {e["label"] for e in p["run"]})
        why = {s["label"]: s["reason"] for s in plan("standard")[0]["skipped"]}
        self.assertEqual(why["live-evidence-auditor"], "gate: liveSurface/externalShape not fired")

    def test_completeness_census_is_kept_from_standard_and_in_light_on_a_runtime_path(self):
        _, errs = plan("standard", drop=["completeness-reviewer"], reasons={"completeness-reviewer": "reduced round"})
        self.assertTrue(any("non-droppable at tier standard" in e for e in errs))
        self.assertNotIn("completeness-reviewer", {e["label"] for e in plan("light")[0]["run"]})
        p, errs = plan("light", runtimePath="src/worker/handler.ts")
        self.assertEqual(errs, [])
        self.assertEqual(p["laneReasons"]["completeness-reviewer"], "runtime path touched: src/worker/handler.ts")
        _, errs = plan("light", drop=["completeness-reviewer"], reasons={"completeness-reviewer": "x"}, runtimePath="src/a.ts")
        self.assertTrue(any("non-droppable" in e for e in errs))
        for bad in ({"lanes": {"disable": ["completeness-reviewer"]}}, ):
            self.assertTrue(run_dir.merge_override(MANIFEST, bad)[1], bad)
        m, _ = run_dir.merge_override(MANIFEST, {"lanes": {"retune": {"completeness-reviewer": {"profiles": ["full"]}}}})
        self.assertTrue(any("keepFrom standard" in e for e in run_dir.validate_manifest(m)))

    def test_path_floor_refuses_standard_and_light_unless_a_reason_names_the_path(self):
        paths = run_dir.spec_paths("Edit `services/billing/ledger.ts` and see https://example.com/auth/x and lib/util.ts.")
        self.assertEqual(paths, ["lib/util.ts", "services/billing/ledger.ts"])
        for tier in ("standard", "light"):
            errs = plan(tier, specPaths=paths)[1]
            self.assertTrue(any("R5" in e and "billing-ledger" in e for e in errs), tier)
        self.assertEqual(plan("standard", specPaths=paths, pathFloorReasons={"billing-ledger": "reads services/billing/ledger.ts for a label only"})[1], [])
        self.assertTrue(plan("standard", specPaths=paths, pathFloorReasons={"billing-ledger": "read-only"})[1], "a reason must name the path")
        self.assertEqual(plan("critical", specPaths=paths, floorDomain="money")[1], [])
        self.assertEqual(plan("standard", specPaths=paths, harnessOnly=True)[1], [])
        self.assertEqual(plan("standard", specPaths=["lib/util.ts", "docs/readme.md"])[1], [])

    def test_credentials_floor_keeps_credential_path_shapes(self):
        paths = (
            "demo/credentials.ts",
            "demo/credential-bundle/entry.ts",
            "demo/schemas/credentials/[credentialId]/entry.ts",
            "demo/validate-credential-receipt.test.ts",
            "demo/legacy-credentialed-session.md",
            "demo/verify_token_credential.sql",
            "demo/20260101000000_add_client_secret.sql",
            "demo/provider_client_secret.test.ts",
            "demo/client-secret-metadata.json",
            "demo/local-run-secrets.sh",
            "demo/check-secrets/entry.ts",
            "demo/secret.txt",
            "demo/SECRET-HMAC-check.mjs",
            ".secretguardignore",
            ".secretguardrc.json",
            "demo/records/src%2Fcredentials%2Fentry.ts.json",
            "demo/records/src%2Frotate-service-secrets.ts.json",
            "demo/check-kms-signing.test.ts",
            "demo/keystore.config.json",
            "demo/vault/entry.ts",
            "demo/secretary/service-secret.json",
        )
        for tier in ("standard", "light"):
            for path in paths:
                with self.subTest(tier=tier, path=path):
                    errors = plan(tier, specPaths=[path])[1]
                    self.assertTrue(any("R5" in error and "credentials-kms" in error for error in errors))

    def test_credentials_floor_ignores_secretary_names(self):
        for name in (
            "demo/secretary/entry.ts",
            "demo/secretary-appointments/settings.json",
            "demo/Secretary_appointments.sql",
            "demo/secretary.test.ts",
            "demo/records/src%2Fsecretary%2Fentry.ts.json",
            "Scheduler/Secretary",
            "Secretary/Scheduler",
        ):
            with self.subTest(name=name):
                self.assertEqual(plan("standard", specPaths=[name])[1], [])

    def test_http_session_prose_only_hits_auth_session(self):
        paths = run_dir.spec_paths("Use HTTP/session for the transport.")
        self.assertEqual(paths, ["HTTP/session"])
        errors = plan("standard", specPaths=paths)[1]
        self.assertEqual(len(errors), 1)
        self.assertIn("auth-session path(s) ['HTTP/session']", errors[0])

    def test_adr_and_dependency_lanes_run_only_when_their_gate_fired(self):
        """adr-auditor and dependency-currency are gated, not always-on (founder 2026-11-04)."""
        for tier in ("critical", "standard", "hotfix"):
            p, errs = plan(tier, floorDomain="money")
            self.assertEqual(errs, [], tier)
            labels = {e["label"] for e in p["run"]}
            self.assertFalse(labels & {"adr-auditor", "dependency-currency"}, tier)
            why = [s for s in p["skipped"] if s["label"] in ("adr-auditor", "dependency-currency")]
            self.assertEqual(sorted((s["label"], s["reason"]) for s in why),
                             [("adr-auditor", "gate: adrTouched not fired"), ("dependency-currency", "gate: dependencyChange not fired")], tier)
            g = gates(adrTouched="supersedes docs/adr/0036-x.md", dependencyChange="upgrades `@libsql/client` 0.14 -> 0.15")
            p, errs = plan(tier, g, floorDomain="money")
            self.assertEqual(errs, [], tier)
            self.assertLessEqual({"adr-auditor", "dependency-currency"}, {e["label"] for e in p["run"]}, tier)
            self.assertIn("gate dependencyChange fired", p["laneReasons"]["dependency-currency"])
        p, _ = plan("hotfix", gates(dependencyChange="pins `zod`"))
        self.assertEqual({e["label"] for e in p["run"]} & {"adr-auditor", "dependency-currency"}, {"dependency-currency"})
        _, errs = plan("standard", {**GATES_OFF, "adrTouched": {"run": True, "reason": "changes an ADR"}})
        self.assertTrue(any("must quote the evidence" in e and "adrTouched" in e for e in errs))
        p, errs = plan("light", gates(dependencyChange="pins `zod`"))
        self.assertEqual(errs, [])
        self.assertIn("dependency-currency", {e["label"] for e in p["run"]})

    def test_unknown_label_and_missing_reason_are_errors(self):
        self.assertTrue(any("unknown lane label" in e for e in plan("standard", add=["nope"], reasons={"nope": "x"})[1]))
        self.assertTrue(any("needs a reason" in e for e in plan("standard", add=["research-auditor"])[1]))

    def test_add_over_budget_is_advisory_only(self):
        p, errs = plan("light", add=["research-auditor", "adversarial-reviewer", "standard-reviewer"], reasons={"research-auditor": "a", "adversarial-reviewer": "b", "standard-reviewer": "c"})
        self.assertEqual(errs, [])
        self.assertEqual(len(p["overBudget"]), 1)

    def test_override_merge_and_validation(self):
        ov = {"lanes": {"retune": {"edge-case-miner": {"model": "sonnet"}}, "disable": ["research-auditor"],
                        "add": [{"label": "pii-check", "agentType": "general-purpose", "model": "sonnet", "prompt": None,
                                 "brief": "b {{SPEC_PATH}}", "profiles": ["standard"], "gate": None, "idPrefix": "PII", "tags": []}]},
              "tiers": {"standard": {"budget": {"maxLanes": 9}}}}
        m, errs = run_dir.merge_override(MANIFEST, ov)
        self.assertEqual((errs, run_dir.validate_manifest(m)), ([], []))
        self.assertEqual(m["tiers"]["standard"]["budget"]["maxLanes"], 9)
        self.assertNotIn("research-auditor", [e["label"] for e in m["lanes"]])
        self.assertIn("PII", [e["idPrefix"] for e in m["lanes"]])
        self.assertEqual(MANIFEST["tiers"]["standard"]["budget"]["maxLanes"], 13, "the default must not be mutated")
        for bad in ({"lanes": {"disable": ["frontier-judge"]}}, {"lanes": {"disable": ["security-miner"]}},
                    {"lanes": {"retune": {"edge-case-miner": {"gate": "security"}}}}, {"bogus": 1},
                    {"lanes": {"add": [{"label": "edge-case-miner"}]}}):
            self.assertTrue(run_dir.merge_override(MANIFEST, bad)[1], bad)
        for label in [e["label"] for e in MANIFEST["lanes"] if "security" in e.get("tags", [])]:
            m3, _ = run_dir.merge_override(MANIFEST, {"lanes": {"retune": {label: {"model": "sonnet"}}}})
            self.assertTrue(any(label in e and "opus" in e for e in run_dir.validate_manifest(m3)), "security never runs below opus")
        m4, _ = run_dir.merge_override(MANIFEST, {"lanes": {"add": [{**ov["lanes"]["add"][0], "label": "old-shape", "kind": "claude", "idPrefix": "OLD"}]}})
        self.assertTrue(any("old-shape: unknown lane key(s) ['kind']" in e for e in run_dir.validate_manifest(m4)))
        m2, _ = run_dir.merge_override(MANIFEST, {"lanes": {"retune": {"frontier-judge": {"profiles": ["full"]}}}})
        self.assertTrue(any("floor lane" in e for e in run_dir.validate_manifest(m2)))

    def test_plan_command_writes_manifest_plan_and_scopes_the_falsifier(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = Path(tmp) / "run", Path(tmp) / "root"
            (root / ".claude").mkdir(parents=True)
            (root / ".claude" / "spec-review.lanes.json").write_text(json.dumps({"tiers": {"standard": {"budget": {"maxLanes": 3}}}}))
            frame = Path(tmp) / "frame.json"
            frame.write_text(json.dumps({"repo": "cynap-monorepo-next", "gates": GATES_OFF, "lanePlan": {"tier": "standard", "add": [], "drop": [], "reasons": {}}}))
            spec = Path(tmp) / "spec.md"
            spec.write_text("# Spec\nTouches lib/util.ts only.\n")
            self.assertEqual(call("plan", "--run", str(run), "--root", str(root), "--input", str(frame))[0], 1, "--spec is required")
            rc, out = call("plan", "--run", str(run), "--root", str(root), "--input", str(frame), "--spec", str(spec))
            self.assertEqual(rc, 0, out)
            self.assertEqual(len(out["files"]), 2)
            self.assertEqual(out["budget"]["maxLanes"], 3)
            self.assertTrue(out["overBudget"])
            self.assertEqual(run_dir.falsifier_severities(run), ("CRITICAL",))
            self.assertEqual(run_dir.load_manifest(run)["tiers"]["standard"]["budget"]["maxLanes"], 3)
            frame.write_text(json.dumps({"repo": "keel", "gates": GATES_OFF, "lanePlan": {"add": [], "drop": [], "reasons": {}}}))
            rc, out = call("plan", "--run", str(run), "--root", str(root), "--input", str(frame), "--spec", str(spec))
            self.assertEqual((rc, out["tier"]), (0, "light"), "D3: no tier and no floor gate -> light")
            self.assertEqual(run_dir.read_json(run / "plan.json")["lanePlan"]["tier"], "light")
            frame.write_text(json.dumps({"repo": "keel", "gates": gates(security="adds `api_keys` table"), "lanePlan": {}}))
            self.assertEqual(call("plan", "--run", str(run), "--root", str(root), "--input", str(frame), "--spec", str(spec))[1]["tier"], "standard")
            frame.write_text(json.dumps({"gates": GATES_OFF, "lanePlan": {"tier": "bogus"}}))
            self.assertEqual(call("plan", "--run", str(run), "--root", str(root), "--input", str(frame), "--spec", str(spec))[0], 1)

    def test_plan_fails_closed_on_adrs_without_a_one_way_door_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, root = Path(tmp) / "run", Path(tmp) / "root"
            (root / "docs" / "adr").mkdir(parents=True)
            frame, spec = Path(tmp) / "frame.json", Path(tmp) / "spec.md"
            frame.write_text(json.dumps({"repo": "keel", "gates": GATES_OFF, "lanePlan": {}}))
            spec.write_text("# Spec\nTouches lib/util.ts only.\n")
            argv = ("plan", "--run", str(run), "--root", str(root), "--input", str(frame), "--spec", str(spec))
            rc, out = call(*argv)
            self.assertEqual(rc, 1)
            self.assertTrue(any("no one-way-door list at docs/agents/one-way-doors.md" in e for e in out["errors"]), out)
            (root / "AGENTS.md").write_text("## Agent skills\n- One-way doors: `docs/law/doors.md`\n")
            (root / "docs" / "agents").mkdir()
            (root / "docs" / "agents" / "one-way-doors.md").write_text("- 0100\n")
            rc, out = call(*argv)
            self.assertTrue(rc == 1 and any("docs/law/doors.md" in e for e in out["errors"]), "the AGENTS.md pointer wins")
            (root / "docs" / "law").mkdir()
            (root / "docs" / "law" / "doors.md").write_text("- 0100\n- numbered PLATFORM-INVARIANTS\n")
            self.assertEqual(call(*argv)[0], 0)

    def test_adr_auditor_is_advisory_in_light_and_a_gate_when_adr_touched(self):
        self.assertIn("adr-auditor", {e["label"] for e in plan("light")[0]["run"]})
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            (run / "plan.json").write_text(json.dumps({"gates": GATES_OFF}))
            (run / "envelopes" / "adr-auditor.json").write_text(json.dumps({"lane": "adr-auditor", "answered_questions": [], "findings": [], "founder_approval_needed": True}))
            self.assertEqual(run_dir.hard_stop_reasons(run, {"adr-auditor"}), [], "advisory never stops the review")
            self.assertIn("Mode: ADVISORY", run_dir.ADR_ADVISORY_MODE)
            (run / "plan.json").write_text(json.dumps({"gates": gates(adrTouched="changes docs/adr/0100-x.md, a one-way door")}))
            self.assertEqual(run_dir.hard_stop_reasons(run, {"adr-auditor"}), ["adr"])
            (run / "plan.json").unlink()
            self.assertEqual(run_dir.hard_stop_reasons(run, {"adr-auditor"}), ["adr"], "no plan.json: fail closed")

    def test_scoped_findings_follow_the_tier(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            (run / "envelopes" / "edge-case-miner.json").write_text(json.dumps({"lane": "edge-case-miner", "answered_questions": [],
                "findings": [{"id": "EC-1", "severity": "CRITICAL", "title": "a"}, {"id": "EC-2", "severity": "MAJOR", "title": "b"}]}))
            ids = lambda scoped: [f["id"] for f in run_dir.all_critical_major(run, ["edge-case-miner"], scoped=scoped)]
            self.assertEqual(ids(True), ["EC-1", "EC-2"], "no plan.json: full scope")
            (run / "plan.json").write_text(json.dumps({"budget": {"falsifier": "critical"}}))
            self.assertEqual((ids(True), ids(False)), (["EC-1"], ["EC-1", "EC-2"]))
            (run / "plan.json").write_text(json.dumps({"budget": {"falsifier": "off"}}))
            self.assertEqual(ids(True), [])
            # The merge is NOT scoped: falsifier off still owes F-N units over every CRITICAL/MAJOR id.
            rc, out = call("merge-check", "--run", str(run), "--lanes", "edge-case-miner")
            self.assertEqual((rc, out["totalIds"]), (1, 2), out)
            self.assertIn("EC-2", (run / "merge-index.txt").read_text())


class TemplateTests(unittest.TestCase):
    def test_every_template_fills_to_zero_placeholders(self):
        for e in run_dir.all_entries(MANIFEST):
            if not e.get("prompt"):
                continue
            body = run_dir.extract_body((PROMPTS / e["prompt"]).read_text())
            self.assertTrue(body.strip(), e["label"])
            left = run_dir.find_placeholders(run_dir.fill(body, ALL_VALUES))
            self.assertEqual(left, [], f"{e['label']}: unknown placeholder survives filling")

    def test_unfilled_placeholders_are_detected(self):
        self.assertEqual(run_dir.find_placeholders("a {{SPEC_PATH}} b"), ["{{SPEC_PATH}}"])
        self.assertTrue(run_dir.find_placeholders("see <FOCUS_TEXT_FROM_COORDINATOR_IF_ANY> here"))
        self.assertTrue(run_dir.find_placeholders("at <RELATIVE_SPEC_PATH>"))
        self.assertEqual(run_dir.find_placeholders("after <PR N> lands, `{x}` ok"), [])

    def test_templates_have_no_heredoc_pattern(self):
        for e in MANIFEST["lanes"]:
            if e.get("prompt"):
                text = (PROMPTS / e["prompt"]).read_text()
                self.assertNotIn("<<'PROMPT'", text)
                self.assertNotIn("cat >", text)


class AssignmentTests(unittest.TestCase):
    def lanes(self, *labels):
        return [run_dir.entry_by_label(MANIFEST, l) for l in labels]

    def test_tag_match_and_fallback(self):
        qs = [{"id": "Q1", "lane": "edge-case", "text": "a"}, {"id": "Q2", "lane": "weird", "text": "b"},
              {"id": "Q3", "lane": "adversarial", "text": "c"}]
        out = run_dir.assign_questions(qs, self.lanes("edge-case-miner", "adversarial-reviewer", "frontier-judge"))
        self.assertEqual([q["id"] for q in out["edge-case-miner"]], ["Q1"])
        self.assertEqual([q["id"] for q in out["frontier-judge"]], ["Q2", "Q3"])
        self.assertEqual([q["id"] for q in out["adversarial-reviewer"]], ["Q3"])

    def test_skipped_lane_questions_fall_back_to_frontier(self):
        qs = [{"id": "Q1", "lane": "security", "text": "a"}]
        out = run_dir.assign_questions(qs, self.lanes("codebase-verifier", "frontier-judge"))
        self.assertEqual([q["id"] for q in out["frontier-judge"]], ["Q1"])

    def test_no_owner_is_an_error(self):
        with self.assertRaises(run_dir.StageError):
            run_dir.assign_questions([{"id": "Q1", "lane": "security", "text": "a"}], self.lanes("codebase-verifier"))


class LanesCommandTests(unittest.TestCase):
    FULL = ("completeness-reviewer,codebase-verifier,architecture-auditor,adr-auditor,legal-auditor,provider-fit-auditor,edge-case-miner,"
            "security-miner,observability-auditor,spec-drift-scout,standard-reviewer,adversarial-reviewer,research-auditor,frontier-judge")

    def test_full_set_materializes_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            rc, out = call("lanes", "--run", str(run), "--spec", "docs/specs/x.md", "--lanes", self.FULL)
            self.assertEqual(rc, 0, out)
            self.assertEqual(sorted(out["lanes"]), sorted(self.FULL.split(",")))
            for label in out["lanes"]:
                text = (run / "prompts" / f"{label}.md").read_text()
                self.assertTrue(text.startswith(f"ROLE: {label}\n"), label)
                self.assertEqual(run_dir.find_placeholders(text), [], label)
                self.assertIn("Run contract", text)
                self.assertNotIn("LEARNINGS", text, f"{label}: review lanes must not be handed LEARNINGS")
            assigned = {q for qs in out["assignments"].values() for q in qs}
            self.assertEqual(assigned, {"Q1", "Q2", "Q3", "Q4"}, "every question is owned by some lane")
            self.assertIn("Q4", out["assignments"]["frontier-judge"])
            self.assertIn("Q1 [edge-case]: what about max+1?", (run / "prompts" / "edge-case-miner.md").read_text())
            adv = (run / "prompts" / "adversarial-reviewer.md").read_text()
            self.assertIn("Q3 [adversarial]: race on retry?", adv)

    def test_missing_dossier_fails_the_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            (run / "dossier.md").write_text("tiny")
            rc, out = call("lanes", "--run", str(run), "--spec", "s.md", "--lanes", "codebase-verifier,frontier-judge")
            self.assertEqual(rc, 1)
            self.assertIn("dossier.md", out["errors"][0])

    def test_a_run_planned_by_another_lane_format_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            old = {**MANIFEST, "lanes": [{**e, "kind": "old"} for e in MANIFEST["lanes"]]}
            (run / "manifest.json").write_text(json.dumps(old))
            for cmd in (("lanes", "--spec", "s.md"), ("check-envelopes",), ("merge-check",)):
                with self.subTest(cmd=cmd[0]):
                    rc, out = call(cmd[0], "--run", str(run), *cmd[1:], "--lanes", "codebase-verifier")
                    self.assertEqual(rc, 1)
                    self.assertIn("different lane format", out["errors"][0])
                    self.assertIn("without --prior", out["errors"][0])


class MinerErrorTests(unittest.TestCase):
    def test_miners_are_graded_by_their_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            err = lambda: run_dir.miner_error(run, "context-dossier-miner")
            (run / "dossier.md").write_text("x" * 2000)
            self.assertIsNotNone(run_dir.miner_error(run, "design-decisions-extractor"))
            (run / "questions.json").write_text("{not json")
            self.assertIsNotNone(err(), "malformed questions")
            (run / "questions.json").unlink()
            self.assertIsNotNone(err(), "missing questions")
            (run / "dossier.md").write_text("stub")
            self.assertIn("dossier.md", err())


def envelope(run, label, findings, answered):
    (Path(run) / "envelopes" / f"{label}.json").write_text(json.dumps(
        {"lane": label, "verdict": "", "answered_questions": answered,
         "findings": [{"id": i, "severity": s, "title": "t " + i} for i, s in findings]}))


class EnvelopeAndReportTests(unittest.TestCase):
    def test_coverage_gap_fails_for_every_lane(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            call("lanes", "--run", str(run), "--spec", "s.md", "--lanes", "edge-case-miner,adversarial-reviewer,frontier-judge")
            envelope(run, "edge-case-miner", [("EC-1", "CRITICAL")], [])
            envelope(run, "adversarial-reviewer", [], [])
            rc, out = call("check-envelopes", "--run", str(run), "--lanes", "edge-case-miner,adversarial-reviewer")
            self.assertEqual(rc, 1)
            self.assertEqual(out["unanswered"], {"edge-case-miner": ["Q1"], "adversarial-reviewer": ["Q3"]})

    def test_duplicate_ids_and_bad_severity_are_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            envelope(run, "edge-case-miner", [("X-1", "MAJOR")], ["Q1"])
            envelope(run, "security-miner", [("X-1", "MAJOR")], ["Q2"])
            envelope(run, "codebase-verifier", [("CB-1", "HIGH")], [])
            rc, out = call("check-envelopes", "--run", str(run), "--lanes", "edge-case-miner,security-miner,codebase-verifier")
            self.assertEqual(rc, 1)
            self.assertEqual(len(out["invalid"]), 2)

    def _merge(self, run, clusters, lanes):
        (run / "merged.raw.json").write_text(json.dumps(clusters))
        return call("merge-check", "--run", str(run), "--lanes", lanes)

    def test_merge_check_lists_ids_when_merger_has_not_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            envelope(run, "edge-case-miner", [("EC-1", "CRITICAL"), ("EC-2", "MINOR")], ["Q1"])
            rc, out = call("merge-check", "--run", str(run), "--lanes", "edge-case-miner")
            self.assertEqual(rc, 1)
            self.assertNotIn("ids", out)
            lines = open(out["indexPath"]).read().splitlines()
            self.assertEqual(len(lines), 1)
            self.assertIn("EC-1 [edge-case-miner, CRITICAL]", lines[0])

    def test_merge_check_rejects_gaps_and_double_membership(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            envelope(run, "edge-case-miner", [("EC-1", "CRITICAL"), ("EC-2", "MAJOR")], ["Q1"])
            envelope(run, "frontier-judge", [("AST-1", "MAJOR")], [])
            rc, out = self._merge(run, [{"members": ["EC-1", "AST-1"]}, {"members": ["AST-1"]}], "edge-case-miner,frontier-judge")
            self.assertEqual(rc, 1)
            text = " ".join(out["errors"])
            self.assertIn("AST-1 is already in F-1", text)
            self.assertIn("EC-2", text)
            self.assertFalse((run / "merged.json").exists())

    def test_falsify_plan_batches_units_and_verdicts_fan_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            envelope(run, "edge-case-miner", [("EC-1", "MAJOR"), ("EC-2", "MINOR")], ["Q1"])
            envelope(run, "research-auditor", [("ELV-1", "ELEVATE")], [])
            envelope(run, "frontier-judge", [("AST-1", "CRITICAL"), ("AST-2", "MAJOR")], [])
            lanes = "edge-case-miner,research-auditor,frontier-judge"
            rc, out = self._merge(run, [{"title": "same defect", "seam": "schema-apply.ts", "members": ["EC-1", "AST-1"]}, {"members": ["AST-2"]}], lanes)
            self.assertEqual(rc, 0, out)
            self.assertEqual((out["totalIds"], out["clusters"]), (3, 2))
            units = json.loads((run / "merged.json").read_text())["units"]
            self.assertEqual(units[0]["severity"], "CRITICAL")
            rc, out = call("falsify-plan", "--run", str(run), "--spec", "s.md", "--lanes", lanes)
            self.assertEqual(rc, 0, out)
            self.assertEqual((out["totalUnits"], out["totalIds"]), (2, 3))
            self.assertEqual(sorted(i for b in out["plan"] for i in b["ids"]), ["F-1", "F-2"])
            texts = [Path(b["prompt"]).read_text() for b in out["plan"]]
            for text in texts:
                self.assertTrue(text.startswith("ROLE: finding-falsifier\n"))
                self.assertEqual(run_dir.find_placeholders(text), [])
            self.assertTrue(any("EC-1 in" in x and "AST-1 in" in x for x in texts))
            (run / "falsifiers").mkdir(exist_ok=True)
            (run / "falsifiers" / "F-1.json").write_text(json.dumps({"id": "F-1", "verdict": "REFUTED", "evidence": "x"}))
            rc, out = call("summary", "--run", str(run), "--lanes", lanes)
            self.assertEqual(out["missingVerdicts"], ["F-2"])
            self.assertEqual((out["falsifierDispatched"], out["refuted"]), (2, 2))
            (run / "falsifiers" / "F-2.json").write_text(json.dumps({"id": "F-2", "verdict": "SURVIVES", "evidence": "x"}))
            (run / "falsifiers" / "AST-1.json").write_text(json.dumps({"id": "AST-1", "verdict": "SURVIVES", "evidence": "member differs"}))
            rc, out = call("summary", "--run", str(run), "--lanes", lanes)
            self.assertEqual((out["missingVerdicts"], out["refuted"]), ([], 1), "member override beats its unit verdict")

    def test_ledger_row_goes_to_the_caller_path_only_and_is_idempotent(self):
        lanes = "edge-case-miner"
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "run").mkdir()
            run = make_run(Path(tmp) / "run")
            envelope(run, lanes, [("F-1", "CRITICAL"), ("F-2", "MAJOR"), ("F-3", "MAJOR"), ("F-4", "MAJOR")], [])
            call("merge-check", "--run", str(run), "--lanes", lanes)
            for fid, verdict in (("F-1", "REFUTED"), ("F-2", "SURVIVES"), ("F-3", "SURVIVES-BUT-FIX-REJECTED"),
                                 ("F-4", "NEEDS-LIVE-EVIDENCE")):
                (run / "falsifiers" / f"{fid}.json").write_text(json.dumps({"id": fid, "verdict": verdict, "evidence": "x"}))
            rc, out = call("ledger", "--run", str(run), "--lanes", lanes)
            self.assertEqual(rc, 1, "no path and no env var must refuse, never guess a location")
            self.assertIn("no ledger path", out["errors"][0])
            ledger = Path(tmp) / "nested" / "ledger.jsonl"
            rc, out = call("ledger", "--run", str(run), "--lanes", lanes, "--spec", "s.md", "--path", str(ledger))
            self.assertEqual(rc, 0, out)
            self.assertEqual({k: out["row"][k] for k in ("spec", "dispatched", "refuted", "survives", "fix_rejected", "needs_live")},
                             {"spec": "s.md", "dispatched": 4, "refuted": 1, "survives": 1, "fix_rejected": 1, "needs_live": 1})
            call("ledger", "--run", str(run), "--lanes", lanes, "--spec", "s.md", "--path", str(ledger))
            rows = [json.loads(l) for l in ledger.read_text().splitlines()]
            self.assertEqual(len(rows), 1, "a retried stage must not double-count a run")
            self.assertEqual(set(rows[0]), {"date", "spec", "dispatched", "refuted", "survives", "fix_rejected", "needs_live"})

    def test_ledger_path_can_come_from_the_environment(self):
        lanes = "edge-case-miner"
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "run").mkdir()
            run = make_run(Path(tmp) / "run")
            envelope(run, lanes, [("F-1", "CRITICAL")], [])
            call("merge-check", "--run", str(run), "--lanes", lanes)
            ledger = Path(tmp) / "env.jsonl"
            with mock.patch.dict("os.environ", {"SPEC_REVIEW_LEDGER": str(ledger)}):
                rc, out = call("ledger", "--run", str(run), "--lanes", lanes)
            self.assertEqual(rc, 0, out)
            self.assertTrue(ledger.is_file())

    def test_falsify_plan_requires_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            envelope(run, "edge-case-miner", [("EC-1", "CRITICAL")], [])
            rc, out = call("falsify-plan", "--run", str(run), "--spec", "s.md", "--lanes", "edge-case-miner")
            self.assertEqual(rc, 1)
            self.assertIn("merge-check", out["errors"][0])

    def test_dry_plan_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            envelope(run, "edge-case-miner", [("EC-1", "CRITICAL")], [])
            self._merge(run, [{"members": ["EC-1"]}], "edge-case-miner")
            rc, out = call("falsify-plan", "--run", str(run), "--spec", "s.md", "--lanes", "edge-case-miner", "--dry")
            self.assertEqual(rc, 0)
            self.assertEqual(list((run / "prompts").glob("falsifier-*")), [])


class BatchingTests(unittest.TestCase):
    def U(self, i, seam=""):
        return {"id": i, "severity": "MAJOR", "title": "t", "seam": seam, "members": [i], "cites": []}

    def test_batches_capped_cover_each_unit_once(self):
        units = [self.U(f"F-{i}", f"seam{i % 9}") for i in range(40)]
        batches = run_dir.plan_batches(units, 6)
        self.assertLessEqual(len(batches), 6)
        flat = [i for b in batches for i in b["ids"]]
        self.assertEqual(sorted(flat), sorted(u["id"] for u in units))
        self.assertEqual(len(flat), len(set(flat)))

    def test_same_seam_stays_together_while_it_fits(self):
        units = [self.U("F-1", "schema.json"), self.U("F-2", "schema.json"), self.U("F-3", "other")]
        batches = run_dir.plan_batches(units, 6)
        self.assertIn(["F-1", "F-2"], [sorted(b["ids"])[:2] for b in batches if "F-1" in b["ids"]])

    def test_max_batches_must_be_positive(self):
        with self.assertRaises(run_dir.StageError):
            run_dir.plan_batches([self.U("F-1")], 0)


    def _report(self, extra=""):
        return ("## Spec Review - Final Report\n\n" + ABOUT + "### Falsifier wave: 2 dispatched over 2 CRITICAL/MAJOR — 1 REFUTED, 1 SURVIVES.\n\n"
                "### Lane manifest\n| edge-case-miner | run | x |\n| security-miner | SKIPPED (gate: no authz surface) | - |\n| frontier-judge | run | x |\n\n"
                "### Edge Cases\n| EC-ID | E | B | Spec Coverage | R | Severity |\n|---|---|---|---|---|---|\n"
                "| EC-1 | w | m | MISSING | fix | CRITICAL | SURVIVES\n\n"
                "### Consensus Issues\n1. [F-1] [MAJOR] frontier risk (AST-1) REFUTED by falsifier\n" + extra
                + "\n" + "### Cut from this spec\n- bulk import -> dropped\n\n" + "### Carried obligations\n| ID | Obligation | Proof |\n|---|---|---|\n| EC-1 | cap holds | test: `rejects_max_plus_one` |\n\n" + "x" * 400)

    def test_check_report_passes_then_catches_missing_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            envelope(run, "edge-case-miner", [("EC-1", "CRITICAL")], ["Q1"])
            envelope(run, "frontier-judge", [("AST-1", "MAJOR")], [])
            (run / "falsifiers" / "EC-1.json").write_text(json.dumps({"id": "EC-1", "verdict": "SURVIVES", "evidence": "e"}))
            (run / "falsifiers" / "AST-1.json").write_text(json.dumps({"id": "AST-1", "verdict": "REFUTED", "evidence": "e"}))
            (run / "review-report.md").write_text(self._report())
            flags = ["--run", str(run), "--lanes", "edge-case-miner,frontier-judge", "--manifest", "edge-case-miner,security-miner,frontier-judge",
                     "--skipped", "security-miner"]
            rc, out = call("check-report", *flags)
            self.assertEqual(rc, 0, out)
            (run / "review-report.md").write_text(self._report().replace("AST-1", "AST-9"))
            rc, out = call("check-report", *flags)
            self.assertEqual(rc, 1)
            self.assertTrue(any("AST-1" in e for e in out["errors"]))

    def test_check_report_requires_every_system1_id_and_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            envelope(run, "frontier-judge", [], [])
            env = {"lane": "system1-elevation", "verdict": "", "answered_questions": [],
                   "findings": [{"id": "S1-1", "severity": "ELEVATE", "title": "t"}],
                   "research_handoffs": [{"id": "S1-H1", "question": "q"}]}
            (run / "envelopes" / "system1-elevation.json").write_text(json.dumps(env))
            body = ("## Spec Review - Final Report\n\n" + ABOUT + "### Falsifier wave: 0 dispatched over 0 CRITICAL/MAJOR — 0 REFUTED, 0 SURVIVES.\n\n"
                    "### Lane manifest\n| system1-elevation | run | x |\n| frontier-judge | run | x |\n\n"
                    "### System 1 Intelligence\n- [S1-1] [ELEVATE] x\n- [S1-H1] q\n\n" + "### Cut from this spec\n- bulk import -> dropped\n\n" + "x" * 400)
            flags = ["--run", str(run), "--lanes", "system1-elevation,frontier-judge", "--manifest", "system1-elevation,frontier-judge", "--skipped", ""]
            (run / "review-report.md").write_text(body)
            rc, out = call("check-report", *flags)
            self.assertEqual(rc, 0, out)
            (run / "review-report.md").write_text(body.replace("[S1-H1]", "[hand-off]"))
            rc, out = call("check-report", *flags)
            self.assertEqual(rc, 1)
            self.assertTrue(any("S1-H1" in e for e in out["errors"]), out)

    def test_run_contract_carries_lane_severities_and_handoffs(self):
        e = run_dir.entry_by_label(MANIFEST, "system1-elevation")
        text = run_dir.run_contract("/r", e, [])
        self.assertIn('"severity": "CRITICAL|MAJOR|MINOR|ELEVATE"', text)
        self.assertIn('"research_handoffs": [{"id": "S1-H1"', text)
        plain = run_dir.run_contract("/r", run_dir.entry_by_label(MANIFEST, "edge-case-miner"), [])
        self.assertIn('"severity": "CRITICAL|MAJOR|MINOR"', plain)
        self.assertNotIn("research_handoffs", plain)

    def test_check_report_rejects_unlisted_lane_and_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            envelope(run, "frontier-judge", [], [])
            (run / "review-report.md").write_text("### Falsifier wave: 0 dispatched over 0 CRITICAL/MAJOR — 0 REFUTED, 0 SURVIVES.\n{{LEFTOVER}} frontier-judge\n" + "x" * 500)
            rc, out = call("check-report", "--run", str(run), "--lanes", "frontier-judge", "--manifest", "frontier-judge,edge-case-miner", "--skipped", "")
            self.assertEqual(rc, 1)
            joined = " ".join(out["errors"])
            self.assertIn("edge-case-miner is not listed", joined)
            self.assertIn("unfilled placeholders", joined)

    def test_missing_frontier_envelope_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            (run / "review-report.md").write_text("### Falsifier wave: 0 dispatched over 0 CRITICAL/MAJOR — 0 REFUTED, 0 SURVIVES.\n" + "x" * 500)
            rc, out = call("check-report", "--run", str(run), "--lanes", "", "--manifest", "", "--skipped", "")
            self.assertTrue(any("frontier-judge" in e for e in out["errors"]))

    def test_summary_hard_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            envelope(run, "adr-auditor", [("ADR-1", "CRITICAL")], [])
            data = json.loads((run / "envelopes" / "adr-auditor.json").read_text())
            data.update({"founder_approval_needed": True, "founder_approval_marker_present": False})
            (run / "envelopes" / "adr-auditor.json").write_text(json.dumps(data))
            rc, out = call("summary", "--run", str(run), "--lanes", "adr-auditor")
            self.assertTrue(out["hardStop"])
            self.assertEqual(out["hardStopReasons"], ["adr"])
            self.assertEqual(out["raw"]["CRITICAL"], 1)
            self.assertEqual(out["missingVerdicts"], ["ADR-1"])

    def legal_summary(self, extra, findings=(), planned="legal-auditor", write=True, verdict=None):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            if write:
                envelope(run, "legal-auditor", list(findings), [])
                path = run / "envelopes" / "legal-auditor.json"
                path.write_text(json.dumps({**json.loads(path.read_text()), **extra}))
            if verdict:
                (run / "merged.json").write_text(json.dumps({"units": [{"id": "F-1", "severity": "CRITICAL", "title": "t", "seam": "",
                                                                       "members": ["LEG-1"], "lanes": ["legal-auditor"], "falsify": True}]}))
                (run / "falsifiers" / "F-1.json").write_text(json.dumps({"id": "F-1", "verdict": verdict, "evidence": "e"}))
            lanes = "legal-auditor" if write else ""
            return call("summary", "--run", str(run), "--lanes", lanes, "--planned", planned)[1]

    READ = {"register_found": True, "sources_read": ["docs/terms.md"]}

    def test_only_an_unrefuted_harm_stops(self):
        for findings, verdict, reasons in (([("LEG-1", "CRITICAL")], None, ["legal"]), ([("LEG-1", "CRITICAL")], "SURVIVES", ["legal"]),
                                           ([("LEG-1", "CRITICAL")], "REFUTED", []),
                                           ([("LEG-1", "MAJOR")], None, []), ([("LEG-1", "MINOR")], None, [])):
            with self.subTest(findings=findings, verdict=verdict):
                out = self.legal_summary(self.READ, findings, verdict=verdict)
                self.assertEqual((out["hardStop"], out["hardStopReasons"]), (bool(reasons), reasons))

    def test_a_founder_approval_marker_does_not_clear_a_harm(self):
        out = self.legal_summary({**self.READ, "founder_approval_marker_present": True}, [("LEG-1", "CRITICAL")])
        self.assertEqual(out["hardStopReasons"], ["legal"])

    def test_planned_legal_lane_with_no_envelope_is_a_stop_reason(self):
        out = self.legal_summary({}, write=False)
        self.assertEqual((out["hardStop"], out["hardStopReasons"]), (True, ["legal-auditor-envelope-missing"]))

    def test_clean_legal_verdict_that_read_nothing_is_rejected(self):
        out = self.legal_summary({"register_found": True, "sources_read": []})
        self.assertEqual(out["hardStopReasons"], ["legal-auditor-read-no-sources"])

    def test_no_register_receipt_is_not_a_stop(self):
        out = self.legal_summary({"register_found": False, "sources_read": []}, [("LEG-1", "CAUTION")])
        self.assertEqual((out["hardStop"], out["hardStopReasons"]), (False, []))

    def test_unplanned_gate_lanes_are_not_demanded(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            envelope(run, "edge-case-miner", [], [])
            out = call("summary", "--run", str(run), "--lanes", "edge-case-miner", "--planned", "edge-case-miner")[1]
            self.assertEqual((out["hardStop"], out["hardStopReasons"]), (False, []))

    def test_fired_adr_gate_plans_the_lane_and_an_unapproved_adr_change_still_stops(self):
        """Gating adr-auditor must not weaken the ADR hard stop once adrTouched fired."""
        p, errs = plan("standard", gates(adrTouched="supersedes docs/adr/0036-x.md"))
        self.assertEqual(errs, [])
        planned = ",".join(e["label"] for e in p["run"])
        self.assertIn("adr-auditor", planned)
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            out = call("summary", "--run", str(run), "--lanes", "edge-case-miner", "--planned", planned)[1]
            self.assertIn("adr-auditor-envelope-missing", out["hardStopReasons"])
            envelope(run, "adr-auditor", [("ADR-1", "CRITICAL")], [])
            data = json.loads((run / "envelopes" / "adr-auditor.json").read_text())
            data.update(founder_approval_needed=True, founder_approval_marker_present=False)
            (run / "envelopes" / "adr-auditor.json").write_text(json.dumps(data))
            out = call("summary", "--run", str(run), "--lanes", "adr-auditor", "--planned", planned)[1]
            self.assertEqual((out["hardStop"], out["hardStopReasons"]), (True, ["adr"]))

    def test_adr_and_legal_stop_together(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            for label, extra in (("adr-auditor", {"founder_approval_needed": True}),
                                 ("legal-auditor", {"register_found": True, "sources_read": ["a.md"]})):
                envelope(run, label, [("LEG-1", "CRITICAL")] if label == "legal-auditor" else [], [])
                path = run / "envelopes" / f"{label}.json"
                path.write_text(json.dumps({**json.loads(path.read_text()), **extra}))
            out = call("summary", "--run", str(run), "--lanes", "adr-auditor,legal-auditor", "--planned", "adr-auditor,legal-auditor")[1]
            self.assertEqual(out["hardStopReasons"], ["adr", "legal"])


class DriftBriefTests(unittest.TestCase):
    def test_investigator_briefs_use_pointers_and_cap_at_five(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            scout = {"lane": "spec-drift-scout", "answered_questions": [], "findings": [],
                     "drift_investigations": [{"drift_id": f"DRIFT-{i}", "narrow_question": f"does {i} collide?"} for i in range(1, 8)]}
            (run / "envelopes" / "spec-drift-scout.json").write_text(json.dumps(scout))
            rc, out = call("drift-briefs", "--run", str(run), "--spec", "s.md")
            self.assertEqual(rc, 0, out)
            self.assertEqual(len(out["briefs"]), 5)
            self.assertEqual(out["dropped"], 2)
            text = (run / "prompts" / "spec-drift-investigator-DRIFT-1.md").read_text()
            self.assertTrue(text.startswith("ROLE: spec-drift-investigator\n"))
            self.assertEqual(run_dir.find_placeholders(text), [])
            self.assertIn("DI-1", text)


def ceiling_run(tmp, tier, spec_text="# S\nTouches lib/util.ts only.\n", g=None, add=(), drop=(), reasons=None, override=None, **scope):
    run, root = Path(tmp) / "run", Path(tmp) / "root"
    (root / ".claude").mkdir(parents=True, exist_ok=True)
    if override:
        (root / ".claude" / "spec-review.lanes.json").write_text(json.dumps(override))
    spec = Path(tmp) / "spec.md"
    spec.write_text(spec_text)
    frame = Path(tmp) / "frame.json"
    frame.write_text(json.dumps({"repo": "cynap-monorepo-next", **scope, "gates": g or GATES_OFF,
                                 "lanePlan": {"tier": tier, "add": list(add), "drop": list(drop), "reasons": reasons or {}}}))
    rc, out = call("plan", "--run", str(run), "--root", str(root), "--input", str(frame), "--spec", str(spec))
    assert rc == 0, out
    return run, spec


def labels(plan):
    return [e["label"] for e in plan["run"]]


class ApplyCeilingTests(unittest.TestCase):
    """spec sessions-to-chips/specs/2026-11-30-spec-review-admission-check.md §5."""

    def test_apply_ceiling_never_lowers_below_a_fired_gate_floor(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, spec = ceiling_run(tmp, "standard", g=gates(cutover="backfills `orders.total` and flips a flag"))
            p = run_dir.apply_ceiling(run, {"review_tier": "light"}, spec, "adm-20261129-aaaaaa")
            c = p["ceiling"]
            self.assertEqual((p["tier"], c["tier_before"], c["tier_after"], c["from_id"]), ("standard", "standard", "standard", "adm-20261129-aaaaaa"))
            self.assertEqual(c["floor_reason"], "floor standard: gate cutover fired")
            self.assertIn("cutover-architect", labels(p))
            self.assertEqual(run_dir.read_json(run / "plan.json")["ceiling"], c)

    def test_apply_ceiling_never_lowers_below_an_unwaived_path_floor(self):
        text = "# S\nEdits services/billing/ledger.ts.\n"
        with tempfile.TemporaryDirectory() as tmp:
            run, spec = ceiling_run(tmp, "critical", text, floorDomain="money")
            p = run_dir.apply_ceiling(run, {"review_tier": "light"}, spec)
            self.assertEqual((p["tier"], p["ceiling"]["floor_reason"]), ("critical", "floor critical: path class billing-ledger"))
        with tempfile.TemporaryDirectory() as tmp:
            run, spec = ceiling_run(tmp, "critical", text, floorDomain="money",
                                    pathFloorReasons={"billing-ledger": "reads services/billing/ledger.ts for a label only"})
            p = run_dir.apply_ceiling(run, {"review_tier": "light"}, spec)
            self.assertEqual((p["tier"], p["ceiling"]["floor_reason"]), ("critical", "floor critical: floorDomain money"))

    def test_apply_ceiling_respects_credentials_floor(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, spec = ceiling_run(tmp, "critical", "Edit `demo/verify-kms-signature.ts`.", floorDomain="security")
            plan_after = run_dir.apply_ceiling(run, {"review_tier": "light"}, spec)
            self.assertEqual(plan_after["tier"], "critical")
            self.assertEqual(plan_after["ceiling"]["floor_reason"], "floor critical: path class credentials-kms")

    def test_apply_ceiling_lanes_max_keeps_floor_gate_keepfrom_and_frontier_lanes(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, spec = ceiling_run(tmp, "standard", g=gates(cutover="backfills `orders.total`"), add=["research-auditor"],
                                    reasons={"research-auditor": "vendor docs needed"})
            before = labels(run_dir.read_json(run / "plan.json"))
            self.assertEqual(len(before), 8)
            p = run_dir.apply_ceiling(run, {"lanes_max": 7}, spec)
            self.assertEqual([d["label"] for d in p["ceiling"]["dropped"]], ["research-auditor"])
            p = run_dir.apply_ceiling(run, {"lanes_max": 2}, spec)
            self.assertEqual([d["label"] for d in p["ceiling"]["dropped"]], ["research-auditor", "edge-case-miner", "constraint-reconciler"])
            self.assertEqual(sorted(labels(p)), ["codebase-verifier", "completeness-reviewer", "cutover-architect", "frontier-judge", "primitive-reuse-auditor"])
            self.assertEqual((p["planned"], p["ceiling"]["lanes_before"], p["ceiling"]["lanes_after"]), (5, 8, 5))
            self.assertIn("protected lanes alone exceed lanes_max 2", p["ceiling"]["lanes_note"])
            self.assertIn({"label": "edge-case-miner", "reason": "gate: admission ceiling lanes_max 2"}, p["skipped"])
            self.assertEqual(sorted(labels(run_dir.apply_ceiling(run, {"lanes_max": 0}, spec))), sorted(labels(p)))

    def test_apply_ceiling_never_raises_and_keeps_plan_pre_ceiling(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, spec = ceiling_run(tmp, "light")
            original = (run / "plan.json").read_text()
            self.assertEqual(run_dir.apply_ceiling(run, None, spec)["planned"], 5, "light: 4 default lanes + the advisory adr-auditor")
            self.assertFalse((run / "plan.pre-ceiling.json").exists(), "no ceiling and no clamp: nothing saved")
            p = run_dir.apply_ceiling(run, {"review_tier": "critical", "lanes_max": 10, "cut": "c"}, spec)
            self.assertEqual((p["tier"], p["planned"], p["ceiling"]["dropped"]), ("light", 5, []))
            self.assertEqual((run / "plan.pre-ceiling.json").read_text(), original)
            self.assertEqual(run_dir.apply_ceiling(run, {"lanes_max": 3}, spec)["planned"], 3)
            self.assertEqual(run_dir.apply_ceiling(run, {"lanes_max": 4}, spec)["planned"], 4, "clamps never compound")
            self.assertEqual((run / "plan.pre-ceiling.json").read_text(), original)
            run_dir.apply_ceiling(run, {"lanes_max": 2}, spec)
            restored = run_dir.apply_ceiling(run, None, spec)
            self.assertNotIn("ceiling", restored)
            self.assertEqual(json.loads((run / "plan.json").read_text()), json.loads(original))

    def test_apply_ceiling_keeps_the_light_runtime_floor_and_ignores_a_drop_the_lower_tier_refuses(self):
        ov = {"lanes": {"retune": {"observability-auditor": {"profiles": ["full", "standard"]}}}}
        with tempfile.TemporaryDirectory() as tmp:
            run, spec = ceiling_run(tmp, "standard", drop=["observability-auditor"], reasons={"observability-auditor": "no telemetry here"},
                                    override=ov, runtimePath="services/api/handler.ts")
            for cap in (3, 2):
                p = run_dir.apply_ceiling(run, {"review_tier": "light", "lanes_max": cap}, spec)
                self.assertEqual(p["tier"], "light")
                self.assertEqual(sorted(labels(p)), ["codebase-verifier", "completeness-reviewer", "frontier-judge", "primitive-reuse-auditor"], cap)
                ignored = [d for d in p["ceiling"]["dropped"] if d["label"] == "observability-auditor"]
                self.assertEqual(len(ignored), 1)
                self.assertTrue(ignored[0]["reason"].startswith("lanePlan drop ignored at tier light: "), ignored)
        fable = "Opus 5.6 beside the frontier judge cannot settle the ledger replay ordering this spec depends on; it needs a third view."
        with tempfile.TemporaryDirectory() as tmp:
            run, spec = ceiling_run(tmp, "critical", add=["fable-frontier-judge"], reasons={"fable-frontier-judge": fable}, floorDomain="architecture")
            p = run_dir.apply_ceiling(run, {"review_tier": "standard"}, spec)
            self.assertEqual(p["tier"], "standard")
            self.assertNotIn("fable-frontier-judge", labels(p))
            refused = [d for d in p["ceiling"]["dropped"] if d["label"] == "fable-frontier-judge"]
            self.assertTrue(refused[0]["reason"].startswith("lanePlan add refused at tier standard: "), refused)

    def test_apply_ceiling_lanes_max_counts_a_duplicated_add_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, spec = ceiling_run(tmp, "critical", add=["architecture-auditor", "architecture-auditor"],
                                    reasons={"architecture-auditor": "listed twice"}, floorDomain="money")
            p = run_dir.apply_ceiling(run, {"legal_lane": True, "lanes_max": 11}, spec)
            dropped = [d["label"] for d in p["ceiling"]["dropped"]]
            self.assertEqual(len(dropped), len(set(dropped)))
            self.assertTrue(p["planned"] <= 11 or p["ceiling"].get("lanes_note"), (p["planned"], p["ceiling"]))

    def test_apply_ceiling_legal_lane_adds_the_legal_auditor_and_never_cuts_it(self):
        for tier, kw in (("critical", {"floorDomain": "money"}), ("standard", {}), ("hotfix", {})):
            with tempfile.TemporaryDirectory() as tmp:
                run, spec = ceiling_run(tmp, tier, **kw)
                self.assertNotIn("legal-auditor", labels(run_dir.read_json(run / "plan.json")))
                p = run_dir.apply_ceiling(run, {"legal_lane": True, "lanes_max": 0}, spec, "adm-20261208-aaaaaa")
                self.assertIn("legal-auditor", labels(p), tier)
                self.assertEqual(labels(p).count("legal-auditor"), 1, tier)
                self.assertEqual((p["planned"], p["ceiling"]["lanes_after"]), (len(p["run"]), len(p["run"])), tier)
                self.assertNotIn("legal-auditor", [s["label"] for s in p["skipped"]], tier)
                self.assertNotIn("legal-auditor", [d["label"] for d in p["ceiling"]["dropped"]], tier)
                self.assertTrue(p["laneReasons"]["legal-auditor"], tier)
                self.assertNotIn("legal-auditor", labels(run_dir.apply_ceiling(run, {"legal_lane": False}, spec)), tier)

    def test_apply_ceiling_never_cuts_the_adversarial_reviewer_at_critical(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, spec = ceiling_run(tmp, "critical", floorDomain="money")
            p = run_dir.apply_ceiling(run, {"review_tier": "critical", "lanes_max": 0}, spec)
            self.assertIn("adversarial-reviewer", labels(p))
            self.assertIn("protected lanes alone exceed lanes_max 0", p["ceiling"]["lanes_note"])
        with tempfile.TemporaryDirectory() as tmp:
            run, spec = ceiling_run(tmp, "standard", add=["adversarial-reviewer"], reasons={"adversarial-reviewer": "one more view"})
            p = run_dir.apply_ceiling(run, {"lanes_max": 0}, spec)
            self.assertNotIn("adversarial-reviewer", labels(p), "protected only at critical")

    def test_apply_ceiling_records_falsifiers_max_on_the_budget_at_every_tier(self):
        for tier in ("standard", "hotfix"):
            with tempfile.TemporaryDirectory() as tmp:
                run, spec = ceiling_run(tmp, tier)
                p = run_dir.apply_ceiling(run, {"falsifiers_max": 2}, spec)
                self.assertEqual(p["budget"]["falsifiersMax"], 2, tier)
                self.assertNotIn("falsifiersMax", run_dir.apply_ceiling(run, None, spec)["budget"], tier)


if __name__ == "__main__":
    unittest.main()
