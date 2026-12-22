#!/usr/bin/env python3
"""`with-heavy-lock --hold` (2026-12-16): a job past the wait deadline stays queued in the runner's own
process, then exits once with the command's own exit code. Without `--hold` the 75 deferral is
unchanged, because scripted callers read 75 as "never ran" and hand off to CI.

stdlib only: ``python3 tooling/sandbox/test_heavy_lock_hold.py``.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from resource_test_support import isolated_hook, isolated_wrapper

WAIT_SECONDS = 0.3


def wait_for(predicate, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


class HoldFixture(unittest.TestCase):
    """A fixture account home whose free-memory reading is a file the test writes."""

    SLOTS = 1

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        (self.home / '.keel').mkdir()
        (self.home / '.keel/resource-policy.json').write_text(json.dumps({
            'slots': self.SLOTS, 'min_free_percent': 20, 'max_load_per_core': 0, 'protected_apps': [],
            'admission_gap_seconds': 0, 'wait_seconds': WAIT_SECONDS}))
        self.free = self.home / 'free-percent'
        self.free.write_text('90')
        setup = ('heavy_resources.free_percent = lambda: float(Path(%r).read_text())\n'
                 'heavy_resources.total_memory_mb = lambda: 16384.0\n' % str(self.free))
        self.wrapper = isolated_wrapper(self.home, setup)
        self.env = dict(os.environ, KEEL_HEAVY_POLL_SECONDS='0.05',
                        KEEL_GOVERNOR_STATE_DIR=str(self.home / 'governor'))
        self.env.pop('KEEL_HEAVY_WAIT_MAX', None)
        self.env.pop('KEEL_HEAVY_JOB_ID', None)
        self.env.pop('KEEL_PROJECT_GATE', None)
        self.children = []

    def tearDown(self):
        for child in self.children:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)

    def start(self, body, *flags):
        child = subprocess.Popen([self.wrapper, *flags, sys.executable, '-c', body], env=self.env,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.children.append(child)
        return child

    def events(self):
        path = self.home / '.keel/heavy.slots/events.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def held_queued(self):
        return any(e['event'] == 'queued' and e.get('hold') for e in self.events())

    def queue(self):
        return list((self.home / '.keel/heavy.slots/queue').glob('*.json'))


class DeferredIsQueuedThenNotified(HoldFixture):
    def test_a_held_job_outlives_the_deadline_then_exits_once_with_its_own_code(self):
        holding = self.home / 'holding'
        release = self.home / 'release'
        held_ran = self.home / 'held-ran'
        holder = self.start('import pathlib,time; pathlib.Path(%r).touch()\n'
                            'while not pathlib.Path(%r).exists(): time.sleep(.02)' % (str(holding), str(release)))
        self.assertTrue(wait_for(holding.exists), 'the first job never started')

        # Unchanged contract: without --hold the deadline still defers with 75 and runs nothing.
        plain = self.start('raise SystemExit(0)')
        self.assertEqual(plain.wait(timeout=60), 75)  # The deferral snapshot can take ~10 s.
        self.assertIn('DEFERRED', plain.stderr.read())

        held = self.start('import pathlib; pathlib.Path(%r).touch(); raise SystemExit(7)' % str(held_ran),
                          '--hold', '--')
        self.assertTrue(wait_for(self.held_queued, 30), 'the held job never queued')
        time.sleep(WAIT_SECONDS * 4)  # Well past the deadline that deferred the plain job.
        self.assertIsNone(held.poll(), 'a --hold job must not defer at the wait deadline')
        self.assertFalse(held_ran.exists(), 'the held job ran while the slot was taken')
        self.assertEqual(len(self.queue()), 1, 'the held job must keep exactly one queue ticket')

        release.touch()
        self.assertEqual(holder.wait(timeout=60), 0)
        self.assertEqual(held.wait(timeout=60), 7, 'the one exit carries the command\'s own exit code')
        self.assertTrue(held_ran.exists())
        stderr = held.stderr.read()
        self.assertIn('held until a slot admits it (--hold)', stderr)
        self.assertNotIn('DEFERRED', stderr)

        queued = [e for e in self.events() if e['event'] == 'queued' and e.get('hold')]
        self.assertEqual(len(queued), 1)
        job_id = queued[0]['job_id']
        mine = [e['event'] for e in self.events() if e.get('job_id') == job_id
                and e['event'] in ('deferred', 'started', 'completed')]
        self.assertEqual(mine, ['started', 'completed'], 'exactly one run and one completion, no deferral')
        self.assertEqual(self.queue(), [], 'the ticket is removed once the job is admitted')


class HeldJobRechecksPressure(HoldFixture):
    SLOTS = 3

    def test_a_held_job_waits_out_memory_pressure_and_runs_only_once_it_clears(self):
        ran = self.home / 'ran'
        self.free.write_text('5')  # Below min_free_percent: memory_pressure on every claim.
        held = self.start('import pathlib; pathlib.Path(%r).touch(); raise SystemExit(3)' % str(ran),
                          '--hold', '--')
        self.assertTrue(wait_for(self.held_queued, 30), 'the held job never queued')
        time.sleep(WAIT_SECONDS * 4)
        self.assertIsNone(held.poll(), 'memory pressure must keep a --hold job queued, not defer it')
        self.assertFalse(ran.exists(), 'a held job ran under memory pressure')
        self.assertNotIn('deferred', [e['event'] for e in self.events()])

        self.free.write_text('90')
        self.assertEqual(held.wait(timeout=60), 3)
        self.assertTrue(ran.exists())


class BundleStepsQueueSeparately(HoldFixture):
    """A script with several heavy steps never holds the slot across them (2026-12-22)."""

    def script(self, prefix, steps=2):
        runner = self.home / 'vitest'
        runner.write_text('#!/bin/sh\necho "$1" >> "%s/ran"\n' % self.home)
        runner.chmod(0o700)
        path = self.home / 'bundle.sh'
        path.write_text('#!/bin/bash\necho start # a comment must not join the next line\n'
                        + ''.join(f'{prefix}{runner} step{n}\n' for n in range(steps)))
        path.chmod(0o700)
        return path

    def run_command(self, *command):
        return subprocess.run([str(part) for part in command], env=self.env, capture_output=True, text=True, timeout=60)

    def ran(self):
        path = self.home / 'ran'
        return path.read_text().split() if path.exists() else []

    def started(self):
        return [e['executable'] for e in self.events() if e['event'] == 'started']

    def test_a_bundle_is_refused_held_or_not_before_anything_runs(self):
        script = self.script('')
        for command in (['--hold', '--', 'bash', script], ['--', script], ['zsh', script]):
            result = self.run_command(self.wrapper, *command)
            self.assertEqual(result.returncode, 64, result.stderr)
            self.assertTrue(result.stderr.startswith('next: '), result.stderr)
        self.assertEqual((self.ran(), self.events()), ([], []))

    def test_queued_steps_each_take_their_own_slot(self):
        script = self.script(f'{self.wrapper} --hold -- ')
        self.assertEqual(self.run_command(self.wrapper, '--hold', '--', 'bash', script).returncode, 64)
        result = self.run_command('bash', script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.ran(), ['step0', 'step1'])
        self.assertEqual(self.started(), ['vitest', 'vitest'])

    def test_a_script_with_one_heavy_step_stays_one_job(self):
        result = self.run_command(self.wrapper, '--hold', '--', 'bash', self.script('', steps=1))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.ran(), self.started()), (['step0'], ['bash']))

    def test_the_project_gate_runs_its_own_multi_step_script_as_one_job(self):
        self.env['KEEL_PROJECT_GATE'] = '1'  # A CI-parity `run:` block arrives as one generated script.
        self.assertEqual(self.run_command(self.wrapper, '--hold', '--', 'bash', '-e', self.script('')).returncode, 0)
        self.assertEqual(self.started(), ['bash'])

    def test_a_self_locking_script_stays_one_job(self):
        script = self.script('')
        script.write_text(script.read_text().replace('#!/bin/bash\n', '#!/bin/bash\n# keel:self-locking\n'))
        self.assertEqual(self.run_command(self.wrapper, '--hold', '--', script).returncode, 0)
        self.assertEqual(self.started(), ['bundle.sh'])

    def test_a_script_the_project_rules_name_stays_one_job(self):
        (self.home / '.keel/resource-commands.json').write_text(json.dumps({'bundle.sh': ['*']}))
        self.env['HOME'] = str(self.home)  # custom_rules() reads the rules through HOME.
        self.assertEqual(self.run_command(self.wrapper, '--hold', '--', self.script('')).returncode, 0)
        self.assertEqual(self.started(), ['bundle.sh'])

    def test_the_hook_refuses_an_unqueued_bundle_and_backgrounds_a_queued_one(self):
        (self.home / '.keel/resource-commands.json').write_text(
            json.dumps({'background_required': {'with-heavy-lock': ['*']}}))
        hook = isolated_hook(self.home)

        def check(command):
            payload = {'cwd': str(self.home), 'tool_input': {'command': command}}
            env = {k: v for k, v in self.env.items() if k != 'CYNAP_HEADLESS_LANE'}
            return subprocess.run([hook, '--runtime', 'claude'], input=json.dumps(payload), env=env,
                                  capture_output=True, text=True, timeout=60)
        script = self.script('')
        for command in (f'bash {script}', 'bash bundle.sh', f'cd /tmp && {script}'):
            result = check(command)
            self.assertEqual(result.returncode, 2, command)
            self.assertIn('next: put `with-heavy-lock --hold --`', result.stderr)
        self.script(f'{self.wrapper} --hold -- ')
        result = check(f'bash {script}')
        self.assertEqual(result.returncode, 0, result.stderr)
        updated = json.loads(result.stdout)['hookSpecificOutput']['updatedInput']
        self.assertEqual((updated['command'], updated['run_in_background']), (f'bash {script}', True))


class WholeSuiteFollowsTheRepoRoute(HoldFixture):
    """A repo with `.keel/suite-route` never runs a whole suite here, however it is started."""

    def setUp(self):
        super().setUp()
        self.repo = self.home / 'repo'
        (self.repo / '.keel').mkdir(parents=True)
        (self.repo / '.keel/suite-route').write_text('# whole suites run in CI\nci-verify --quick\n')
        self.package = self.repo / 'pkg'
        self.package.mkdir()
        self.vitest = self.home / 'vitest'
        self.vitest.write_text('#!/bin/sh\necho "$@" >> "%s/ran"\n' % self.home)
        self.vitest.chmod(0o700)

    def run_held(self, *command, cwd=None, **env):
        return subprocess.run([self.wrapper, '--hold', '--', *map(str, command)], env={**self.env, **env},
                              cwd=cwd or self.package, capture_output=True, text=True, timeout=60)

    def test_a_held_suite_is_refused_and_names_the_route(self):
        script = self.home / 'one.sh'
        script.write_text(f'{self.vitest} run\n')
        for command in ((self.vitest, 'run'), ('npx', 'turbo', 'run', 'typecheck', 'test', '--affected'),
                        ('bash', '-c', f'{self.vitest} run'), ('bash', script)):
            result = self.run_held(*command)
            self.assertEqual(result.returncode, 64, result.stderr)
            self.assertTrue(result.stderr.startswith('next: ci-verify --quick'), result.stderr)
        self.assertFalse((self.home / 'ran').exists())

    def test_a_named_file_the_project_gate_and_other_repos_still_run(self):
        other = self.home / 'other'
        other.mkdir()
        self.assertEqual(self.run_held(self.vitest, 'run', 'a.test.ts').returncode, 0)
        self.assertEqual(self.run_held(self.vitest, 'run', KEEL_PROJECT_GATE='1').returncode, 0)
        self.assertEqual(self.run_held(self.vitest, 'run', cwd=other).returncode, 0)

    def test_what_counts_as_a_whole_suite(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / '.claude' / 'hooks'))
        from heavy_command import is_suite
        for command in ('turbo run test --affected', 'pnpm exec turbo run typecheck test', 'pnpm test',
                        'pnpm --filter @x/api test', 'vitest run -t name', 'CI=1 npx vitest run --config v.ts > out.log',
                        'with-heavy-lock --hold -- vitest run'):
            self.assertTrue(is_suite(command.split()), command)
        for command in ('turbo run typecheck --affected', 'turbo run test --dry=json', 'pnpm test src/a.test.ts',
                        'vitest run src/a.test.ts --reporter json', 'vitest related src/a.ts', 'vitest run --changed',
                        'tsc --noEmit', 'node --test', 'echo turbo run test', 'pnpm install'):
            self.assertFalse(is_suite(command.split()), command)

    def test_the_hook_refuses_a_suite_wrapped_or_not(self):
        hook = isolated_hook(self.home)
        script = self.home / 'one.sh'
        script.write_text('pnpm exec turbo run test --affected\n')
        for command, code in (('npx turbo run test --affected', 2), ('with-heavy-lock --hold -- pnpm test', 2),
                              (f'bash {script}', 2), ('ls pkg', 0)):
            result = subprocess.run([hook, '--runtime', 'claude'], env=self.env, capture_output=True, text=True,
                                    input=json.dumps({'cwd': str(self.package), 'tool_input': {'command': command}}),
                                    timeout=60)
            self.assertEqual(result.returncode, code, command + result.stderr)
            self.assertEqual('next: ci-verify --quick' in result.stderr, code == 2, command)


class HookRewritesToHold(unittest.TestCase):
    """The interactive Claude rewrite backgrounds a heavy command with --hold and the 2 h timeout."""

    def test_background_required_sees_through_hold(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / '.claude' / 'hooks'))
        from heavy_command import background_required
        rules = {'wt-setup': ['*']}
        self.assertEqual(background_required('with-heavy-lock --hold -- wt-setup x', rules), 'wt-setup')
        self.assertEqual(background_required('with-heavy-lock -- wt-setup x', rules), 'wt-setup')
        self.assertEqual(background_required('with-heavy-lock wt-setup x', rules), 'wt-setup')


if __name__ == '__main__':
    unittest.main()
