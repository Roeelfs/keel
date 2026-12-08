#!/usr/bin/env python3
"""SKILL.md byte ratchet: the RCA skill body only shrinks. After compaction a skill body is cut to about
20,000 chars, and references are not re-attached, so every binding rule and Phases 6-8 must fit inline.
Examples and rationale go to references/rationale-and-cases.md. Lower MAX_SKILL_BYTES whenever the file
shrinks; never raise it."""
import os
import unittest

SKILL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "SKILL.md")
# 2026-12-08: 34142 -> 19433 when examples, evidence and the long recap moved to references/.
MAX_SKILL_BYTES = 19500


class SkillSize(unittest.TestCase):
    def test_skill_body_only_shrinks(self):
        size = os.path.getsize(SKILL)
        self.assertLessEqual(size, MAX_SKILL_BYTES, f"SKILL.md is {size} bytes, over the {MAX_SKILL_BYTES} ratchet")

    def test_phases_6_to_8_stay_inline(self):
        with open(SKILL, encoding="utf-8") as f:
            body = f.read()
        for heading in ("## Phase 6", "## Phase 7", "## Phase 8"):
            self.assertIn(heading, body, f"{heading} must stay inline in SKILL.md")


if __name__ == "__main__":
    unittest.main()
