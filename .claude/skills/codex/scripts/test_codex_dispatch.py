#!/usr/bin/env python3
"""Regression tests for codex-dispatch.sh's ARGV and prompt composition.

Pins the 2026-09-06 defect pair, both of which produced a lane that reported it could
not see the repo while exiting 0:

  * `--add-dir "$WORKDIR"` made the real repo a WRITABLE root under `-s workspace-write`
    (5/5 canary lanes wrote into it). Removed 03:2x.
  * Removing it left `$WORKDIR` referenced NOWHERE in the primary path, so the lane's cwd
    was an empty temp dir and every repo-relative path failed. Measured on codex 0.153.4:
    `head -1 package.json` -> No such file or directory, while the ABSOLUTE path read fine.

Both must stay fixed at once: the repo is READABLE and NOT writable. These tests stub the
runtime via CODEX_NODE_BIN/CODEX_JS_PATH and assert the argv, so they spend no model call.

Also pins the 2026-09-13 defect: 4 of 5 research lanes saved an 8-14 KB document into their
scratch dir and replied with only a markdown link to it (119-183 bytes). The floor graded
each SUSPECT and the EXIT trap deleted the real document. The linked file must now be
promoted to the outfile, and any other lane-written document salvaged beside it."""

import os
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("codex-dispatch.sh")

# Default lane behaviour: answer with a 500-byte final message.
ANSWER_IN_MESSAGE = 'printf "%0.sx" $(seq 1 500) > "$OUT"\n'
# The 2026-09-13 shape: document on disk, final message is only a link to its CANONICAL path
# (the lane reports /private/var/... while mktemp hands the wrapper /var/...).
DOC = "# Findings\n\n" + "evidence line\n" * 200


def file_delivery(doc_bytes_expr, message):
    return (f'printf "%s" "{doc_bytes_expr}" > "$SCR/report.md"\n'
            f'printf "%s" "{message}" > "$OUT"\n')


