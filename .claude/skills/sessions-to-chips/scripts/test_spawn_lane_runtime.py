#!/usr/bin/env python3
"""Behavioral tests for `spawn-lane.sh` runtimes (the Claude account with the largest pace deficit first, then Codex; explicit --runtime wins).

Not phrase-matching: a stub `codex` earlier on PATH records the real argv, so these
assert the command the script actually builds."""

import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "spawn-lane.sh"
# STUB_WORK, when set, is shell the stub runs as the lane's "work" (a commit, a written file).
STUB = ('#!/bin/bash\nprintf "%s\\n" "$@" > "$STUB_OUT"\n'
        '[ -z "${STUB_WORK:-}" ] || eval "$STUB_WORK"\n')
# The gh stub answers `gh pr list` with STUB_GH_JSON and records its argv in STUB_GH_ARGS.
GH_STUB = ('#!/bin/bash\nprintf "%s\\n" "$*" >> "${STUB_GH_ARGS:-/dev/null}"\n'
           'printf "%s" "${STUB_GH_JSON:-[]}"\n')
COMMIT = "git -c core.hooksPath=/dev/null -c user.name=t -c user.email=t@t commit -qm lane --allow-empty"
# The claude stub also records the two env settings a headless lane must carry, and can
# answer with a canned JSON envelope + exit code (an auth death is is_error:true, rc=1).
# `claude auth status` answers STUB_AUTH_JSON / STUB_AUTH_RC and leaves the lane argv file alone.
CLAUDE_AUTH = ('[ "${1:-}" = auth ] && { printf "%s\\n" "$*" >> "${STUB_AUTH_LOG:-/dev/null}"; '
               'printf "%s" "${STUB_AUTH_JSON:-}"; exit "${STUB_AUTH_RC:-0}"; }\n')
CLAUDE_STUB = "#!/bin/bash\n" + CLAUDE_AUTH + STUB.split("\n", 1)[1] + (
    'printf "FORK=%s\\nHEADLESS=%s\\n" "${CLAUDE_CODE_FORK_SUBAGENT-unset}" '
    '"${CYNAP_HEADLESS_LANE-unset}" > "$STUB_ENV"\n'
    '[ -n "${STUB_ENVELOPE:-}" ] && printf "%s" "$STUB_ENVELOPE"\n'
    'exit "${STUB_RC:-0}"\n'
)


