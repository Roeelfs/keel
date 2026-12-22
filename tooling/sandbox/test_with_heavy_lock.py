#!/usr/bin/env python3
"""Regression tests for heavy-op admission and its shell preflight hook.

stdlib only: ``python3 tooling/sandbox/test_with_heavy_lock.py``.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

from resource_test_support import isolated_hook, isolated_wrapper


HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
WRAPPER = os.path.join(REPO, "tooling", "sandbox", "with-heavy-lock")
HOOK = os.path.join(REPO, ".claude", "hooks", "serialize-heavy-ops.py")


def run_hook(command, with_wrapper_on_path=True, hook=None, arguments=(), cwd=None, headless=False, **tool_input):
    """Feed a command to the hook; exit 2 means the shell call is denied.

    `cwd` (when given) is sent at the top level of the payload, matching the real
    PreToolUse request shape from both Claude and Codex. `headless` sets the marker
    spawn-lane.sh puts on every lane; it is otherwise scrubbed so a test run from inside
    a lane stays hermetic.
    """
    with tempfile.TemporaryDirectory() as bindir:
        env = dict(os.environ)
        env.pop("CYNAP_HEADLESS_LANE", None)
        if headless:
            env["CYNAP_HEADLESS_LANE"] = "1"
        if with_wrapper_on_path:
            os.symlink(WRAPPER, os.path.join(bindir, "with-heavy-lock"))
            env["PATH"] = bindir + os.pathsep + env.get("PATH", "")
        else:
            env["PATH"] = bindir
        payload = {"tool_input": {"command": command, **tool_input}}
        if cwd is not None:
            payload["cwd"] = cwd
        completed = subprocess.run(
            [*([hook] if hook else [sys.executable, HOOK]), *arguments],
            input=json.dumps(payload),
            capture_output=True, text=True, env=env,
        )
    return completed


def isolated_runner(home, **updates):
    """Make a fixture-only account home and matching runner executable."""
    keel = os.path.join(home, ".keel")
    os.mkdir(keel)
    with open(os.path.join(keel, "resource-policy.json"), "w", encoding="utf-8") as handle:
        json.dump({"min_free_percent": 0, "max_load_per_core": 0, "protected_apps": []}, handle)
    env = dict(os.environ, HOME=home, KEEL_HEAVY_POLL_SECONDS="0.05")
    env.update(updates)
    return isolated_wrapper(home), env


class OneSlotOnly(unittest.TestCase):
    def test_slot_count_cannot_be_inflated_by_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            first_started = os.path.join(directory, "first-started")
            first_finished = os.path.join(directory, "first-finished")
            second_started = os.path.join(directory, "second-started")
            wrapper, env = isolated_runner(directory, KEEL_HEAVY_SLOTS="99")
            first_body = (
                "import pathlib,time; pathlib.Path(%r).touch(); time.sleep(.35); pathlib.Path(%r).touch()"
                % (first_started, first_finished)
            )
            second_body = "import pathlib; pathlib.Path(%r).touch()" % second_started
            first = subprocess.Popen([wrapper, sys.executable, "-c", first_body], env=env)
            second = None
            try:
                deadline = time.monotonic() + 60
                while not os.path.exists(first_started) and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertTrue(os.path.exists(first_started))
                second = subprocess.Popen([wrapper, sys.executable, "-c", second_body], env=env)
                time.sleep(.12)
                self.assertFalse(os.path.exists(second_started),
                                 "KEEL_HEAVY_SLOTS must not allow a second command body")
                self.assertEqual(first.wait(timeout=60), 0)
                self.assertEqual(second.wait(timeout=60), 0)
                self.assertTrue(os.path.exists(first_finished))
                self.assertTrue(os.path.exists(second_started))
            finally:
                for child in (first, second):
                    if child is not None and child.poll() is None:
                        child.kill()
                        child.wait(timeout=5)


class HeredocNotCommand(unittest.TestCase):
    def test_heredoc_body_mentioning_heavy_ops_is_allowed(self):
        for body_command in ("pnpm install", "pnpm test", "npx cdk deploy --all",
                             "next build", "npx vitest run x.test.ts"):
            command = "cat > notes.md <<EOF\nSetup:\n%s\nEOF" % body_command
            self.assertEqual(run_hook(command).returncode, 0, body_command)

    def test_quoted_delimiter_and_dash_form_are_allowed(self):
        self.assertEqual(run_hook("cat > r.md <<'DOC'\npnpm install\nDOC").returncode, 0)
        self.assertEqual(run_hook("cat > r.md <<-DOC\n\tpnpm test\n\tDOC").returncode, 0)

    def test_real_command_after_a_heredoc_still_fires(self):
        self.assertEqual(run_hook("cat > n.md <<EOF\nhello\nEOF\npnpm test").returncode, 2)


class QuotedDataVsExecution(unittest.TestCase):
    def test_quoted_search_data_is_allowed(self):
        self.assertEqual(run_hook('grep -rn "pnpm install" docs/').returncode, 0)
        self.assertEqual(run_hook('grep -E "lint|pnpm test:unit" package.json').returncode, 0)
        self.assertEqual(run_hook('echo "remember to run pnpm install later"').returncode, 0)

    def test_shell_c_payload_is_executed_and_denied(self):
        self.assertEqual(run_hook("bash -c 'pnpm test'").returncode, 2)
        self.assertEqual(run_hook('zsh -lc "pnpm install"').returncode, 2)
        self.assertEqual(run_hook("eval 'pnpm test'").returncode, 2)


class VitestUpdateSwallowsPath(unittest.TestCase):
    """vitest declares `-u, --update [type]`, so a path right after it is the value and the whole suite runs."""

    NEXT = "next: vitest run <file> -u"

    def test_update_flag_before_a_path_is_refused_with_the_fix(self):
        for command in ("vitest run -u src/a.test.ts", "vitest run --update src/a.test.ts", "vitest -u run a.test.ts",
                        "npx vitest run -u a.test.ts", "pnpm exec vitest run -u a.test.ts b.test.ts",
                        "pnpm --filter @acme/backend exec vitest run --update a.test.ts 2>&1 | tail -8",
                        "node node_modules/vitest/vitest.mjs run -u a.test.ts",
                        "cd /x && CI=true npx vitest run \\\n  -u \\\n  a.test.ts",
                        "with-heavy-lock pnpm exec vitest run -u a.test.ts",
                        "timeout 600 /x/with-heavy-lock --hold -- npx vitest run -u a.test.ts",
                        "bash -c 'with-heavy-lock npx vitest run -u a.test.ts'",
                        "bash -c 'ls' && npx vitest run -u a.test.ts"):
            for runtime in ("claude", "codex"):
                with self.subTest(command=command, runtime=runtime):
                    result = run_hook(command, arguments=("--runtime", runtime))
                    self.assertEqual(result.returncode, 2)
                    self.assertIn(self.NEXT, result.stderr)

    def test_forms_that_keep_the_file_filter_are_not_refused(self):
        for command in ("vitest run a.test.ts -u", "npx vitest run a.test.ts --update", "vitest run --update=true a.test.ts",
                        "vitest run -u=true a.test.ts", "vitest run -u new a.test.ts", "vitest run -u --coverage a.test.ts",
                        "pnpm exec vitest run a.test.ts -u 2>&1 | tail -8", "vitest run a.test.ts -u > out.log",
                        "vitest run a.test.ts -u && git diff", "vitest run a.test.ts -u  # refresh\nls", "npx jest -u a.test.ts",
                        "echo vitest run -u a.test.ts", "git commit -m 'vitest run -u a.test.ts'"):
            with self.subTest(command=command):
                self.assertNotIn(self.NEXT, run_hook(command, arguments=("--runtime", "claude")).stderr)


class UnparseableCommand(unittest.TestCase):
    def test_light_command_with_unbalanced_quoting_is_allowed(self):
        for command in ('grep -n "could not parse .claude/hooks/serialize-heavy-ops.py',
                        "git commit -m 'fix install docs", "echo it's done", "ls \\",
                        "pnpm outdated 'x", 'eval "echo \'unclosed"'):
            with self.subTest(command=command):
                result = run_hook(command)
                self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_heavy_token_in_unparseable_text_is_denied(self):
        for command in ('grep "x && pnpm test', "npx vitest run 'a.test.ts", "bash -c 'pnpm install",
                        'cdk deploy "x', 'with-heavy-lock pnpm test "x', 'yarn "', "next build 'x",
                        'turbo run build "', 'pn""pm --filter web test "', "node_modules/.bin/jest '",
                        'bash -c "pnpm test \'x"', 'grep "pnpm install docs/'):
            with self.subTest(command=command):
                result = run_hook(command)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("could not parse this command", result.stderr)


class HeavyCommandCorpus(unittest.TestCase):
    def test_package_root_flag_and_env_unset_are_not_command_names(self):
        for command in ('pnpm -w test', 'env -u DEBUG pnpm test', 'node node_modules/vitest/vitest.js run'):
            with self.subTest(command=command):
                self.assertEqual(run_hook(command).returncode, 2)

    def test_unwrapped_heavy_commands_are_denied(self):
        commands = (
            "pnpm test", "pnpm --filter @acme/backend test", "pnpm --silent test",
            "npx vitest run a.test.ts", "node node_modules/vitest/vitest.mjs run",
            "npx cdk synth", "pnpm install", "yarn", "yarn --immutable",
            "next build", "turbo run build --filter=web",
        )
        for command in commands:
            self.assertEqual(run_hook(command).returncode, 2, command)

    def test_marker_forgery_and_partial_wrapping_do_not_bypass_the_hook(self):
        commands = (
            "KEEL_HEAVY_LOCK_HELD=1 pnpm test",
            "with-heavy-lock pnpm test; pnpm test",
            "with-heavy-lock pnpm test && node node_modules/vitest/vitest.mjs run",
        )
        for command in commands:
            self.assertEqual(run_hook(command).returncode, 2, command)

    def test_one_fully_wrapped_heavy_command_is_allowed(self):
        self.assertEqual(run_hook("with-heavy-lock pnpm --filter @acme/backend test").returncode, 0)


class FailClosed(unittest.TestCase):
    def test_missing_wrapper_denies_heavy_command(self):
        result = run_hook("pnpm test", with_wrapper_on_path=False)
        self.assertEqual(result.returncode, 2)

    def test_light_commands_remain_allowed_without_wrapper(self):
        for command in ("git status --porcelain", "pnpm outdated", "yarn --version", "ls -la"):
            self.assertEqual(run_hook(command, with_wrapper_on_path=False).returncode, 0, command)


TODAY_RULES = {"project-verify": ["verify", "e2e"], "slow-setup": ["*"]}
BACKGROUND_RULES = {**TODAY_RULES,
                    "background_required": {"project-verify": ["verify"], "slow-setup": ["*"]}}
CLAUDE_TEXT = "re-run with run_in_background: true; the harness re-invokes you when it exits."


class CodexSandboxRefusal(unittest.TestCase):
    """A Codex sandbox cannot write the lock dir; the refusal must say tests did NOT run."""

    def run_main(self, error, codex_sandbox):
        import contextlib
        import io
        from unittest import mock
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import heavy_runner
        env = dict(os.environ)
        env.pop("CODEX_SANDBOX", None)
        if codex_sandbox:
            env["CODEX_SANDBOX"] = "seatbelt"
        stderr = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(heavy_runner, "load_policy", side_effect=error), \
                mock.patch.object(sys, "argv", ["with-heavy-lock", "true"]), \
                contextlib.redirect_stderr(stderr):
            rc = heavy_runner.main()
        return rc, stderr.getvalue()

    def test_permission_error_in_a_codex_sandbox_says_tests_not_run(self):
        rc, err = self.run_main(PermissionError(1, "Operation not permitted"), True)
        self.assertEqual(rc, 69)
        self.assertIn("resource control unavailable", err)
        self.assertIn("Tests NOT RUN, do not retry; report them as Unverified", err)

    def test_permission_error_outside_codex_keeps_the_plain_refusal(self):
        rc, err = self.run_main(PermissionError(1, "Operation not permitted"), False)
        self.assertEqual(rc, 69)
        self.assertNotIn("NOT RUN", err)

    def test_a_config_error_in_a_codex_sandbox_is_not_labelled_a_sandbox_refusal(self):
        rc, err = self.run_main(ValueError("bad policy"), True)
        self.assertEqual(rc, 69)
        self.assertNotIn("NOT RUN", err)


HEADLESS_TIMEOUT_TEXT = "pass timeout: 7200000"


class BackgroundRequired(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.mkdir(os.path.join(self.tmp.name, ".keel"))
        self.write_rules(BACKGROUND_RULES)
        self.hook = isolated_hook(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write_rules(self, rules):
        with open(os.path.join(self.tmp.name, ".keel", "resource-commands.json"), "w") as handle:
            handle.write(rules if isinstance(rules, str) else json.dumps(rules))

    def check(self, command, *arguments, cwd=None, headless=True, **tool_input):
        # Default to a headless lane: that is the deny contract the tests below pin. The
        # interactive rewrite has its own class (InteractiveRewrite) and passes headless=False.
        return run_hook(command, hook=self.hook, arguments=arguments, cwd=cwd, headless=headless, **tool_input)

    def test_claude_runtime_denies_a_foreground_background_required_command(self):
        commands = ("with-heavy-lock project-verify verify",
                    "with-heavy-lock -- project-verify verify --scope all",
                    "cd repo && with-heavy-lock ./tools/project-verify verify 2>&1 | tail -40",
                    "FLAG=1 with-heavy-lock slow-setup")
        for command in commands:
            for extra in ({}, {"run_in_background": False}):
                with self.subTest(command=command, extra=extra):
                    result = self.check(command, "--runtime", "claude", **extra)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn(CLAUDE_TEXT, result.stderr)

    def test_a_headless_lane_is_told_to_pass_the_long_timeout(self):
        result = self.check("with-heavy-lock project-verify verify", "--runtime", "claude")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(HEADLESS_TIMEOUT_TEXT, result.stderr)

    def test_an_interactive_deny_carries_no_timeout_advice(self):
        # An unsafe pipe keeps the deny interactively; the 10-minute kill is a headless-lane problem.
        result = self.check("with-heavy-lock project-verify verify | sort | head", "--runtime", "claude",
                            headless=False)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertNotIn(HEADLESS_TIMEOUT_TEXT, result.stderr)

    def test_claude_runtime_allows_the_same_command_backgrounded(self):
        result = self.check("with-heavy-lock project-verify verify", "--runtime", "claude",
                            run_in_background=True)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_a_runner_rule_requires_background_for_every_queued_command(self):
        self.write_rules({**TODAY_RULES,
                          "background_required": {"with-heavy-lock": ["*", "!--status", "!--check-lease"]}})
        for command in ("with-heavy-lock pnpm --filter @acme/backend exec vitest run src/a.test.ts",
                        "with-heavy-lock -- npx vitest run",
                        "cd repo && with-heavy-lock slow-setup 2>&1 | tail -5"):
            with self.subTest(command=command):
                denied = self.check(command, "--runtime", "claude")
                self.assertEqual(denied.returncode, 2, denied.stderr)
                self.assertIn(CLAUDE_TEXT, denied.stderr)
                allowed = self.check(command, "--runtime", "claude", run_in_background=True)
                self.assertEqual(allowed.returncode, 0, allowed.stderr)
        for command in ("with-heavy-lock --status", "~/.local/bin/with-heavy-lock --check-lease", "git status"):
            with self.subTest(command=command):
                self.assertEqual(self.check(command, "--runtime", "claude").returncode, 0)
        unwrapped = self.check("pnpm vitest run", "--runtime", "claude")
        self.assertEqual(unwrapped.returncode, 2, unwrapped.stderr)
        self.assertIn("set run_in_background: true", unwrapped.stderr,
                      "the wrap instruction names backgrounding, so the retry is not denied twice")

    def test_read_only_flags_are_never_forced_background_even_with_a_catch_all_rule(self):
        # A `["*"]` rule with no `!` exclusion would otherwise catch with-heavy-lock's own
        # read-only flags too -- these are hardcoded-exempt regardless of what the config says.
        self.write_rules({**TODAY_RULES, "background_required": {"with-heavy-lock": ["*"]}})
        for command in ("with-heavy-lock --admit-preview --class cynap-verify-full --json",
                        "with-heavy-lock --status", "with-heavy-lock --check-lease",
                        "~/.local/bin/with-heavy-lock --admit-preview --class cynap-sandbox --json"):
            with self.subTest(command=command):
                result = self.check(command, "--runtime", "claude")
                self.assertEqual(result.returncode, 0, result.stderr)
        # A real heavy verb under the same catch-all rule is still forced into the background.
        denied = self.check("with-heavy-lock project-verify verify", "--runtime", "claude")
        self.assertEqual(denied.returncode, 2, denied.stderr)

    def test_codex_runtime_gets_running_cell_guidance(self):
        result = self.check("with-heavy-lock project-verify verify", "--runtime", "codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertNotIn("permissionDecision", output)
        text = output["additionalContext"]
        self.assertIn("Keep reading the running cell until it exits; never start a second copy.", text)
        self.assertNotIn("poll", text.lower())
        self.assertNotIn("run_in_background", text)

    def test_no_runtime_argument_keeps_todays_behavior(self):
        result = self.check("with-heavy-lock project-verify verify")
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
        self.assertEqual(self.check("project-verify verify").returncode, 2)

    def test_wrapped_single_file_vitest_stays_allowed_in_the_foreground(self):
        for command in ("with-heavy-lock pnpm exec vitest run src/a.test.ts",
                        "with-heavy-lock npx vitest run -t 'one case' src/a.test.ts"):
            for runtime in ("claude", "codex"):
                with self.subTest(command=command, runtime=runtime):
                    result = self.check(command, "--runtime", runtime)
                    self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_unwrapped_heavy_command_keeps_the_existing_denial(self):
        result = self.check("project-verify verify", "--runtime", "claude")
        self.assertEqual(result.returncode, 2)
        self.assertIn("requires the shared resource runner", result.stderr)
        self.assertNotIn("run_in_background", result.stderr)

    def test_other_verbs_quoted_prose_and_rules_without_the_map_are_unaffected(self):
        for command in ("with-heavy-lock project-verify e2e", "git status",
                        'echo "with-heavy-lock project-verify verify"'):
            with self.subTest(command=command):
                self.assertEqual(self.check(command, "--runtime", "claude").returncode, 0)
        self.write_rules(TODAY_RULES)
        self.assertEqual(self.check("with-heavy-lock project-verify verify", "--runtime", "claude").returncode, 0)
        self.assertEqual(self.check("project-verify verify", "--runtime", "claude").returncode, 2)

    def test_exclusion_entries_keep_a_verb_prefix_in_the_foreground(self):
        self.write_rules({"project-verify": ["verify", "e2e", "!verify --quick"],
                          "slow-setup": ["*", "!status"],
                          "background_required": {"project-verify": ["verify", "e2e", "!verify --quick"],
                                                  "slow-setup": ["*", "!status"]}})
        cases = {"with-heavy-lock project-verify verify": 2,
                 "with-heavy-lock project-verify verify --full": 2,
                 "with-heavy-lock project-verify e2e": 2,
                 "with-heavy-lock project-verify verify --quick": 0,
                 "with-heavy-lock project-verify verify --quick --scope api": 0,
                 "with-heavy-lock project-verify --quick verify": 0,
                 "with-heavy-lock slow-setup": 2,
                 "with-heavy-lock slow-setup status": 0}
        for command, expected in cases.items():
            with self.subTest(command=command):
                self.assertEqual(self.check(command, "--runtime", "claude").returncode, expected)
        # The heavy-command map honours the same exclusions: the excluded form needs no wrapper.
        self.assertEqual(self.check("project-verify verify --quick").returncode, 0)
        self.assertEqual(self.check("project-verify verify --full").returncode, 2)
        self.assertEqual(self.check("slow-setup status").returncode, 0)

    def test_invalid_registration_or_background_map_fails_closed(self):
        for arguments in (("--runtime", "other"), ("--runtime",), ("claude",)):
            with self.subTest(arguments=arguments):
                result = self.check("git status", *arguments)
                self.assertEqual(result.returncode, 2)
                self.assertIn("Reinstall resource hooks", result.stderr)
        self.write_rules({**TODAY_RULES, "background_required": ["project-verify"]})
        result = self.check("git status", "--runtime", "claude")
        self.assertEqual(result.returncode, 2)
        self.assertIn("background_required must map command names", result.stderr)

    def test_malformed_rules_file_fails_closed_even_for_unparseable_light_text(self):
        self.write_rules('{"project-verify": ["verify"')
        for command in ("git status", 'grep "x'):
            with self.subTest(command=command):
                result = self.check(command, "--runtime", "claude")
                self.assertEqual(result.returncode, 2)
                self.assertIn("could not read resource command rules", result.stderr)

    def test_unparseable_text_is_checked_against_configured_rules(self):
        self.write_rules({**TODAY_RULES, "background_required": {"slow-report": ["*"]}})
        result = self.check('./tools/project-verify verify "x', "--runtime", "claude")
        self.assertEqual(result.returncode, 2)
        self.assertIn("names heavy command project-verify", result.stderr)
        result = self.check("slow-report --since 'today", "--runtime", "claude")
        self.assertEqual(result.returncode, 2)
        self.assertIn(CLAUDE_TEXT, result.stderr)
        result = self.check("slow-report --since 'today", "--runtime", "claude", run_in_background=True)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
        self.assertEqual(self.check("other-tool 'x", "--runtime", "claude").returncode, 0)


class InteractiveRewrite(unittest.TestCase):
    """An interactive Claude session gets its heavy command rewritten, not denied; a headless
    lane (CYNAP_HEADLESS_LANE=1, set by spawn-lane.sh) and the Codex runtime keep the deny."""

    RULES = {**TODAY_RULES, "background_required": {"with-heavy-lock": ["*", "!--status", "!--check-lease"]}}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.mkdir(os.path.join(self.tmp.name, ".keel"))
        with open(os.path.join(self.tmp.name, ".keel", "resource-commands.json"), "w") as handle:
            json.dump(self.RULES, handle)
        self.hook = isolated_hook(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, command, runtime="claude", headless=False, **tool_input):
        return run_hook(command, hook=self.hook, arguments=("--runtime", runtime),
                        headless=headless, **tool_input)

    def rewrite(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(output["permissionDecision"], "allow")
        return output["updatedInput"], output["additionalContext"]

    def test_a_single_heavy_command_is_wrapped_and_backgrounded(self):
        updated, note = self.rewrite(self.check("pnpm exec vitest run src/a.test.ts",
                                                description="run the unit", timeout=120000))
        self.assertRegex(updated["command"], r"^\S*with-heavy-lock --hold -- pnpm exec vitest run src/a\.test\.ts$")
        self.assertIs(updated["run_in_background"], True)
        self.assertEqual(updated["description"], "run the unit",
                         "updatedInput replaces the whole tool_input, so every original key must survive")
        self.assertEqual(updated["timeout"], 7200000,
                         "a --hold job has no queue deadline, so it gets the 2-hour background ceiling")
        self.assertIn("rewritten", note)

    def test_only_the_heavy_segment_of_a_chain_is_wrapped(self):
        command = "cd repo && CI=true pnpm test > log 2>&1; echo rc=$? >> log; tail -5 log"
        updated, _ = self.rewrite(self.check(command))
        self.assertRegex(updated["command"], r"^cd repo && CI=true \S*with-heavy-lock --hold -- pnpm test > log 2>&1;"
                                             r" echo rc=\$\? >> log; tail -5 log$")

    def test_a_slow_background_required_command_is_backgrounded_not_denied(self):
        updated, note = self.rewrite(self.check("with-heavy-lock pnpm exec vitest run a.test.ts"))
        self.assertEqual(updated["command"], "with-heavy-lock pnpm exec vitest run a.test.ts")
        self.assertIs(updated["run_in_background"], True)
        self.assertIn("background", note)

    def test_every_heavy_segment_of_a_chain_is_wrapped(self):
        updated, _ = self.rewrite(self.check("pnpm test; echo mid && pnpm build"))
        self.assertRegex(updated["command"], r"^\S*with-heavy-lock --hold -- pnpm test; echo mid && \S*with-heavy-lock --hold -- pnpm build$")
        self.assertIs(updated["run_in_background"], True)

    def test_an_already_wrapped_segment_is_not_wrapped_twice(self):
        updated, _ = self.rewrite(self.check("with-heavy-lock pnpm test && pnpm build"))
        self.assertRegex(updated["command"], r"^with-heavy-lock pnpm test && \S*with-heavy-lock --hold -- pnpm build$")

    def test_a_heavy_chain_piped_into_an_output_filter_is_wrapped_and_backgrounded(self):
        # The live 11-22 friction shape (falsifier 5.1 probe).
        command = "cd /x && pnpm --filter a exec vitest run foo.test.ts 2>&1 | tail -8"
        updated, _ = self.rewrite(self.check(command))
        self.assertRegex(updated["command"],
                         r"^cd /x && \S*with-heavy-lock --hold -- pnpm --filter a exec vitest run foo\.test\.ts 2>&1 \| tail -8$")
        self.assertIs(updated["run_in_background"], True)
        for filt in ("head -20", "grep -E 'FAIL|passed'", "wc -l"):
            with self.subTest(filt=filt):
                updated, _ = self.rewrite(self.check("pnpm test 2>&1 | " + filt))
                self.assertTrue(updated["command"].endswith("| " + filt), updated["command"])

    def test_an_already_wrapped_command_piped_into_a_filter_is_backgrounded(self):
        updated, note = self.rewrite(self.check("with-heavy-lock pnpm test 2>&1 | tail -5"))
        self.assertEqual(updated["command"], "with-heavy-lock pnpm test 2>&1 | tail -5")
        self.assertIs(updated["run_in_background"], True)
        self.assertIn("background", note)

    def test_an_unsafe_shape_stays_denied(self):
        for command in ("pnpm test & echo hi", "(pnpm test)", "cat <<EOF\nx\nEOF\npnpm test",
                        "pnpm test | sort", "pnpm test | tail -5 | cat", "pnpm test | tail -5; echo done",
                        "pnpm test || true", "pnpm test |& tail -5", "pnpm test | tail -$(echo 5)"):
            with self.subTest(command=command):
                result = self.check(command)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn("requires the shared resource runner", result.stderr)

    def test_the_headless_lane_marker_keeps_the_deny(self):
        # A lane exits at turn end, so a queued rewrite would be lost; it must be refused.
        for command in ("pnpm exec vitest run src/a.test.ts", "with-heavy-lock pnpm exec vitest run a.test.ts"):
            with self.subTest(command=command):
                result = self.check(command, headless=True)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertNotIn("updatedInput", result.stdout)

    def test_the_codex_runtime_never_rewrites(self):
        result = self.check("pnpm exec vitest run src/a.test.ts", runtime="codex")
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertNotIn("updatedInput", result.stdout)


class SelfLockingMarker(unittest.TestCase):
    """A project-command script that owns its own heavy-slot lock can opt out of the runner."""

    RULES = {"project-verify": ["verify", "e2e"]}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.mkdir(os.path.join(self.tmp.name, ".keel"))
        self.write_rules(self.RULES)
        self.hook = isolated_hook(self.tmp.name)
        self.repo = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()
        self.repo.cleanup()

    def write_rules(self, rules):
        with open(os.path.join(self.tmp.name, ".keel", "resource-commands.json"), "w", encoding="utf-8") as handle:
            handle.write(rules if isinstance(rules, str) else json.dumps(rules))

    def write_script(self, relative_path, marker=True, padding_bytes=0):
        path = os.path.join(self.repo.name, relative_path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        body = ""
        if padding_bytes:
            body += "# " + ("x" * padding_bytes) + "\n"
        if marker:
            body += "# keel:self-locking\n"
        body += "#!/usr/bin/env bash\necho hi\n"
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(body)
        os.chmod(path, 0o700)
        return path

    def check(self, command, *arguments, cwd=None, headless=True, **tool_input):
        # Default to a headless lane: that is the deny contract the tests below pin. The
        # interactive rewrite has its own class (InteractiveRewrite) and passes headless=False.
        return run_hook(command, hook=self.hook, arguments=arguments, cwd=cwd, headless=headless, **tool_input)

    def test_marker_present_relative_path_and_payload_cwd_is_allowed(self):
        self.write_script("tooling/sandbox/project-verify")
        result = self.check("tooling/sandbox/project-verify verify", cwd=self.repo.name)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_marker_present_foreground_under_claude_runtime_still_needs_background(self):
        self.write_rules({**self.RULES, "background_required": {"project-verify": ["verify"]}})
        self.write_script("tooling/sandbox/project-verify")
        result = self.check("tooling/sandbox/project-verify verify", "--runtime", "claude", cwd=self.repo.name)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(CLAUDE_TEXT, result.stderr)
        backgrounded = self.check("tooling/sandbox/project-verify verify", "--runtime", "claude",
                                  cwd=self.repo.name, run_in_background=True)
        self.assertEqual((backgrounded.returncode, backgrounded.stdout), (0, ""), backgrounded.stderr)

    def test_marker_absent_is_denied(self):
        self.write_script("tooling/sandbox/project-verify", marker=False)
        result = self.check("tooling/sandbox/project-verify verify", cwd=self.repo.name)
        self.assertEqual(result.returncode, 2)

    def test_marker_past_8192_bytes_is_denied(self):
        self.write_script("tooling/sandbox/project-verify", marker=True, padding_bytes=8200)
        result = self.check("tooling/sandbox/project-verify verify", cwd=self.repo.name)
        self.assertEqual(result.returncode, 2)

    def test_cd_before_the_command_makes_the_payload_cwd_stale(self):
        self.write_script("tooling/sandbox/project-verify")
        command = "cd %s && tooling/sandbox/project-verify verify" % self.repo.name
        result = self.check(command, cwd=self.repo.name)
        self.assertEqual(result.returncode, 2)

    def test_bare_name_is_never_exempt(self):
        result = self.check("project-verify verify", cwd=self.repo.name)
        self.assertEqual(result.returncode, 2)

    def test_absolute_path_with_marker_is_allowed_without_a_payload_cwd(self):
        path = self.write_script("tooling/sandbox/project-verify")
        result = self.check(path + " verify")
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_symlink_to_a_marked_file_is_allowed(self):
        target = self.write_script("tooling/sandbox/project-verify")
        link = os.path.join(self.repo.name, "tooling", "sandbox", "project-verify-link")
        os.symlink(target, link)
        result = self.check("tooling/sandbox/project-verify-link verify", cwd=self.repo.name)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_wrapped_marked_command_stays_allowed(self):
        self.write_script("tooling/sandbox/project-verify")
        result = self.check("with-heavy-lock tooling/sandbox/project-verify verify", cwd=self.repo.name)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_builtin_kind_is_never_exempt_even_with_a_marker_file(self):
        self.write_script("pnpm")  # marker on a file that shares a built-in kind's name
        result = self.check("./pnpm test", cwd=self.repo.name)
        self.assertEqual(result.returncode, 2)

    def test_env_dash_capital_c_disables_the_exemption(self):
        # A marker under the payload cwd must not exempt a script actually resolved elsewhere.
        self.write_script("tooling/sandbox/project-verify")
        command = "env -C /tmp/elsewhere tooling/sandbox/project-verify verify"
        result = self.check(command, cwd=self.repo.name)
        self.assertEqual(result.returncode, 2)

    def test_env_chdir_flag_disables_the_exemption(self):
        self.write_script("tooling/sandbox/project-verify")
        command = "env --chdir=/tmp/elsewhere tooling/sandbox/project-verify verify"
        result = self.check(command, cwd=self.repo.name)
        self.assertEqual(result.returncode, 2)

    def test_pnpm_dir_equals_flag_disables_the_exemption(self):
        self.write_script("tooling/sandbox/project-verify")
        command = "pnpm --dir=/tmp/elsewhere exec tooling/sandbox/project-verify verify"
        result = self.check(command, cwd=self.repo.name)
        self.assertEqual(result.returncode, 2)

    def test_env_var_assignment_is_not_a_chdir_flag(self):
        self.write_script("tooling/sandbox/project-verify")
        result = self.check("env FOO=1 tooling/sandbox/project-verify verify", cwd=self.repo.name)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_git_dash_capital_c_segment_makes_the_payload_cwd_stale(self):
        self.write_script("tooling/sandbox/project-verify")
        command = "git -C /tmp/elsewhere status && tooling/sandbox/project-verify verify"
        result = self.check(command, cwd=self.repo.name)
        self.assertEqual(result.returncode, 2)

    def test_every_cwd_changing_shape_disables_the_exemption(self):
        # The payload cwd holds the marked script; each command actually runs an unmarked copy elsewhere.
        self.write_script("tooling/sandbox/project-verify")
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        copy = os.path.join(elsewhere.name, "tooling", "sandbox", "project-verify")
        os.makedirs(os.path.dirname(copy))
        with open(copy, "w", encoding="utf-8") as handle:
            handle.write("#!/usr/bin/env bash\necho unmarked\n")
        other, run = elsewhere.name, "tooling/sandbox/project-verify verify"
        shapes = [
            "{ cd %s; %s; }" % (other, run),
            "builtin cd %s; %s" % (other, run),
            "eval cd %s; %s" % (other, run),
            "if false; then :; else cd %s; fi; %s" % (other, run),
            "while cd %s; do %s; break; done" % (other, run),
            "f(){ cd %s; }; f; %s" % (other, run),
            "popd; %s" % run,
            "source %s/env; %s" % (other, run),
            ". %s/env; %s" % (other, run),
            "npm exec --prefix %s -- %s" % (other, run),
            "pnpm exec -C %s %s" % (other, run),
            "bash -c 'cd %s; %s'" % (other, run),
        ]
        for command in shapes:
            with self.subTest(command=command):
                self.assertEqual(self.check(command, cwd=self.repo.name).returncode, 2)

    def test_marker_read_never_blocks_on_a_fifo(self):
        # A FIFO swapped in after a regular-file check must not hang the hook on open or read.
        fifo = os.path.join(self.repo.name, "tooling", "sandbox", "project-verify")
        os.makedirs(os.path.dirname(fifo))
        os.mkfifo(fifo)
        probe = ("import pathlib, sys\nsys.path.insert(0, %r)\nimport heavy_command\n"
                 "pathlib.Path.is_file = lambda self: True  # The swap lands after the type check.\n"
                 "print(heavy_command.is_self_locking(%r, None))\n") % (os.path.dirname(HOOK), fifo)
        try:
            result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=5)
        except subprocess.TimeoutExpired:
            self.fail("the marker read blocked on a FIFO")
        self.assertEqual(result.stdout.strip(), "False", result.stderr)

    def test_marked_command_with_redirect_and_pipe_stays_exempt(self):
        self.write_script("tooling/sandbox/project-verify")
        result = self.check("tooling/sandbox/project-verify verify 2>&1 | tail -40", cwd=self.repo.name)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