class DispatchArgv(unittest.TestCase):
    def dispatch(self, extra_env=None, workdir=None, cls="mining", lane=ANSWER_IN_MESSAGE):
        """Run the wrapper against a stubbed runtime. `lane` is the stub's shell body; it sees
        $OUT (the -o path) and $SCR (the canonical -C scratch dir). Returns a dict."""
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            repo = Path(workdir) if workdir else t / "repo"
            if workdir is None:
                repo.mkdir()
                (repo / "package.json").write_text("{}\n")
                (repo / "README.md").write_text("r" * 2000)
            argv_log = t / "argv.txt"
            stub = t / "node"
            # The stub records argv, copies the composed prompt out, then runs the lane body.
            stub.write_text(
                "#!/bin/bash\n"
                f'printf "%s\\n" "$@" > {argv_log}\n'
                'prev=""; for a in "$@"; do\n'
                '  case "$a" in */out.md) OUT="$a";; esac\n'
                '  [ "$prev" = "-C" ] && SCR="$(cd "$a" && pwd -P)"; prev="$a"\n'
                'done\n'
                f'REPO="{repo.resolve() if repo.exists() else repo}"\n'
                f'cat /dev/stdin > {t}/composed-prompt.md\n'
                + lane
            )
            stub.chmod(0o755)
            js = t / "codex.js"
            js.write_text("// stub\n")
            prompt = t / "task.md"
            prompt.write_text("Read package.json and report its first line.\n")
            out = t / "lane.out.md"
            env = {
                **os.environ,
                "CODEX_NODE_BIN": str(stub),
                "CODEX_JS_PATH": str(js),
                "CODEX_LEAN_HOME": str(t / "leancodex"),
                "CODEX_LEAN_SCRATCH_HOME": str(t / "leanhome"),
                # The gate appends one row per call; a fixture row in the real ledger
                # corrupts every later cap-cost reading (410+ polluted rows by 2026-09-23).
                "CODEX_HEADROOM_LOG": "/dev/null",
                # Same rule for the lane-row ledger the work-state engine reads.
                "WORK_STATE_LANE_ROWS": str(t / "lane-parents.jsonl"),
            }
            env.pop("CODEX_NETWORK", None)
            env.pop("CODEX_SERVICE_TIER", None)
            env.update(extra_env or {})
            r = subprocess.run(["bash", str(SCRIPT), cls, str(prompt), str(out), str(repo)],
                               capture_output=True, text=True, env=env)
            argv = argv_log.read_text() if argv_log.exists() else ""
            composed = (t / "composed-prompt.md")
            outputs = {p.name[len(out.name):] or "": p.read_text()
                       for p in t.glob(out.name + "*")}
            lane_rows = t / "lane-parents.jsonl"
            return {"rc": r.returncode, "log": r.stdout + r.stderr, "argv": argv,
                    "lane_rows": [json.loads(x) for x in lane_rows.read_text().splitlines()] if lane_rows.exists() else [],
                    "prompt": composed.read_text() if composed.exists() else "",
                    "repo": str(repo.resolve()), "outputs": outputs}

    def run_legacy(self, **kw):
        d = self.dispatch(**kw)
        return d["rc"], d["log"], d["argv"], d["prompt"], d["repo"]

    def test_workdir_is_never_a_writable_root(self):
        rc, log, argv, _, repo = self.run_legacy()
        self.assertEqual(rc, 0, log)
        self.assertNotIn("--add-dir", argv,
                         "--add-dir under workspace-write grants WRITE to the real repo")
        self.assertNotIn(f"-C\n{repo}", argv,
                         "-C at the repo makes the repo the writable root")
        self.assertIn("workspace-write", argv)

    def test_the_lane_is_told_where_the_repo_is(self):
        rc, log, _, prompt, repo = self.run_legacy()
        self.assertEqual(rc, 0, log)
        self.assertIn(f"REPO: {repo}", prompt,
                      "without an absolute REPO base every repo-relative path fails")
        self.assertIn("READ-ONLY", prompt)
        self.assertIn("Read package.json", prompt, "the caller's task must survive composition")

    def test_prompt_ends_with_the_delivery_contract(self):
        d = self.dispatch()
        self.assertEqual(d["rc"], 0, d["log"])
        tail = d["prompt"][d["prompt"].index("Read package.json"):]
        self.assertIn("FINAL MESSAGE is the deliverable", tail,
                      "the contract must come AFTER the caller's task, or it loses to it")
        self.assertIn("Do not write the deliverable to a file", tail)

    def test_a_linked_scratch_document_is_promoted_to_the_outfile(self):
        d = self.dispatch(lane=file_delivery(DOC, "[report.md]($SCR/report.md)"))
        self.assertEqual(d["rc"], 0, d["log"])
        self.assertEqual(d["outputs"].get(""), DOC, "the outfile must hold the document, not the link")
        self.assertIn("PROMOTED", d["log"])
        self.assertNotIn(".suspect", d["outputs"])
        self.assertNotIn(".salvaged.md", d["outputs"], "the promoted file is not salvaged twice")

    def test_a_scratch_relative_link_is_promoted_too(self):
        d = self.dispatch(lane=file_delivery(DOC, "Saved to [report](report.md:1)."))
        self.assertEqual(d["rc"], 0, d["log"])
        self.assertEqual(d["outputs"].get(""), DOC)

    def test_a_short_linked_document_is_salvaged_not_promoted(self):
        d = self.dispatch(lane='echo "lane transcript"\n'
                               + file_delivery("tiny", "[report.md]($SCR/report.md)"))
        self.assertEqual(d["rc"], 6, d["log"])
        self.assertNotIn("", d["outputs"], "a sub-floor document is not an artifact")
        self.assertEqual(d["outputs"].get(".salvaged.md"), "tiny")
        self.assertIn(".log", d["outputs"], "a SUSPECT lane keeps its log")

    def test_a_link_into_the_real_repo_is_never_promoted(self):
        # Through the `repo` symlink: textually inside scratch, canonically the real repo.
        d = self.dispatch(lane='printf "%s" "[README]($SCR/repo/README.md)" > "$OUT"\n')
        self.assertEqual(d["rc"], 6, d["log"])
        self.assertNotIn("", d["outputs"], "only files the lane wrote in scratch can be promoted")
        self.assertNotIn(".salvaged.md", d["outputs"])

    def test_a_dead_lane_that_wrote_documents_is_salvaged(self):
        lane = ('printf "%s" "first" > "$SCR/a.md"\n'
                'mkdir -p "$SCR/notes" && printf "%s" "second" > "$SCR/notes/b.md"\n')
        d = self.dispatch(lane=lane)
        self.assertEqual(d["rc"], 5, d["log"])
        salvaged = d["outputs"].get(".salvaged.md", "")
        self.assertIn("salvaged from a.md", salvaged)
        self.assertIn("salvaged from notes/b.md", salvaged)
        self.assertIn("first", salvaged)
        self.assertIn("second", salvaged)
        self.assertNotIn("DELIVERY:", salvaged, "the wrapper's own prompt.md is never salvaged")

    def test_an_answer_that_also_wrote_a_side_file_keeps_the_answer(self):
        lane = ANSWER_IN_MESSAGE + 'printf "%s" "side" > "$SCR/side.md"\n'
        d = self.dispatch(lane=lane)
        self.assertEqual(d["rc"], 0, d["log"])
        self.assertEqual(d["outputs"].get(""), "x" * 500)
        self.assertEqual(d["outputs"].get(".salvaged.md"), "side")

    def test_a_full_lane_row_is_recorded_for_the_parent(self):
        d = self.dispatch(extra_env={"CLAUDE_SESSION_ID": "mgr-cli-1"})
        self.assertEqual(len(d["lane_rows"]), 1, d["log"])
        r = d["lane_rows"][0]
        self.assertEqual((r["parent"], r["runtime"]), ("mgr-cli-1", "codex"))
        self.assertIsInstance(r["pid"], int)
        self.assertTrue(r["pid_start"] and r["outfile"].endswith("lane.out.md") and r["model"])
        self.assertEqual(self.dispatch(extra_env={"CLAUDE_SESSION_ID": ""})["lane_rows"], [])

    def test_network_is_on_by_default_and_opt_out(self):
        # Founder 2026-12-06: Codex lanes get network. The isolated HOME holds no git
        # identity or credential, so egress confers no push authority.
        _, _, on, _, _ = self.run_legacy()
        self.assertIn("sandbox_workspace_write.network_access=true", on)
        self.assertNotIn("network_access=false", on)
        _, _, off, _, _ = self.run_legacy(extra_env={"CODEX_NETWORK": "0"})
        self.assertIn("sandbox_workspace_write.network_access=false", off)
        self.assertNotIn("network_access=true", off)

    def test_service_tier_is_opt_in(self):
        _, _, off, _, _ = self.run_legacy()
        self.assertNotIn("service_tier", off)
        _, _, on, _, _ = self.run_legacy(extra_env={"CODEX_SERVICE_TIER": "fast"})
        self.assertIn('service_tier="fast"', on)

    def test_a_missing_workdir_fails_before_the_model_call(self):
        rc, log, argv, _, _ = self.run_legacy(workdir="/nonexistent-repo-xyz")
        self.assertEqual(rc, 3, log)
        self.assertIn("no such workdir", log)
        self.assertEqual(argv, "", "the runtime must not be invoked at all")

    def test_frontier_class_routes_to_astra(self):
        r = subprocess.run(["bash", str(SCRIPT), "frontier", str(SCRIPT), "/tmp/x.md",
                            str(Path.home())],
                           capture_output=True, text=True,
                           env={**os.environ, "CODEX_DISPATCH_DRY_RUN": "1",
                                "CODEX_HEADROOM_LOG": "/dev/null"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("model=gpt-6.2-astra", r.stdout)
        self.assertIn("effort=high", r.stdout)

    def test_a_model_the_cli_predates_is_named_as_a_stale_cli(self):
        # 2026-09-23: CLI 0.153.4 rejected every gen-6 model and the lane read as quota (rc=5).
        lane = ("echo 'ERROR: {\"type\":\"error\",\"status\":400,\"error\":{\"message\":"
                "\"The gpt-6-luna model is not supported when using Codex with a ChatGPT account.\"}}'\n"
                "exit 1\n")
        d = self.dispatch(lane=lane)
        self.assertEqual(d["rc"], 7, d["log"])
        self.assertIn("stale CLI", d["log"])
        self.assertIn("npm i -g @openai/codex@latest", d["log"])

    def test_missing_real_runtime_refuses_without_raw_cli_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gate = root / ".claude/scripts/codex-headroom.sh"
            gate.parent.mkdir(parents=True)
            gate.write_text('#!/bin/bash\necho "gpt-6-sol medium"\n')
            gate.chmod(0o755)
            stub_bin = root / "bin"
            stub_bin.mkdir()
            marker = root / "raw-called"
            raw = stub_bin / "codex"
            raw.write_text('#!/bin/bash\ntouch "' + str(marker) + '"\n')
            raw.chmod(0o755)
            prompt = root / "prompt.md"
            prompt.write_text("bounded read-only review")
            r = subprocess.run(["bash", str(SCRIPT), "review", str(prompt),
                                str(root / "out.md"), str(root)],
                               capture_output=True, text=True,
                               env={**os.environ, "HOME": str(root),
                                    "PATH": str(stub_bin) + ":" + os.environ["PATH"],
                                    "CODEX_NODE_BIN": "", "CODEX_JS_PATH": "",
                                    "CODEX_HEADROOM_LOG": "/dev/null"})
            self.assertEqual(r.returncode, 3, r.stderr)
            self.assertIn("refusing", r.stderr)
            self.assertFalse(marker.exists(), "raw fallback must never launch")

    def test_review_class_reads_sol_at_medium_from_the_gate(self):
        # The gate owns model AND effort; this script no longer keeps its own effort table.
        r = subprocess.run(["bash", str(SCRIPT), "review", str(SCRIPT), "/tmp/x.md",
                            str(Path.home())],
                           capture_output=True, text=True,
                           env={**os.environ, "CODEX_DISPATCH_DRY_RUN": "1",
                                "CODEX_HEADROOM_LOG": "/dev/null"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("model=gpt-6.2-sol effort=medium", r.stdout)


if __name__ == "__main__":
    unittest.main()
