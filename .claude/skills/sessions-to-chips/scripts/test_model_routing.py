#!/usr/bin/env python3
"""Lanes are Claude native only (founder, 2026-12-22): the dispatch guidance names no other runtime."""
import re
import unittest
from pathlib import Path


SKILL_DIR = Path(__file__).resolve().parents[1]
# The core contract is the router plus the Manager contract it points at.
SKILL = "\n".join(
    (SKILL_DIR / rel).read_text() for rel in ("SKILL.md", "references/manager-contract.md")
)
ROUTING = (SKILL_DIR / "prompts" / "model-routing.md").read_text()
JUDGMENT = (SKILL_DIR / "prompts" / "judgment-lane.md").read_text()
TEMPLATE = (SKILL_DIR / "prompts" / "session-template.md").read_text()

FOREIGN_LANE = re.compile(
    r"codex-dispatch|codex-headroom|spawn-lane|codex exec|Native-why|gpt-6(?:\.\d+)?-(?:sol|astra|luna)"
    r"|\b(?:astra|sol|luna)\b|\bCodex (?:lane|class)|headless lane",
    re.IGNORECASE,
)
# The contract's one ban names what it bans; SKILL.md names the hosts that cannot start sessions.
BAN = re.compile(r"\*\*Every lane is Claude native.*?\n\n", re.DOTALL)
HOSTS = "(Codex CLI, a headless lane)"


def foreign(text):
    return FOREIGN_LANE.findall(BAN.sub("", text).replace(HOSTS, ""))


def row(purpose):
    return next(line for line in ROUTING.splitlines() if line.startswith(f"| {purpose} |"))


class ModelRoutingContractTests(unittest.TestCase):
    def test_dispatch_guidance_names_no_foreign_lane(self):
        for doc, name in ((SKILL, "SKILL+contract"), (ROUTING, "model-routing.md"),
                          (JUDGMENT, "judgment-lane.md"), (TEMPLATE, "session-template.md")):
            self.assertEqual(foreign(doc), [], name)

    def test_negative_control_the_foreign_lane_check_fires(self):
        for poison in ("run codex-dispatch.sh standard", "a tracked headless lane", "| x | gpt-6-sol |",
                       "use a Codex lane", "Astra decides", "spawn-lane.sh --runtime claude"):
            self.assertTrue(foreign(ROUTING + "\n" + poison), poison)

    def test_the_contract_states_the_ban_exactly_once(self):
        self.assertEqual(len(BAN.findall(SKILL)), 1)

    def test_authored_and_security_work_is_opus(self):
        for purpose in (
            "Define: spec + moderate proof ledger",
            "Define: unresolved security/irreversible dispute",
            "Build: implementation + targeted tests",
            "Refactor (API change)",
            "Migration writing",
            "Hard RCA / critical-path debugging",
            "Security review",
            "Boundary / security / adversarial",
        ):
            self.assertIn("| Opus |", row(purpose), purpose)

    def test_mechanical_work_is_haiku(self):
        for purpose in ("Procedural worker: deterministic command pass", "Mining / surveys / parsing",
                        "State miner", "Procedural worker", "Doc writer / file search"):
            self.assertIn("| Haiku", row(purpose), purpose)

    def test_review_and_verification_is_sonnet(self):
        for purpose in ("Define: one critical coverage review", "Verify-release: finite execution",
                        "Soak ESCALATE investigation", "Migration risk review", "Topical reviewers",
                        "Coverage verifier", "Failure-cluster diagnostician"):
            self.assertIn("| Sonnet |", row(purpose), purpose)

    def test_judgment_is_a_fresh_bounded_lane(self):
        self.assertIn("fresh, bounded `opus` lane", SKILL)
        self.assertIn("Return the decision artifact to the manager", SKILL)
        for text in ("One question · fresh context · one document · stop",
                     "research-as-retrieval is Sonnet", "You are a leaf agent"):
            self.assertIn(text, JUDGMENT)
        for doc in (SKILL, ROUTING):
            self.assertIn("prompts/judgment-lane.md", doc)
        self.assertIn("The bound is the SHAPE, not the frequency", ROUTING)


if __name__ == "__main__":
    unittest.main()
