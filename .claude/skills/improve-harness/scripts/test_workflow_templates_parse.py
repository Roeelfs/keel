#!/usr/bin/env python3
"""Every WORKFLOW-*.md js block must parse: an unescaped backtick inside a prompt template
literal ends the string early and the Workflow script fails before its first agent runs."""

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
BLOCK = re.compile(r"^```(?:js|javascript)\n(.*?)^```", re.S | re.M)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class WorkflowTemplatesParse(unittest.TestCase):
    def test_every_workflow_block_parses(self):
        files = sorted(SKILL.glob("WORKFLOW*.md"))
        self.assertTrue(files)
        for path in files:
            for i, body in enumerate(BLOCK.findall(path.read_text(encoding="utf-8"))):
                with self.subTest(file=path.name, block=i), tempfile.TemporaryDirectory() as tmp:
                    # A Workflow script runs as an async function body with top-level `export const meta`.
                    body = re.sub(r"^export const meta", "const meta", body, flags=re.M)
                    script = Path(tmp) / "workflow.mjs"
                    script.write_text("async function workflow() {\n" + body + "\n}\n", encoding="utf-8")
                    r = subprocess.run(["node", "--check", str(script)], capture_output=True, text=True)
                    self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