def git(*args, cwd=None):
    subprocess.run(["git", *args], cwd=cwd, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.bin = self.root / "bin"; self.bin.mkdir()
        for name, body in (("codex", STUB), ("claude", CLAUDE_STUB), ("gh", GH_STUB)):
            p = self.bin / name
            p.write_text(body); p.chmod(0o755)
        self.home = self.root / "home"
        gate = self.home / ".claude/scripts/codex-headroom.sh"
        gate.parent.mkdir(parents=True)
        # The gate appends its argv per call; `--json` answers STUB_GATE_JSON (empty = unreadable)
        # and records the CODEX_HEADROOM_LOG it was handed, so a probe can be proven unlogged.
        gate.write_text('#!/bin/bash\nprintf "%s\\n" "$*" >> "$STUB_GATE_ARGS"\n'
                        'if [ "${1:-}" = --json ]; then printf "%s" "$CODEX_HEADROOM_LOG" > "$STUB_GATE_LOG_ENV"; '
                        'printf "%s" "${STUB_GATE_JSON:-}"; exit 0; fi\n'
                        'printf "%s\\n" "${STUB_ROUTE:-gpt-6-sol medium}"\nexit "${STUB_GATE_RC:-0}"\n')
        gate.chmod(0o755)
        self.gate = gate
        self.gate_env = {}
        self.run_env = {}
        self.out = self.root / "argv.txt"
        self.base = self.root / "base"; self.base.mkdir()
        git("init", "-q", ".", cwd=self.base)
        (self.base / "s.txt").write_text("seed")
        git("add", "-A", cwd=self.base)
        git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "seed", cwd=self.base)
        self.mission = self.root / "m.md"; self.mission.write_text("do the thing")

    def tearDown(self):
        self.tmp.cleanup()

    def spawn(self, cwd, *extra):
        # The caller's own ANTHROPIC_* (a desktop session sets ANTHROPIC_BASE_URL) is not the lane's.
        inherited = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}
        env = dict(inherited, PATH=f"{self.bin}:{os.environ['PATH']}", STUB_OUT=str(self.out),
                   HOME=str(self.home),
                   STUB_GATE_ARGS=str(self.root / "gate-args.txt"),
                   STUB_GATE_LOG_ENV=str(self.root / "gate-log-env.txt"),
                   STUB_ENV=str(self.root / "env.txt"), **{"CODEX_HEADROOM_LOG": "/dev/null", **self.gate_env, **self.run_env})
        for k in ("WORK_STATE_LANE_ROWS", "S2C_CLAUDE_HOME", "LANE_POOL_CLAUDE_USAGE_DIR"):  # the lane row must land under this HOME
            env.pop(k, None)
        if "SPAWN_LANE_POOL_MEASUREMENTS" not in self.run_env:  # only an injected meter counts
            env.pop("SPAWN_LANE_POOL_MEASUREMENTS", None)
        (self.root / "gate-args.txt").unlink(missing_ok=True)
        r = subprocess.run([str(SCRIPT), "--mission", str(self.mission), "--cwd", str(cwd), *extra],
                           capture_output=True, text=True, env=env)
        argv = self.out.read_text().splitlines() if self.out.exists() else []
        return r, argv

    def roots(self, argv):
        for a in argv:
            if a.startswith("sandbox_workspace_write.writable_roots="):
                return a.split("=", 1)[1]
        return ""

    def gate_calls(self):
        p = self.root / "gate-args.txt"
        return p.read_text().splitlines() if p.exists() else []

    def measure(self, codex, *claude, verdict="ok"):
        """Inject a lane_pool.py measurement document (SPAWN_LANE_POOL_MEASUREMENTS)."""
        f = self.root / "pools.json"
        used, expected = codex
        f.write_text(json.dumps({
            "codex": {"used_percent": used, "expected_percent": expected, "verdict": verdict, "stale": False},
            "claude": [{"account": a, "used_percent": u, "expected_percent": e} for a, u, e in claude],
        }))
        self.run_env = dict(self.run_env, SPAWN_LANE_POOL_MEASUREMENTS=str(f))

    def test_unmeasured_default_falls_back_to_claude_and_says_why(self):
        # Live path, Codex at its limit and no Claude usage snapshot: claude fallback.
        self.gate_env = {"STUB_GATE_JSON": json.dumps({"used_percent": 100.0, "expected_percent": 28.0,
                                                      "verdict": "ok", "stale": False})}
        result, argv = self.spawn(self.base)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("-p", argv)
        self.assertEqual(argv[argv.index("--model") + 1], "sonnet")
        self.assertNotIn("workspace-write", argv)
        self.assertEqual(self.gate_calls(), ["--json"], "a claude lane only reads the Codex meter")
        self.assertIn("runtime claude (pool claude; fallback: claude unmeasured, codex at limit", result.stderr)

    def test_a_fresh_claude_snapshot_is_read_on_the_live_path(self):
        # The live reader: ~/.claude/run/claude-usage/<email>.json under the lane's HOME.
        snaps = self.home / ".claude/run/claude-usage"
        snaps.mkdir(parents=True)
        now = time.time()
        (snaps / "one@example.invalid.json").write_text(json.dumps({  # leak-check: allow (fixture address)
            "account": "one@example.invalid", "written_at": now,
            "seven_day": {"used_percentage": 90, "resets_at": now + 3600}}))
        self.gate_env = {"STUB_GATE_JSON": json.dumps({"used_percent": 100.0, "expected_percent": 25.0,
                                                      "verdict": "ok", "stale": False})}
        r, argv = self.spawn(self.base)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("-p", argv)
        self.assertRegex(r.stderr, r"runtime claude \(pool claude:one-[0-9a-f]{8}; claude headless first, largest pace deficit")

    def test_the_codex_probe_is_not_logged_as_a_dispatch(self):
        self.run_env = {"CODEX_HEADROOM_LOG": str(self.root / "dispatch.jsonl")}
        self.spawn(self.base)
        self.assertEqual((self.root / "gate-log-env.txt").read_text(), "/dev/null")

    def test_unreadable_codex_meter_falls_back_to_claude(self):
        for reading in ("", "not json", json.dumps({"used_percent": -1, "verdict": "unknown"})):
            with self.subTest(reading=reading):
                self.gate_env = {"STUB_GATE_JSON": reading}
                r, argv = self.spawn(self.base)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("-p", argv)
                self.assertIn("fallback: claude unmeasured, codex unmeasured", r.stderr)

    def test_codex_gets_the_lane_when_every_claude_account_is_at_limit(self):
        self.measure((1, 28), ("a", 100, 28), ("b", 100, 28))
        r, argv = self.spawn(self.base)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("workspace-write", argv)
        self.assertEqual(self.gate_calls(), ["--route standard"], "injected meter: no live probe")
        self.assertIn("runtime codex (pool codex; every claude account", r.stderr)

    def test_claude_account_with_largest_deficit_gets_the_lane(self):
        self.measure((1, 30), ("a", 70, 70), ("b", 90, 100))
        r, argv = self.spawn(self.base)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("-p", argv)
        self.assertEqual(self.gate_calls(), [])
        self.assertIn("runtime claude (pool claude:b;", r.stderr)
        self.assertIn("cannot select a Claude account", r.stderr)

    def test_an_auto_picked_codex_lane_drops_a_claude_model_for_the_class_route(self):
        # Every documented command passes --model opus; a model pin would make the pick dead.
        self.measure((5, 90), ("a", 100, 90))
        self.gate_env = {"STUB_ROUTE": "gpt-6-sol medium"}
        r, argv = self.spawn(self.base, "--model", "opus", "--class", "research")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(argv[argv.index("-m") + 1], "gpt-6-sol")
        self.assertIn("claude model opus does not apply on codex", r.stderr)
        # The same Claude model on a claude pick is kept.
        self.measure((100, 90), ("a", 5, 90))
        r, argv = self.spawn(self.base, "--model", "opus", "--class", "research")
        self.assertEqual(argv[argv.index("--model") + 1], "opus")

    def test_a_pool_at_its_limit_is_skipped(self):
        self.measure((100, 100), ("a", 20, 0), ("b", 100, 100), verdict="warn")
        r, argv = self.spawn(self.base)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("-p", argv)
        self.assertIn("claude headless first", r.stderr)
        self.assertIn("skipped at limit: claude:b used 100%", r.stderr)

    def test_explicit_runtime_beats_the_measurement(self):
        self.measure((5, 90), ("a", 100, 90))
        r, argv = self.spawn(self.base, "--runtime", "claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("-p", argv)
        self.assertNotIn("runtime claude (pool", r.stderr)
        self.measure((90, 90), ("a", 5, 90))
        r, argv = self.spawn(self.base, "--runtime", "codex")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("workspace-write", argv)

    def decisions(self):
        log = self.home / ".claude/analytics/lane-runtime.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def test_a_claude_only_option_pins_claude_even_when_the_pool_would_pick_codex(self):
        self.measure((5, 90), ("a", 100, 90))
        cfg = self.root / "mcp.json"; cfg.write_text("{}")
        for extra in (("--max-turns", "3"), ("--mode", "acceptEdits"), ("--mcp-config", str(cfg)),
                      ("--worktree", "wt-pin")):
            with self.subTest(extra=extra):
                r, argv = self.spawn(self.base, *extra)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("-p", argv)
                self.assertIn("pinned by claude-only option passed for this lane: " + extra[0], r.stderr)
                self.assertEqual(self.gate_calls(), [])

    def test_an_explicit_mcp_config_pins_claude_says_so_and_logs_it(self):
        self.measure((5, 90), ("a", 100, 90))
        cfg = self.root / "mcp.json"; cfg.write_text("{}")
        r, argv = self.spawn(self.base, "--mcp-config", str(cfg), "--ticket", "T-1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(argv[argv.index("--mcp-config") + 1], str(cfg))
        self.assertIn(f"runtime claude (pinned by claude-only option passed for this lane: --mcp-config {cfg}",
                      r.stderr)
        row = self.decisions()[-1]
        self.assertEqual((row["runtime"], row["decided_by"], row["ticket"]), ("claude", "pinned", "T-1"))
        self.assertIn("--mcp-config", row["reason"])

    def test_an_inherited_lane_mcp_config_does_not_pin(self):
        # Lane cca71a7b (2026-12-03) qualified for Codex and still ran on claude: an inherited
        # LANE_MCP_CONFIG was read as if --mcp-config had been passed.
        self.measure((5, 90), ("a", 100, 90))
        cfg = self.root / "mcp.json"; cfg.write_text("{}")
        self.run_env = dict(self.run_env, LANE_MCP_CONFIG=str(cfg))
        r, argv = self.spawn(self.base)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("workspace-write", argv)
        self.assertNotIn("--mcp-config", argv)
        self.assertNotIn("pinned", r.stderr)
        self.assertIn("runtime codex (pool codex;", r.stderr)
        self.assertIn("ignoring LANE_MCP_CONFIG on a codex lane", r.stderr)
        row = self.decisions()[-1]
        self.assertEqual((row["runtime"], row["decided_by"], row["pool"]), ("codex", "pool", "codex"))
        # An explicit --runtime codex with the same inherited env is no longer refused.
        r, argv = self.spawn(self.base, "--runtime", "codex")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.decisions()[-1]["decided_by"], "explicit")

    def test_a_lane_hook_mcp_config_rides_a_claude_lane_and_never_pins(self):
        # .claude/lane-env.sh is sourced after the pick, so it sees RUNTIME and cannot pin.
        hook = self.base / ".claude/lane-env.sh"; hook.parent.mkdir()
        cfg = self.root / "mcp.json"; cfg.write_text("{}")
        hook.write_text(f'[ "${{RUNTIME:-claude}}" = claude ] || return 0\nexport LANE_MCP_CONFIG={cfg}\n')
        self.measure((5, 90), ("a", 100, 90))
        r, argv = self.spawn(self.base)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("workspace-write", argv)
        self.assertNotIn("pinned", r.stderr)
        self.measure((100, 90), ("a", 5, 90))
        r, argv = self.spawn(self.base)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(argv[argv.index("--mcp-config") + 1], str(cfg))
        self.assertIn("attaching LANE_MCP_CONFIG", r.stderr)
        self.assertNotIn("pinned", r.stderr)

    def test_any_model_runs_on_claude_without_a_reason(self):
        # No --claude-reason, no opus gate, no kill switch: a Claude lane is never taxed.
        for extra in (("--model", "sonnet"), ("--model", "haiku"), ("--model", "opus"),
                      ("--runtime", "claude", "--model", "claude-opus-5-6"),
                      ("--model", "opus", "--class", "research")):
            with self.subTest(extra=extra):
                r, argv = self.spawn(self.base, *extra)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(argv[argv.index("--model") + 1], extra[extra.index("--model") + 1])
                self.assertIn("-p", argv)
                self.assertNotIn("Codex-no", r.stderr)

    def test_claude_reason_flag_is_gone(self):
        r, argv = self.spawn(self.base, "--model", "opus", "--claude-reason", "some long enough reason")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(argv, [])
        self.assertIn("unknown arg --claude-reason", r.stderr)

    def test_lane_row_carries_no_claude_reason(self):
        rows_path = self.home / ".claude/state/lane-parents.jsonl"
        self.run_env = {"CLAUDE_SESSION_ID": "mgr-cli-2"}
        r, _ = self.spawn(self.base, "--model", "opus")
        self.assertEqual(r.returncode, 0, r.stderr)
        row = json.loads(rows_path.read_text().splitlines()[-1])
        self.assertEqual((row["runtime"], row["model"]), ("claude", "opus"))
        self.assertNotIn("claude_reason", row)

    def test_codex_is_explicit_second_runtime(self):
        r, argv = self.spawn(self.base, "--runtime", "codex")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("workspace-write", argv)
        self.assertEqual(self.gate_calls(), ["--route standard"])

    def test_a_codex_only_option_without_runtime_is_refused(self):
        # Never a silent runtime switch: the caller names codex, or drops the option.
        for extra in (("--no-network",), ("--class", "security"), ("--model", "gpt-6-sol")):
            with self.subTest(extra=extra):
                r, argv = self.spawn(self.base, *extra)
                self.assertEqual(r.returncode, 2)
                self.assertEqual(argv, [])
                self.assertIn("--runtime codex", r.stderr)

    def test_claude_only_options_need_no_runtime(self):
        for extra in (("--max-turns", "3"), ("--mode", "acceptEdits")):
            with self.subTest(extra=extra):
                r, argv = self.spawn(self.base, *extra)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("-p", argv)

    def test_no_network_is_refused_on_claude(self):
        r, argv = self.spawn(self.base, "--runtime", "claude", "--no-network")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(argv, [])
        self.assertIn("codex-only", r.stderr)

    def test_explicit_claude_runtime_builds_the_claude_argv(self):
        result, argv = self.spawn(self.base, "--runtime", "claude")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("-p", argv)
        self.assertIn("--output-format", argv)
        # A headless lane has no one to answer a prompt; without this a restrictive --mode hangs.
        self.assertEqual(argv[argv.index("--permission-prompts") + 1], "none")

    def test_claude_lane_pins_fork_off_and_carries_the_headless_marker(self):
        # Since 2.1.302 `-p` forks subagents by default and a fork bypasses the Model-why
        # gate; the marker is what makes serialize-heavy-ops.py keep its deny for lanes.
        self.spawn(self.base, "--runtime", "claude")
        seen = dict(l.split("=", 1) for l in (self.root / "env.txt").read_text().splitlines())
        self.assertEqual(seen["FORK"], "0")
        self.assertEqual(seen["HEADLESS"], "1")

    # ---- model default: specs and implementation run on opus (manager-contract.md, Model policy) ----
    def model_of(self, argv):
        return argv[argv.index("--model") + 1]

    def test_an_implementation_role_defaults_to_opus(self):
        # `fix` shares this branch; its launch needs a live admission ledger, so it is not spawned here.
        for role in ("implementation", "spec"):
            with self.subTest(role=role):
                self.mission.write_text(f"Role: {role}\ndo the thing")
                r, argv = self.spawn(self.base, "--runtime", "claude")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(self.model_of(argv), "opus")

    def test_an_implementation_class_defaults_to_opus(self):
        # The stub commits nothing, so the implementation class's dead-lane check exits 3 afterwards;
        # only the launch argv matters here.
        _, argv = self.spawn(self.base, "--runtime", "claude", "--class", "implementation")
        self.assertEqual(self.model_of(argv), "opus")

    def test_an_explicit_model_beats_the_role_default(self):
        self.mission.write_text("Role: implementation\ndo the thing")
        r, argv = self.spawn(self.base, "--runtime", "claude", "--model", "sonnet")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.model_of(argv), "sonnet")

    def test_no_role_and_no_class_defaults_to_sonnet(self):
        self.mission.write_text("Role: research\ndo the thing")
        r, argv = self.spawn(self.base, "--runtime", "claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.model_of(argv), "sonnet")

    # ---- lane deny list: outward-acting connector verbs are fenced off by default ----
    def deny_token(self, argv):
        hits = [a for a in argv if a.startswith("--disallowedTools")]
        self.assertEqual(len(hits), 1, argv)
        tok = hits[0]
        self.assertTrue(tok.startswith("--disallowedTools="), "space form would swallow the mission")
        self.assertLess(argv.index(tok), argv.index("-p"), "the flag must precede -p")
        return tok.split("=", 1)[1].split(",")

    def test_a_claude_lane_denies_outward_connector_verbs_and_still_gets_its_mission(self):
        self.mission.write_text("do the thing")
        r, argv = self.spawn(self.base, "--runtime", "claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        deny = self.deny_token(argv)
        for rule in ("mcp__*__send_*", "mcp__*__*_post", "mcp__*__share_*", "mcp__*__apply_migration"):
            self.assertIn(rule, deny)
        self.assertEqual(argv[-1], "do the thing", "the mission is the last positional argument")

    def test_machine_local_deny_entries_are_added_from_env_and_file(self):
        local = self.home / ".claude/lane-disallowed-tools.txt"
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_text("# private connectors\nmcp__demo-org__*\n\n")
        self.run_env = dict(self.run_env, LANE_DISALLOWED_TOOLS="mcp__extra__*, mcp__other__write")
        r, argv = self.spawn(self.base, "--runtime", "claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        deny = self.deny_token(argv)
        for rule in ("mcp__demo-org__*", "mcp__extra__*", "mcp__other__write", "mcp__*__send_*"):
            self.assertIn(rule, deny)
        self.assertNotIn("", deny)

    def test_connectors_full_opts_out_of_the_deny_list(self):
        r, argv = self.spawn(self.base, "--runtime", "claude", "--connectors", "full")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([a for a in argv if a.startswith("--disallowedTools")], [])

    def test_connectors_takes_only_full(self):
        r, argv = self.spawn(self.base, "--runtime", "claude", "--connectors", "none")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(argv, [])

    def test_a_codex_lane_carries_no_claude_deny_flag(self):
        r, argv = self.spawn(self.base, "--runtime", "codex")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([a for a in argv if a.startswith("--disallowedTools")], [])

    def test_both_runtimes_record_a_full_lane_row(self):
        # The work-state engine proves a lane live by pid + start time and binds it by lane id; a
        # row with only lane/parent/ts (the legacy shape) is unevaluable.
        # Stub the start-time lookup because sandboxed runs may deny process inspection.
        started = "Wed Nov 25 12:00:00 2026"
        ps = self.bin / "ps"
        ps.write_text('#!/bin/bash\n'
                      '[ "$#" = 4 ] && [ "$1 $2 $3" = "-o lstart= -p" ] || exit 1\n'
                      f"printf '%s\\n' '{started}'\n")
        ps.chmod(0o755)
        rows_path = self.home / ".claude/state/lane-parents.jsonl"
        self.run_env = {"CLAUDE_SESSION_ID": "mgr-cli-1", "LANE_RECORD_OUTFILE": str(self.root / "lane.out")}
        self.spawn(self.base, "--runtime", "claude")
        self.spawn(self.base, "--runtime", "codex")
        rows = [json.loads(x) for x in rows_path.read_text().splitlines()]
        self.assertEqual([r["runtime"] for r in rows], ["claude", "codex"])
        for r in rows:
            self.assertEqual(r["parent"], "mgr-cli-1")
            self.assertIsInstance(r["pid"], int)
            self.assertEqual(r["pid_start"], started)
            self.assertTrue(r["lane"])
        self.assertEqual(rows[0]["outfile"], str(self.root / "lane.out"))
        self.assertTrue(rows[1]["outfile"])

    def test_auth_death_exits_3_with_the_one_human_step(self):
        # Probed: an empty CLAUDE_CONFIG_DIR run answers envelope subtype:success,
        # is_error:true, rc=1, which a caller cannot tell from a work failure.
        for text in ("Failed to authenticate. API Error: 401", "Not logged in - Please run /login"):
            with self.subTest(text=text):
                self.run_env = {"STUB_RC": "1", "STUB_ENVELOPE": json.dumps(
                    {"type": "result", "subtype": "success", "is_error": True, "result": text})}
                r, _ = self.spawn(self.base, "--runtime", "claude")
                self.assertEqual(r.returncode, 3, r.stderr)
                self.assertIn("claude /login", r.stderr)
                self.assertNotIn(text, r.stdout)
                self.assertIn("LANE RESULT: rc=3 runtime=claude", r.stdout)
                self.assertIn("AUTH DEAD", r.stdout)

    # ---- plan-included API credits ------------------------------------------------------
    def credit_pool(self, days_left=20, codex_used=100):
        run = self.home / ".claude/run"; run.mkdir(parents=True, exist_ok=True)
        (run / "lane-credits.json").write_text(json.dumps({"x": {"renews_day": 14, "max_budget_usd": 7}}))
        doc = self.root / "pools.json"
        doc.write_text(json.dumps({
            "codex": {"used_percent": codex_used, "expected_percent": 50, "verdict": "ok", "stale": False},
            "credits": [{"account": "x", "days_left": days_left}]}))
        self.run_env = dict(self.run_env, SPAWN_LANE_POOL_MEASUREMENTS=str(doc))
        return run / "lane-credits-parked.json"

    def test_a_credits_lane_gets_the_key_helper_and_the_cap_but_no_key(self):
        self.credit_pool()
        self.run_env.update(ANTHROPIC_API_KEY="other", ANTHROPIC_AUTH_TOKEN="other",
                            STUB_WORK='env | grep -c "^ANTHROPIC_" > "$STUB_ENV.keys" || true')
        r, argv = self.spawn(self.base)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(argv[argv.index("--settings") + 1]),
                         {"apiKeyHelper": "security find-generic-password -s lane-credits-x -w"})
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "7")
        self.assertEqual((self.root / "env.txt.keys").read_text().strip(), "0")
        self.assertIn("pool credits:x", r.stderr)

    def test_plan_lanes_never_carry_the_key_helper(self):
        self.credit_pool()
        for extra in (("--runtime", "claude"), ("--max-turns", "3")):
            with self.subTest(extra=extra):
                r, argv = self.spawn(self.base, *extra)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertNotIn("--settings", argv)

    def test_a_spent_or_refused_key_parks_the_pool_and_asks_for_a_respawn(self):
        for text in ("Credit balance is too low", "Credit balance too low · Add funds: https://example.invalid",
                     "Invalid API key · Fix external API key",
                     "Your apiKeyHelper script is failing · This usually means you need to re-authenticate", "Failed to authenticate. API Error: 401"):
            with self.subTest(text=text):
                parked = self.credit_pool()
                parked.unlink(missing_ok=True)
                self.run_env.update(STUB_RC="1", STUB_ENVELOPE=json.dumps(
                    {"type": "result", "subtype": "success", "is_error": True, "result": text}))
                r, _ = self.spawn(self.base)
                self.assertEqual(r.returncode, 3, r.stderr)
                self.assertIn("CREDITS PARKED", r.stdout)
                self.assertNotIn("claude /login", r.stdout + r.stderr)
                self.assertGreater(json.loads(parked.read_text())["x"], time.time())

    def test_a_credits_lane_that_merely_fails_does_not_park_the_pool(self):
        parked = self.credit_pool()
        self.run_env.update(STUB_RC="1", STUB_ENVELOPE=json.dumps(
            {"type": "result", "subtype": "success", "is_error": True, "result": "Failed to push the branch"}))
        r, _ = self.spawn(self.base)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertFalse(parked.exists())

    def test_an_unlaunchable_credits_pool_falls_back_to_the_plan_login(self):
        self.credit_pool()
        (self.home / ".claude/run/lane-credits.json").unlink()
        r, argv = self.spawn(self.base)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("--settings", argv)
        self.assertNotIn("--max-budget-usd", argv)
        self.assertIn("fallback: credits:x is not launchable", r.stderr)

    def test_a_non_auth_error_envelope_is_re_emitted_and_fails(self):
        env = json.dumps({"type": "result", "subtype": "success", "is_error": True,
                          "result": "Failed to push the branch"})
        for rc in ("0", "1"):
            with self.subTest(rc=rc):
                self.run_env = {"STUB_RC": rc, "STUB_ENVELOPE": env}
                r, _ = self.spawn(self.base, "--runtime", "claude")
                self.assertEqual(r.returncode, 1, r.stderr)
                # The envelope is re-emitted unchanged; only the LANE RESULT block trails it.
                self.assertTrue(r.stdout.startswith(env + "\n"), r.stdout)
                self.assertIn("LANE RESULT: rc=1 runtime=claude", r.stdout)

    # ---- LANE RESULT: the trailing block a run_in_background caller reads ---------------
    def result_block(self, stdout):
        lines = stdout.splitlines()
        heads = [i for i, l in enumerate(lines) if l.startswith("LANE RESULT: ")]
        self.assertEqual(len(heads), 1, stdout)
        return lines[heads[0]], lines[heads[0] + 1:]

    def test_lane_result_block_ends_a_claude_lane_with_its_last_five_lines(self):
        text = "\n".join("line %d" % i for i in range(1, 8))
        self.run_env = {"STUB_ENVELOPE": json.dumps(
            {"type": "result", "subtype": "success", "is_error": False, "result": text})}
        r, _ = self.spawn(self.base, "--runtime", "claude")
        self.assertEqual(r.returncode, 0, r.stderr)
        head, tail = self.result_block(r.stdout)
        self.assertRegex(head, r"^LANE RESULT: rc=0 runtime=claude lane=[0-9a-f-]{36} artifact=none "
                               r"outfile=none mission=%s$" % self.mission)
        self.assertEqual(tail, ["  line %d" % i for i in range(3, 8)])

    def test_lane_result_block_names_the_codex_outfile_separately_from_the_artifact(self):
        # The research class used to exec codex, which skipped any trailing output. The outfile
        # exists for every launched lane, so it is never the artifact (2026-11-25).
        outfile = self.root / "codex-last.txt"
        outfile.write_text("done\nartifact at /x/report.md\n")
        self.run_env = {"LANE_OUT": str(outfile)}
        r, _ = self.spawn(self.base, "--runtime", "codex", "--class", "research")
        self.assertEqual(r.returncode, 0, r.stderr)
        head, tail = self.result_block(r.stdout)
        self.assertRegex(head, r"^LANE RESULT: rc=0 runtime=codex lane=codex-lane-[0-9a-f-]{36} artifact=none "
                               r"outfile=%s mission=%s$" % (outfile, self.mission))
        self.assertEqual(tail, ["  done", "  artifact at /x/report.md"])

    def test_lane_result_block_prints_on_early_failure(self):
        r, _ = self.spawn(self.base, "--no-such-flag")
        self.assertEqual(r.returncode, 2)
        head, tail = self.result_block(r.stdout)
        self.assertEqual(head, "LANE RESULT: rc=2 runtime=none lane=none artifact=none outfile=none "
                               "mission=%s" % self.mission)
        self.assertEqual(tail, [])

    # ---- artifact= is what the lane produced; lane= is what a manager binds ---------
    def field(self, head, name):
        return next(t.split("=", 1)[1] for t in head.split() if t.startswith(name + "="))

    def linked(self, name="lane-report"):
        path = self.base / ".claude/worktrees" / name
        git("worktree", "add", "-q", "-b", "worktree-" + name, str(path), cwd=self.base)
        git("remote", "add", "origin", "https://example.invalid/o/r.git", cwd=self.base)
        return path.resolve()

    def test_a_lane_that_committed_and_opened_a_pr_reports_both(self):
        # Observed 2026-11-25: keel#44 opened from branch worktree-lane-report,
        # LANE RESULT said artifact=none.
        lane = self.linked()
        pr = "https://github.com/o/r/pull/44"
        for runtime in ("claude", "codex"):
            with self.subTest(runtime=runtime):
                (self.root / "gh-args.txt").unlink(missing_ok=True)
                self.run_env = {"STUB_WORK": COMMIT + "; " + COMMIT, "STUB_GH_ARGS": str(self.root / "gh-args.txt"),
                                "STUB_GH_JSON": json.dumps([{"url": pr, "state": "OPEN",
                                                             "createdAt": "2020-01-01T00:00:00Z"}])}
                r, _ = self.spawn(lane, "--runtime", runtime, "--class", "implementation")
                self.assertEqual(r.returncode, 0, r.stderr)
                items = self.field(self.result_block(r.stdout)[0], "artifact").split(",")
                self.assertRegex(items[0], r"^commits:[0-9a-f]{7}\.\.[0-9a-f]{7}\(2\)$")
                self.assertEqual(items[1:], ["pr:" + pr])
                self.assertIn("--head worktree-lane-report",
                              (self.root / "gh-args.txt").read_text())

    def test_a_pre_existing_pr_with_no_new_commits_is_not_an_artifact(self):
        lane = self.linked()
        self.run_env = {"STUB_GH_JSON": json.dumps([{"url": "https://github.com/o/r/pull/1", "state": "OPEN",
                                                     "createdAt": "2020-01-01T00:00:00Z"}])}
        r, _ = self.spawn(lane, "--runtime", "claude")
        self.assertEqual(self.field(self.result_block(r.stdout)[0], "artifact"), "none")

    def test_a_pr_opened_during_the_run_counts_without_commits(self):
        lane = self.linked()
        pr = "https://github.com/o/r/pull/6"
        self.run_env = {"STUB_GH_JSON": json.dumps([{"url": pr, "state": "OPEN",
                                                     "createdAt": "2999-01-01T00:00:00Z"}])}
        r, _ = self.spawn(lane, "--runtime", "claude")
        self.assertEqual(self.field(self.result_block(r.stdout)[0], "artifact"), "pr:" + pr)

    def test_a_mission_declared_artifact_written_during_the_run_is_reported(self):
        self.mission.write_text("write the report\nArtifact: `out/report.md`\n- Artifact: out/never.md\n")
        (self.base / "out").mkdir()
        self.run_env = {"STUB_WORK": "printf x > out/report.md"}
        r, _ = self.spawn(self.base, "--runtime", "codex")
        self.assertEqual(self.field(self.result_block(r.stdout)[0], "artifact"),
                         "path:%s" % (self.base / "out/report.md").resolve())

    def test_a_lane_that_did_nothing_reports_artifact_none(self):
        self.mission.write_text("Artifact: s.txt\n")  # exists, but untouched by the lane
        for runtime in ("claude", "codex"):
            with self.subTest(runtime=runtime):
                r, _ = self.spawn(self.base, "--runtime", runtime)
                self.assertEqual(self.field(self.result_block(r.stdout)[0], "artifact"), "none")

    def test_the_codex_lane_id_is_announced_and_matches_its_row_and_outfile(self):
        # a Codex lane stayed UNBOUND: its key was printed nowhere and its outfile used a
        # second uuid, so the manager had no id to `carrier --type lane --id` with.
        rows_path = self.home / ".claude/state/lane-parents.jsonl"
        self.run_env = {"CLAUDE_SESSION_ID": "mgr-cli-1"}
        for runtime in ("codex", "claude"):
            with self.subTest(runtime=runtime):
                r, _ = self.spawn(self.base, "--runtime", runtime)
                row = json.loads(rows_path.read_text().splitlines()[-1])
                self.assertEqual(self.field(self.result_block(r.stdout)[0], "lane"), row["lane"])
                self.assertIn("lane id %s (bind: work_state.py carrier --type lane --id %s)"
                              % (row["lane"], row["lane"]), r.stderr)
                if runtime == "codex":
                    self.assertEqual(Path(row["outfile"]).name, row["lane"] + ".json")

    def test_lane_result_block_carries_a_failed_lane_rc(self):
        self.run_env = {"STUB_RC": "7"}
        r, _ = self.spawn(self.base, "--runtime", "claude")
        self.assertEqual(r.returncode, 7)
        head, _ = self.result_block(r.stdout)
        self.assertTrue(head.startswith("LANE RESULT: rc=7 runtime=claude "), head)

    # ---- Claude account preflight: preferred login is named in a private file -----------
    # Synthetic addresses only (example.invalid): this repo is public.
    PREFERRED = "lane-owner@example.invalid"
    OTHER = "someone-else@example.invalid"

    def account_spawn(self, auth_json=None, auth_rc="0", pref=PREFERRED, runtime="claude"):
        rows_path = self.home / ".claude/state/lane-parents.jsonl"
        if rows_path.exists():
            rows_path.unlink()
        pref_file = self.home / ".claude/run/preferred-claude-account"
        pref_file.parent.mkdir(parents=True, exist_ok=True)
        if pref is None:
            pref_file.unlink(missing_ok=True)
        else:
            pref_file.write_text(pref + "\n")
        self.run_env = {"CLAUDE_SESSION_ID": "mgr-acct", "STUB_AUTH_RC": auth_rc,
                        "STUB_AUTH_LOG": str(self.root / "auth.log"),
                        "STUB_AUTH_JSON": auth_json if auth_json is not None else ""}
        r, argv = self.spawn(self.base, "--runtime", runtime)
        row = json.loads(rows_path.read_text().splitlines()[-1])
        return r, argv, row

    def assert_no_email(self, r, row):
        for text in (r.stdout, r.stderr, json.dumps(row)):
            self.assertNotIn("@example.invalid", text)

    def test_preferred_login_matches_quietly(self):
        r, argv, row = self.account_spawn(json.dumps({"loggedIn": True, "email": self.PREFERRED.upper()}))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("-p", argv)
        self.assertNotIn("non-preferred", r.stderr)
        self.assertIs(row["account_preferred"], True)
        self.assertEqual((self.root / "auth.log").read_text().split(), ["auth", "status", "--json"])
        self.assert_no_email(r, row)

    def test_non_preferred_login_warns_once_and_continues(self):
        r, argv, row = self.account_spawn(json.dumps({"loggedIn": True, "email": self.OTHER}))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("-p", argv, "a mismatch must never block the lane")
        self.assertEqual(r.stderr.count("lane runs on a non-preferred Claude login; run "
                                        "`claude auth login` as the preferred account"), 1)
        self.assertIs(row["account_preferred"], False)
        self.assert_no_email(r, row)

    def test_absent_preference_file_skips_silently(self):
        r, argv, row = self.account_spawn(json.dumps({"email": self.OTHER}), pref=None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("-p", argv)
        self.assertNotIn("non-preferred", r.stderr)
        self.assertNotIn("account_preferred", row)
        self.assertFalse((self.root / "auth.log").exists(), "no file → no auth probe at all")

    def test_failing_or_unusable_auth_status_is_skipped(self):
        for auth_json, rc in (("", "1"), (json.dumps({"email": self.OTHER}), "1"),
                              ("not json", "0"), (json.dumps({"loggedIn": False}), "0"),
                              (json.dumps(["x"]), "0")):
            with self.subTest(auth_json=auth_json, rc=rc):
                r, argv, row = self.account_spawn(auth_json, auth_rc=rc)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("-p", argv)
                self.assertNotIn("non-preferred", r.stderr)
                self.assertNotIn("account_preferred", row)

    def test_codex_lane_does_not_probe_the_claude_login(self):
        r, _, row = self.account_spawn(json.dumps({"email": self.OTHER}), runtime="codex")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("account_preferred", row)
        self.assertFalse((self.root / "auth.log").exists())

    def test_codex_runtime_grants_the_git_dir(self):
        _, argv = self.spawn(self.base, "--runtime", "codex")
        self.assertIn("workspace-write", argv)
        self.assertIn(str((self.base / ".git").resolve()), self.roots(argv))

    def test_linked_worktree_grants_BOTH_git_dirs(self):
        # The bug this pins: in a linked worktree, objects and refs/heads live in the
        # COMMON dir, outside the workspace. Granting only --absolute-git-dir writes the
        # file and then dies on `Operation not permitted`. Verified against a real lane.
        lane = self.root / "lane"
        git("worktree", "add", "-q", str(lane), "-b", "lane-b", cwd=self.base)
        _, argv = self.spawn(lane, "--runtime", "codex")
        roots = self.roots(argv)
        self.assertIn("worktrees/lane", roots, "per-worktree git dir must be granted")
        self.assertIn(f'"{(self.base / ".git").resolve()}"', roots,
                      "the COMMON git dir must be granted or the lane cannot commit")
        # CLOSED SET, not a floor. The two assertIn calls above name WHICH paths must be
        # granted; on their own they are blind to a THIRD root being added later — a
        # silent widening of the sandbox. Measured 2026-08-25: adding an unconditional
        # third root is caught by test_writable_roots_are_json_encoded_not_interpolated's
        # existing assertEqual(len(parsed), 1), but adding one inside the linked-worktree
        # branch left all 13 tests green. Cardinality closes that hole; keep both
        # assertIn calls, because cardinality alone would not say which two.
        parsed = json.loads(roots)
        self.assertEqual(len(parsed), 2,
                         "a linked worktree must grant exactly the per-worktree dir and "
                         "the common dir, nothing else")

    def test_network_is_OPEN_by_default(self):
        # Founder 2026-12-06: Codex lanes get network. A lane that cannot reach a registry,
        # vendor API or doc page fails on the work it was picked for.
        _, argv = self.spawn(self.base, "--runtime", "codex")
        self.assertIn("sandbox_workspace_write.network_access=true", argv)
        self.assertNotIn("sandbox_workspace_write.network_access=false", argv)

    def test_no_network_closes_egress(self):
        _, argv = self.spawn(self.base, "--runtime", "codex", "--no-network")
        self.assertIn("sandbox_workspace_write.network_access=false", argv)
        self.assertNotIn("sandbox_workspace_write.network_access=true", argv)

    def test_open_network_lane_still_cannot_push(self):
        # Open egress + preserved HOME would hand the lane the operator's push authority.
        # The launcher rewrites every network push URL to a scheme with no transport; a real
        # `git push` from inside the lane must die before it touches the network, while the
        # caller's own GIT_CONFIG_PARAMETERS survives.
        log = self.root / "push.txt"
        self.run_env = dict(self.run_env, GIT_CONFIG_PARAMETERS="'core.caller'='kept'",
                            STUB_WORK=('for u in https://example.invalid/x.git git@example.invalid:x.git '
                                       'ssh://git@example.invalid/x.git; do git push "$u" HEAD; '
                                       f'echo "rc=$?"; done > {log} 2>&1; '
                                       f'git config core.caller >> {log}'))
        r, _ = self.spawn(self.base, "--runtime", "codex")
        out = log.read_text()
        self.assertEqual(out.count("remote-codex-lane-push-denied"), 3, out)
        self.assertNotIn("rc=0", out)
        self.assertIn("kept", out, "the caller's GIT_CONFIG_PARAMETERS must be preserved")

    def test_writable_roots_are_json_encoded_not_interpolated(self):
        # A `"` in a path previously injected ADDITIONAL writable roots (demonstrated
        # granting ~/.ssh, exit 0, no shell metacharacter needed).
        evil = self.root / 'ev"il'
        evil.mkdir()
        git("init", "-q", ".", cwd=evil)
        (evil / "s.txt").write_text("s")
        git("add", "-A", cwd=evil)
        git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "s", cwd=evil)
        _, argv = self.spawn(evil, "--runtime", "codex")
        roots = self.roots(argv)
        self.assertTrue(roots.startswith("["), roots)
        parsed = json.loads(roots)
        self.assertTrue(all(isinstance(r, str) for r in parsed))
        self.assertTrue(any('ev"il' in r for r in parsed), "the real path must survive encoding")
        self.assertEqual(len(parsed), 1, "a quote in the path must not inject extra roots")

    def test_a_lane_output_file_is_requested(self):
        # Claude gets --output-format json so empty output + exit 0 proves it never ran.
        # docs/codex-lane-contract.md requires -o <outfile> for the same classification.
        _, argv = self.spawn(self.base, "--runtime", "codex")
        self.assertIn("-o", argv)

    def test_the_mission_carries_the_session_id_and_no_push_rule(self):
        _, argv = self.spawn(self.base, "--runtime", "codex")
        # The stub records one argv element per LINE, so a multi-line mission spans lines;
        # search the joined text rather than the last line.
        mission = "\n".join(argv)
        self.assertIn("Session-Id: codex-lane-", mission)
        self.assertIn("Do NOT push", mission)
        self.assertIn("report those tests as NOT RUN", mission)

    def test_mcp_config_is_refused_rather_than_silently_dropped(self):
        cfg = self.root / "m.json"; cfg.write_text("{}")
        r, _ = self.spawn(self.base, "--runtime", "codex", "--mcp-config", str(cfg))
        self.assertEqual(r.returncode, 2)
        self.assertIn("claude-only", r.stderr)

    def test_mode_is_refused_rather_than_silently_dropped(self):
        r, _ = self.spawn(self.base, "--runtime", "codex", "--mode", "acceptEdits")
        self.assertEqual(r.returncode, 2)
        self.assertIn("claude-only", r.stderr)

    def test_codex_runtime_never_uses_the_home_isolating_wrapper(self):
        # That wrapper strips git identity; a shipping lane must keep it.
        _, argv = self.spawn(self.base, "--runtime", "codex")
        self.assertNotIn("codex-dispatch.sh", " ".join(argv))

    def test_class_effort_reaches_codex_and_explicit_model_is_preserved(self):
        self.gate_env = {"STUB_ROUTE": "gpt-6-astra high"}
        r, argv = self.spawn(self.base, "--runtime", "codex", "--class", "security",
                             "--model", "gpt-6-sol")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(argv[argv.index("-m") + 1], "gpt-6-sol")
        self.assertIn("model_reasoning_effort=high", argv)
        self.assertEqual(self.gate_calls(), ["--route security"])
        self.assertEqual(r.stderr.count("codex effort high (route for class security)"), 1)

    def test_explicit_effort_overrides_the_codex_route(self):
        self.gate_env = {"STUB_ROUTE": "gpt-6-sol xhigh"}
        for effort in ("low", "medium", "high", "xhigh"):
            with self.subTest(effort=effort):
                r, argv = self.spawn(self.base, "--runtime", "codex", "--effort", effort)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual([a for a in argv if a.startswith("model_reasoning_effort=")],
                                 [f"model_reasoning_effort={effort}"])
                self.assertEqual(r.stderr.count(f"codex effort {effort} (explicit --effort)"), 1)

    def test_auto_picked_codex_honors_explicit_effort(self):
        self.measure((40, 90), ("a", 100, 90))
        r, argv = self.spawn(self.base, "--effort", "high")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("model_reasoning_effort=high", argv)
        self.assertEqual(r.stderr.count("codex effort high (explicit --effort)"), 1)

    def test_codex_refuses_unsupported_explicit_effort_before_launch(self):
        self.measure((40, 90), ("a", 100, 90))
        for runtime in (("--runtime", "codex"), ()):
            for effort in ("max", "bogus"):
                with self.subTest(runtime=runtime, effort=effort):
                    r, argv = self.spawn(self.base, *runtime, "--effort", effort)
                    self.assertEqual(r.returncode, 2, r.stderr)
                    self.assertEqual(argv, [])
                    self.assertIn(f"got '{effort}'", r.stderr)
                    self.assertIn("low|medium|high|xhigh", r.stderr)

    def test_claude_keeps_default_and_explicit_effort(self):
        for flags, expected in (((), "medium"), (("--effort", "max"), "max")):
            with self.subTest(flags=flags):
                r, argv = self.spawn(self.base, "--runtime", "claude", *flags)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(argv[argv.index("--effort") + 1], expected)

    def test_warning_and_unknown_cap_routes_dispatch(self):
        for rc in ("0", "1"):
            with self.subTest(rc=rc):
                self.gate_env = {"STUB_GATE_RC": rc}
                r, argv = self.spawn(self.base, "--runtime", "codex")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("model_reasoning_effort=medium", argv)

    def test_refusal_and_errors_prevent_even_explicit_model_launch(self):
        for rc in ("2", "3", "127"):
            with self.subTest(rc=rc):
                self.gate_env = {"STUB_GATE_RC": rc}
                r, argv = self.spawn(self.base, "--runtime", "codex", "--model", "gpt-6-astra",
                                     "--effort", "high")
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertEqual(argv, [])

    def test_missing_gate_and_malformed_routes_refuse(self):
        for route in ("CLAUDE high", "gpt-6-sol", "gpt-6-sol bogus", "gpt-6-sol medium extra",
                      "gpt-6-sol medium\ngpt-6-astra high", ""):
            with self.subTest(route=route):
                self.gate.write_text('#!/bin/bash\nprintf "%s" ' + __import__("shlex").quote(route) + '\n')
                r, argv = self.spawn(self.base, "--runtime", "codex")
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertEqual(argv, [])
        self.gate.unlink()
        r, argv = self.spawn(self.base, "--runtime", "codex")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(argv, [])

    def test_claude_rejects_unsupported_class(self):
        r, argv = self.spawn(self.base, "--runtime", "claude", "--class", "security")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(argv, [])

    def test_an_unknown_runtime_is_rejected(self):
        r, _ = self.spawn(self.base, "--runtime", "bogus")
        self.assertEqual(r.returncode, 2)
        self.assertIn("claude|codex", r.stderr)

    def test_worktree_flag_is_refused_on_codex(self):
        # Codex has no --worktree equivalent; failing loudly beats spawning in the wrong dir.
        r, _ = self.spawn(self.base, "--runtime", "codex", "--worktree", "x")
        self.assertEqual(r.returncode, 2)
        self.assertIn("claude-only", r.stderr)


if __name__ == "__main__":
    unittest.main()
