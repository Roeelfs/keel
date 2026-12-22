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

from resource_test_support import isolated_wrapper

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
