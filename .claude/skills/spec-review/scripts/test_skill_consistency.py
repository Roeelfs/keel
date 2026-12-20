#!/usr/bin/env python3
"""Consistency checks for the spec-review skill: lanes.json is the
single source of lane data, and everything else (prompt files, SKILL.md) must agree with it.

Run: python3 -m unittest discover -s .claude/skills/spec-review/scripts
"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_dir  # noqa: E402

SKILL_DIR = HERE.parent
SKILL_PATH = SKILL_DIR / "SKILL.md"
SKILL = SKILL_PATH.read_text()
PROMPTS_DIR = SKILL_DIR / "prompts"
WORKFLOW_JS = HERE / "spec-review.workflow.js"
MANIFEST = run_dir.load_manifest()

# Byte ratchet -- SKILL.md is a short launcher now. Bump only in the same change that documents
# why it had to grow; never to re-absorb lane briefs, tables or the report template (those live
# in scripts/spec-review.workflow.js, prompts/ and report-template.md).
# Recorded 2026-10-04: 67488B (pre-rewrite) -> launcher size below.
# 2026-10-13: 8925 -> 9254. Added the legalSurface gate to Step 1 and the hardStopReasons sentence to Step 5
# (the legal-auditor lane); both are launcher decisions the main loop makes, so they cannot live elsewhere.
# 2026-10-20: 9254 -> 9647. Added the decisionSurface gate to Step 1, its investigation theme to Step 3 and the
# S1 research hand-off step to Step 5 (the system1-elevation lane); all three are main-loop decisions.
# 2026-10-22: 9647 -> 10029. The dependency-currency supplement (versions, CVE/KEV advisories, vendor docs)
# runs in every profile; Step 1 names it and its advisory-feed failure rule, both main-loop decisions.
# 2026-10-25: 10029 -> 11800. Mandatory-by-tier review: Step 1 now owns the tier choice and the lanePlan
# (main-loop decisions), the plan command, and the no-skip process gate; the Opt-in and When-NOT-to-use text is gone.
# 2026-10-27: 11800 -> 13500. The script-runner wrapper agents are gone, so the Bash gates (stage.py) and the
# stage-by-stage launch sequence are main-loop steps that must be named here; the old Step 2-4 prose is deleted.
# 2026-10-27: 13500 -> 13950. Depth ladder R1-R4 (critical only for a cynap floor-domain spec, fix-verify vs
# delta re-review, frame.json repo/harnessOnly/floorDomain) is a Step 1/2 launcher decision; superseded text was trimmed.
# 2026-10-27: 13950 -> 14500. Tightened liveSurface/cutover trigger wording, the tier-from-changed-surface
# clause (docs-only is no downgrade) and the evidence-quote rule are main-loop gate decisions; superseded wording was replaced.
# 2026-11-04: no growth (14419 -> 14498 under 14500). liveSurface narrowed to runtime behavior of a live
# system; the full trigger list and the 40-of-40 rationale live in reference.md.
# 2026-11-09: 14500 -> 15700. Escape-analysis rules: the externalShape gate, the keepFrom census and path-floor plan
# refusals (frame fields + `plan --spec`) are Step 1 decisions, and review-to-build closure with proof per tier is a
# Step 5c duty; the trigger list, the tier table and the rationale live in reference.md.
# 2026-11-12: 15700 -> 16650. Follow-on rules: the ship-plan check is a Step 1 gate, filing and dispatching follow-on,
# probe and DEFER rows plus the one founder grill are Step 5c duties, the --final validation is a Step 9 gate, and
# "a spec merges once" is a process gate; the census classes, table shapes and rationale live in reference.md.
# 2026-11-12: 16650 -> 16900. Cost levers: passing the archived run dir as --prior is a Step 2 decision, the archive
# printed by report-check is a Step 4 output, and the probe cap and lane class are Step 5c dispatch duties; the
# archive layout, the override line and the rationale live in reference.md.
# 2026-12-14: 16900 -> 16950. Two new reviewers (constraint-reconciler, primitive-reuse-auditor) are named in the
# frontmatter lane count; their briefs live in prompts/ and the rationale in reference.md.
# 2026-12-14: 16950 -> 17850. Completion rules: the done scenario and the primitives are Step 1 frame fields, the
# --founder-cut round breaker is a Step 2 refusal, NOW-needs-a-Repro, the cap, the cut list and probe-don't-defer are
# Step 5c duties, and build_readiness.py is a Step 9b gate plus a process gate; the formats and the 71-day rationale
# live in reference.md.
MAX_SKILL_BYTES = 17850

# Lanes that are gated supplements / substitutes, not part of the "15 reviewers".
SUPPLEMENTS = {"adr-auditor", "legal-auditor", "cutover-architect", "runtime-wiring", "performance-architect", "operator-plane-architect", "system1-elevation", "critic-hotfix", "critic-adversarial", "critic-frontier", "dependency-currency", "fable-frontier-judge", "critic-security"}


def declared(text, key):
    m = re.search(r"\*\*" + key + r":\*\*\s*`?([^`\n(]+)", text)
    return m.group(1).strip() if m else None


class ManifestTests(unittest.TestCase):
    def test_manifest_is_non_empty_and_labels_unique(self):
        entries = run_dir.all_entries(MANIFEST)
        self.assertGreaterEqual(len(MANIFEST["lanes"]), 13)
        labels = [e["label"] for e in entries]
        self.assertEqual(len(labels), len(set(labels)), "duplicate lane labels")

    def test_every_manifest_prompt_exists_and_agrees(self):
        checked = 0
        for e in run_dir.all_entries(MANIFEST):
            if not e.get("prompt"):
                continue
            path = PROMPTS_DIR / e["prompt"]
            self.assertTrue(path.is_file(), f"{e['label']}: missing {path}")
            text = path.read_text()
            self.assertEqual(text.splitlines()[0], f"ROLE: {e['label']}", f"{path.name}: first line must be the fixed ROLE label")
            self.assertEqual(declared(text, "Agent type"), e["agentType"], f"{path.name}: Agent type vs manifest")
            model = declared(text, "Model")
            if model == "default":
                model = "sonnet"
            if e.get("model"):
                self.assertEqual(model, e["model"], f"{path.name}: Model vs manifest")
            checked += 1
        self.assertGreaterEqual(checked, 17, "non-empty lane-set assertion: expected every prompt-backed lane to be checked")

    def test_every_prompt_file_is_in_the_manifest_and_starts_with_role(self):
        in_manifest = {e["prompt"] for e in run_dir.all_entries(MANIFEST) if e.get("prompt")}
        files = sorted(p.name for p in PROMPTS_DIR.glob("*.md"))
        self.assertTrue(files)
        self.assertEqual(set(files), in_manifest, "prompts/*.md and the manifest disagree")
        for name in files:
            first = (PROMPTS_DIR / name).read_text().splitlines()[0]
            self.assertRegex(first, r"^ROLE: [a-z][a-z0-9-]+$", f"{name} must start with a ROLE: label")

    def test_reviewer_count_is_15(self):
        reviewers = [e for e in MANIFEST["lanes"] if e["label"] not in SUPPLEMENTS]
        claude = [e for e in reviewers if e["kind"] == "claude"]
        codex = [e for e in reviewers if e["kind"] == "codex"]
        self.assertEqual((len(claude), len(codex), len(reviewers)), (1, 14, 15))
        self.assertIn("15 parallel reviewers", SKILL.split("---", 2)[1])

    def test_every_claude_lane_states_why_it_cannot_run_on_codex(self):
        # Codex is the default runner; a Claude lane must name the MCP or harness state it needs.
        for e in MANIFEST["lanes"]:
            if e["kind"] == "claude":
                self.assertTrue((e.get("claudeWhy") or "").strip(), f"{e['label']} is pinned to Claude with no claudeWhy")
        m = json.loads(json.dumps(MANIFEST))
        next(e for e in m["lanes"] if e["kind"] == "claude").pop("claudeWhy")
        self.assertTrue(any("needs claudeWhy" in err for err in run_dir.validate_manifest(m)))

    def test_security_lanes_never_run_below_sol_or_opus(self):
        # A Codex lane routes by codexClass (the headroom gate owns the model), a Claude lane by model.
        checked = 0
        for e in MANIFEST["lanes"]:
            if "security" in e.get("tags", []) or "security" in e["label"]:
                if e["kind"] == "codex":
                    self.assertIn(e.get("codexClass"), {"verify", "falsifier", "frontier"}, e["label"])
                else:
                    self.assertEqual(e.get("model"), "opus", e["label"])
                checked += 1
        self.assertGreaterEqual(checked, 2)
        sub = next(e for e in MANIFEST["lanes"] if e.get("substituteFor") == "security-miner")
        self.assertEqual(sub["model"], "opus")

    def test_no_codex_lane_or_prompt_pins_a_gpt_model(self):
        # Codex routing ignores `model`; a gpt- id in the manifest or a prompt is a stale, unchecked claim.
        codex = [e for e in MANIFEST["lanes"] if e["kind"] == "codex"]
        self.assertGreaterEqual(len(codex), 12)
        for e in codex:
            self.assertNotIn("model", e, f"{e['label']}: codex lanes route by codexClass, not model")
            self.assertTrue(e.get("codexClass"), f"{e['label']}: codex lane needs a codexClass")
        for path in sorted(PROMPTS_DIR.glob("*.md")) + [SKILL_DIR / "reference.md", SKILL_PATH]:
            self.assertNotRegex(path.read_text(), r"(?i)gpt-\d", f"{path.name} names a gpt- model id")

    def test_report_provenance_prints_the_codex_class(self):
        self.assertIn("codexClass", run_dir.SLIM, "plan.json must carry codexClass for the report's provenance row")
        self.assertIn("codexClass", (HERE / "stage.py").read_text().split("def report_prompt", 1)[1].split("\ndef ", 1)[0])

    def test_synthesis_writer_agent_matches_workflow_and_has_an_agent_file(self):
        support = next(e for e in MANIFEST["support"] if e["label"] == "synthesis-writer")
        m = re.search(r"label: repair \? 'synthesis-writer:repair' : 'synthesis-writer'.*?agentType: '([^']+)', model: '([^']+)'", WORKFLOW_JS.read_text())
        self.assertIsNotNone(m, "workflow synthesis-writer dispatch not found")
        self.assertEqual((m.group(1), m.group(2)), (support["agentType"], support["model"]))
        self.assertNotEqual(support["agentType"], "general-purpose", "the writer needs a narrow-tool agent, not every tool")
        path = SKILL_DIR.parents[1] / "agents" / f"{support['agentType']}.md"
        self.assertTrue(path.is_file(), f"no agent file at {path}")
        front = path.read_text().split("---", 2)[1]
        self.assertRegex(front, r"(?m)^model: opus$")
        self.assertRegex(front, r"(?m)^tools: Read, Write, Edit, Bash, Grep, Glob$")

    def test_astra_runs_in_every_profile_and_hotfix_shape(self):
        frontier = next(e for e in MANIFEST["lanes"] if e["label"] == "codex-frontier")
        self.assertEqual(sorted(frontier["profiles"]), sorted(MANIFEST["profiles"]))
        self.assertTrue(frontier.get("fallback"))
        for sub in ("critic-frontier", "critic-adversarial"):
            e = next(x for x in MANIFEST["lanes"] if x["label"] == sub)
            self.assertEqual((e["agentType"], e["model"]), ("critic", "opus"))
        hotfix = {e["label"] for e in MANIFEST["lanes"] if "hotfix" in e["profiles"]}
        # 2026-10-22 (founder): module shape is checked even in a hotfix. 2026-11-04: dependency/CVE
        # currency runs in a hotfix only when the dependencyChange gate fired.
        self.assertEqual(hotfix, {"codebase-verifier", "critic-hotfix", "codex-frontier", "architecture-auditor"})

    def test_fable_judge_is_opt_in_only_beside_astra(self):
        # 2026-11-29: Fable is in no tier's default set; lanePlan.add at critical with a strong reason only.
        fable = [e for e in run_dir.all_entries(MANIFEST) if e.get("model") == "fable"]
        self.assertEqual([e["label"] for e in fable], ["fable-frontier-judge"])
        e = fable[0]
        self.assertEqual((e["kind"], e["agentType"], e["profiles"], e["gate"]), ("critic", "critic", [], None))
        self.assertEqual(MANIFEST["tiers"]["critical"]["profile"], "full")
        self.assertIn("full", next(x for x in MANIFEST["lanes"] if x["label"] == "codex-frontier")["profiles"])

    def test_gated_lanes_use_declared_gates(self):
        for e in MANIFEST["lanes"]:
            self.assertLessEqual(set(run_dir.lane_gates(e)), set(MANIFEST["gates"]), e["label"])
        for g in MANIFEST["gates"]:
            self.assertTrue(any(g in run_dir.lane_gates(e) for e in MANIFEST["lanes"]), f"gate {g} gates no lane")
            self.assertIn(f"`{g}`", SKILL, f"SKILL.md does not name gate {g}")

    def test_escape_analysis_rules_are_wired(self):
        le = next(x for x in MANIFEST["lanes"] if x["label"] == "live-evidence-auditor")
        self.assertEqual(le["gate"], ["liveSurface", "externalShape"])
        comp = next(x for x in MANIFEST["lanes"] if x["label"] == "completeness-reviewer")
        self.assertEqual(comp["keepFrom"], "standard")
        self.assertEqual({p["class"] for p in MANIFEST["pathFloors"]},
                         {"auth-session", "billing-ledger", "migrations", "infra-stack", "credentials-kms", "shared-reader", "tenancy", "erasure", "personal-data"})
        ref = (SKILL_DIR / "reference.md").read_text()
        for needle in ("## Closure: carried obligations and proof per tier", "PRE-MERGE DRIVE", "POST-DEPLOY BAKE",
                       "Invariant restored:", "Siblings swept:", "Found by:", "**Path-derived floor (R5", "**externalShape gate"):
            self.assertIn(needle, ref)
        self.assertIn("--spec <spec>", SKILL)
        self.assertIn("CAPTURED", (PROMPTS_DIR / "live-evidence-auditor.md").read_text())
        self.assertIn("NEEDS-LIVE-EVIDENCE", (PROMPTS_DIR / "finding-falsifier.md").read_text())
        tpl = (SKILL_DIR / "report-template.md").read_text()
        self.assertIn("| ID | Obligation | Scope | Proof | Repro | Owner | Close-by |", tpl)

    def test_codex_lanes_have_class_and_prompts(self):
        for e in MANIFEST["lanes"]:
            if e["kind"] == "codex":
                self.assertIn(e["codexClass"], {"verify", "falsifier", "research", "frontier"})
                self.assertEqual(e["agentType"], "codex-dispatch")

    def test_performance_architect_is_a_live_surface_supplement_with_a_real_lens(self):
        e = next(x for x in MANIFEST["lanes"] if x["label"] == "performance-architect")
        self.assertEqual((e["kind"], e["gate"], e["profiles"]), ("claude", "liveSurface", []))
        self.assertTrue((SKILL_DIR.parent / "improve-codebase-architecture" / "SKILL.md").is_file(),
                        "the lane reads the improve-codebase-architecture skill as its lens")

    def test_adr_and_dependency_lanes_are_gate_only(self):
        """Each runs when its trigger fires, at every tier; adr-auditor also runs advisory in light. SKILL.md names both gates."""
        for label, gate, profiles in (("adr-auditor", "adrTouched", ["light"]), ("dependency-currency", "dependencyChange", [])):
            e = next(x for x in MANIFEST["lanes"] if x["label"] == label)
            self.assertEqual((e["gate"], e["profiles"]), (gate, profiles))
            self.assertIn(f"`{gate}`", SKILL)
        self.assertIn("adr", run_dir.GATE_LANES["adr-auditor"])

    def test_legal_auditor_runs_in_every_full_review_and_by_gate_elsewhere(self):
        e = next(x for x in MANIFEST["lanes"] if x["label"] == "legal-auditor")
        self.assertEqual((e["kind"], e["agentType"], e["gate"], e["profiles"]), ("claude", "legal-auditor", "legalSurface", ["full"]))
        for field in ("register_found", "sources_read", "legal_commitment_breach", "founder_approval_marker_present"):
            self.assertIn(field, e["brief"], f"the brief must ask for envelope field {field}")
            self.assertIn(field + ":", WORKFLOW_JS.read_text(), f"the ENVELOPE schema must carry {field}")

    def test_every_named_agent_lane_has_an_agent_file_with_a_model(self):
        agents_dir = SKILL_DIR.parents[1] / "agents"
        generic = {"general-purpose", "codex-dispatch"}
        named = sorted({e["agentType"] for e in MANIFEST["lanes"] if e["agentType"] not in generic})
        self.assertIn("legal-auditor", named)
        for name in named:
            path = agents_dir / f"{name}.md"
            self.assertTrue(path.is_file(), f"lane agentType {name} has no agent file at {path}")
            self.assertRegex(path.read_text().split("---", 2)[1], r"(?m)^model: \S+", f"{name}.md frontmatter must pin a model")

    def test_operator_plane_architect_owns_the_operator_surface_gate(self):
        e = next(x for x in MANIFEST["lanes"] if x["label"] == "operator-plane-architect")
        self.assertEqual((e["kind"], e["gate"], e["profiles"], e["model"]), ("claude", "operatorSurface", [], "sonnet"))
        text = (SKILL_DIR / "prompts" / e["prompt"]).read_text(encoding="utf-8")
        self.assertIn("Read-only:** strictly", text)
        self.assertIn("{{ARCH_LENS_PATH}}", text)

    def test_system1_elevation_owns_the_decision_surface_gate_and_reports_everything(self):
        e = next(x for x in MANIFEST["lanes"] if x["label"] == "system1-elevation")
        self.assertEqual((e["kind"], e["gate"], e["profiles"], e["model"], e["idPrefix"]), ("claude", "decisionSurface", [], "opus", "S1"))
        self.assertTrue(e["reportEveryFinding"] and e["researchHandoffs"])
        self.assertIn("ELEVATE", e["severities"].split("|"))
        self.assertIn("system1", e["tags"])
        self.assertIn("research_handoffs:", WORKFLOW_JS.read_text(), "the ENVELOPE schema must carry research_handoffs")
        text = (SKILL_DIR / "prompts" / e["prompt"]).read_text(encoding="utf-8")
        for needle in ("Read-only:** strictly", "{{ARCH_LENS_PATH}}", "{{LEARNINGS_LIST}}", "KEEP-RULE", "Fallback:", "Evaluation:", "research_handoffs"):
            self.assertIn(needle, text)
        self.assertIn("system1", (SKILL_DIR / "prompts" / "context-dossier-miner.md").read_text(), "the dossier miner must be able to route questions to it")
        self.assertIn("### System 1 Intelligence", (SKILL_DIR / "report-template.md").read_text())

    def test_tiers_map_onto_profiles_and_the_manifest_validates(self):
        self.assertEqual(run_dir.validate_manifest(MANIFEST), [])
        self.assertEqual({t: v["profile"] for t, v in MANIFEST["tiers"].items()},
                         {"critical": "full", "standard": "standard", "light": "light", "hotfix": "hotfix"})
        by = lambda p: {e["label"] for e in MANIFEST["lanes"] if p in e["profiles"]}
        self.assertEqual(by("standard"), {"completeness-reviewer", "codebase-verifier", "edge-case-miner", "codex-frontier", "constraint-reconciler", "primitive-reuse-auditor"})
        self.assertEqual(by("light"), {"codebase-verifier", "edge-case-miner", "codex-frontier", "primitive-reuse-auditor", "adr-auditor"})
        self.assertEqual({t: v["budget"]["falsifier"] for t, v in MANIFEST["tiers"].items()},
                         {"critical": "uncorroborated", "standard": "critical", "light": "off", "hotfix": "all"})

    def test_workflow_runs_no_commands_and_reads_no_plan(self):
        """A Workflow script has no shell: every command is a Bash gate (stage.py) the main loop runs.
        No LLM agent exists just to run a command or relay JSON."""
        src = WORKFLOW_JS.read_text()
        for gone in ("MANIFEST", "script-runner", "show-plan", "put-envelope", "PYOUT", "textSum", "py("):
            self.assertNotIn(gone, src, f"{gone} was deleted with the wrapper agents")
        self.assertIn("stage.py", src)
        self.assertNotIn("script-runner", [e["label"] for e in MANIFEST["support"]])

    def test_ceilings_are_calibrated_and_enforced(self):
        ceilings = {t: v["budget"]["tokenCeiling"] for t, v in MANIFEST["tiers"].items()}
        self.assertEqual(ceilings, {"critical": 45_000_000, "standard": 22_000_000, "light": 6_000_000, "hotfix": 3_000_000})
        stage = (HERE / "stage.py").read_text()
        self.assertIn("lane_spend.STOP_RATIO", stage)
        self.assertEqual(__import__("lane_spend").STOP_RATIO, 1.5)

    def test_why_gate_is_one_support_lane_with_its_own_workflow_stage(self):
        e = next(x for x in MANIFEST["support"] if x["label"] == "why-gate")
        self.assertEqual((e["agentType"], e["model"], e["prompt"]), ("general-purpose", "opus", "why-gate.md"))
        self.assertNotIn("why-gate", [x["label"] for x in MANIFEST["lanes"]], "not a review lane: it runs before the plan's lanes")
        text = (SKILL_DIR / "prompts" / e["prompt"]).read_text(encoding="utf-8")
        for needle in ("PROCEED", "SIMPLIFY", "WRONG-ROUTE", "ADR-0036", "q7"):
            self.assertIn(needle, text)
        self.assertIn("async function why()", WORKFLOW_JS.read_text())
        self.assertIn("reference.md#why-gate", SKILL)

    def test_lanes_without_prompt_file_have_a_brief(self):
        for e in MANIFEST["lanes"]:
            if not e.get("prompt"):
                self.assertTrue(e.get("brief"), f"{e['label']} has neither prompt nor brief")


class ScriptSyntaxTests(unittest.TestCase):
    def test_workflow_js_parses(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        src = WORKFLOW_JS.read_text().replace("export const meta", "const meta", 1)
        tmp = Path(__import__("tempfile").mkdtemp()) / "check.js"
        tmp.write_text("async function main(){\n" + src + "\n}\n")
        r = subprocess.run([node, "--check", str(tmp)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_codex_envelope_extraction_is_codex_first_with_claude_fallback_only(self):
        src = WORKFLOW_JS.read_text()
        self.assertEqual(src.count("ROLE: codex-envelope-extractor"), 1, "one fallback prompt, in the critics stage")
        self.assertIn("Fallback only", src)
        sh = (HERE / "run-codex-lanes.sh").read_text()
        for needle in ("extract-plan", "extract-envelopes", "extract-finish", "extract.tsv"):
            self.assertIn(needle, sh)
        self.assertIn('"luna"', (HERE / "stage.py").read_text())

    def test_shell_wrapper_parses(self):
        r = subprocess.run(["bash", "-n", str(HERE / "run-codex-lanes.sh")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_stage_cli_parses_every_gate(self):
        import stage
        for gate in ("prepare", "finish-prepare", "post-review", "synth-prep", "falsify-prep", "falsify-check", "report-check",
                     "mark-applied", "extract-plan", "extract-envelopes", "spend"):
            self.assertIn(f"  {gate}", stage.__doc__, f"{gate} is undocumented in stage.py")


class SkillMdTests(unittest.TestCase):
    def test_gate_and_tier_wording_is_tightened(self):
        skill = (SKILL_DIR / "SKILL.md").read_text()
        ref = (SKILL_DIR / "reference.md").read_text()
        self.assertIn("AND names it", skill)
        self.assertIn("states a switch-over step", skill)
        self.assertIn("shared-store, prod-traffic or credential-bearing", skill)
        self.assertNotIn("shared-store migrations, cutovers;", skill)
        self.assertNotIn("touches an existing runtime path", skill)
        self.assertIn("docs-only spec that specifies a money, security, tenancy, credential or shared-infrastructure change keeps the floor", skill)
        self.assertIn("shared reader/writer used by every Lambda", skill)
        self.assertIn("gate_evidence_errors", ref)
        self.assertIn("two replayed escapes", ref)

    def test_live_surface_gate_is_narrowed_to_runtime_behavior(self):
        skill = (SKILL_DIR / "SKILL.md").read_text()
        ref = (SKILL_DIR / "reference.md").read_text()
        self.assertIn("`liveSurface` (changes runtime behavior of a live system AND names it", skill)
        self.assertIn("merge-is-deploy alone never fires it, nor tooling, harness, skills, docs, CI or lint", skill)
        self.assertNotIn("changes a deployed artifact AND names it", skill)
        self.assertIn("**Narrowed liveSurface gate (founder 2026-11-04)", ref)
        self.assertIn("config that has no live runtime consumer", ref)
        for name in ("live-evidence-auditor.md", "performance-architect.md"):
            prompt = (SKILL_DIR / "prompts" / name).read_text()
            self.assertIn("change RUNTIME BEHAVIOR of a live system", prompt, name)
            self.assertNotIn("touching a LIVE surface", prompt, name)

    def test_workflow_turn_caps_mirror_lanes_json(self):
        js = (HERE / "spec-review.workflow.js").read_text(encoding="utf-8")
        m = re.search(r"A\.turnCaps \|\| (\{[^}]*\})", js)
        self.assertTrue(m, "workflow TURN_CAPS default missing")
        self.assertEqual(json.loads(m.group(1).replace("'", '"')), MANIFEST["agentTurnCaps"])
        self.assertIn("withDeadRetry('synthesis-writer'", js)

    def test_skill_byte_ratchet(self):
        size = len(SKILL.encode("utf-8"))
        self.assertLessEqual(size, MAX_SKILL_BYTES, f"SKILL.md grew to {size}B over the {MAX_SKILL_BYTES}B ceiling")

    def test_deleted_sections_stay_deleted(self):
        for header in ("## Quick Reference", "## Agent Summary"):
            self.assertNotIn(header, SKILL)

    def test_review_is_mandatory_with_a_tier_floor(self):
        self.assertNotIn("When NOT to use", SKILL)
        self.assertNotIn("not a cap", SKILL)
        for needle in ("skipping is not an option", "lanePlan", "run_dir.py plan", "`light` is the default", "forces `standard` or above", "critical", "standard", "light"):
            self.assertIn(needle, SKILL)

    def test_launcher_states_opt_in_and_contract(self):
        for needle in ("opt-in", "spec-review.workflow.js", "run-codex-lanes.sh", "report-template.md",
                       "stage", "runDir", "gates", "Session-Id"):
            self.assertIn(needle, SKILL)

    def test_learnings_not_read_at_startup(self):
        self.assertNotIn("Before starting:** Read `LEARNINGS.md`", SKILL)

    def test_step_5c_anchor_exists_for_the_validator(self):
        self.assertIn("Step 5c", SKILL)

    def test_report_template_exists_with_canonical_falsifier_line(self):
        tpl = (SKILL_DIR / "report-template.md").read_text()
        self.assertIn("### Falsifier wave:", tpl)

    def test_writer_artifact_name_is_writable_by_a_subagent(self):
        # Claude Code refuses a subagent Write to a file name of this shape.
        refused = re.compile(r"^(REPORT|SUMMARY|FINDINGS|ANALYSIS).*\.md$", re.IGNORECASE)
        names = (re.findall(r"reportPath: RUN \+ '/([^']+)'", WORKFLOW_JS.read_text())
                 + re.findall(r"Write it to \{run\}/(\S+) following", (HERE / "stage.py").read_text()))
        self.assertEqual(len(names), 2, names)
        self.assertEqual(len(set(names)), 1, names)
        self.assertNotRegex(names[0], refused)


if __name__ == "__main__":
    unittest.main()
