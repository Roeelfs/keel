#!/usr/bin/env python3
"""A same-second burst of heavy jobs admits one, not all (2026-12-08 incident).

Three `wt-setup` jobs queued 0.3 s apart on an idle 24 GiB machine all started in the same
second: each claim read the same clean free-memory and load1 sample, because a job admitted a
moment earlier had not used anything yet. The fixes pinned here: the claimed lease carries its
budget at once (`budget_mb`, priced by the next claimer), and an admission gap after every admit.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import heavy_runner
from heavy_resources import Policy, read_record
from resource_test_support import isolated_wrapper

TOTAL_MB = 24576.0


class ClaimTimeBudgetTests(unittest.TestCase):
    """claim_slot under an idle machine whose free memory never moves between claims."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.streams = []
        self.addCleanup(lambda: [stream.close() for stream in self.streams])

    def claims(self, policy, free_percent, budget_mb, count=3):
        reasons = []
        with mock.patch.object(heavy_runner, 'free_percent', return_value=free_percent), \
                mock.patch.object(heavy_runner, 'total_memory_mb', return_value=TOTAL_MB), \
                mock.patch.object(heavy_runner, 'cpu_state', return_value={'reason': None}):
            for index in range(count):
                stream, result = heavy_runner.claim_slot(self.directory, policy, 1, budget_mb=budget_mb,
                                                         job_class='wt-setup', job_id=f'job{index}')
                if stream:
                    self.streams.append(stream)  # still held: the job is "running", RSS 0
                reasons.append('admitted' if stream else result)
        return reasons

    def test_a_burst_admits_exactly_one(self):
        # Each class p90 is ~1/3 of free memory; nothing has grown yet. Before the fix all three started.
        free = 90.0
        budget = free / 100 * TOTAL_MB / 3
        reasons = self.claims(Policy(slots=3, min_free_percent=20, class_max_rss_mb={'wt-setup': 9216}),
                              free, budget)
        self.assertEqual(reasons.count('admitted'), 1, reasons)
        self.assertEqual(reasons, ['admitted', 'admission_gap', 'admission_gap'])

    def test_the_claimed_lease_carries_its_budget_at_once(self):
        budget = 4000.0
        self.claims(Policy(slots=3, min_free_percent=20, class_max_rss_mb={'wt-setup': 9216}), 90.0, budget, count=1)
        lease = read_record(heavy_runner.lease_path(self.directory, 1))
        self.assertEqual((lease['job_id'], lease['budget_mb']), ('job0', budget))
        self.assertIsInstance(lease['claimed_ns'], int)

    def test_without_the_gap_an_unstarted_job_still_reserves_its_budget(self):
        # 50% free, min 20%, budget ~16.7% of RAM: the second job fits only if the first is priced at 0.
        free = 50.0
        budget = free / 100 * TOTAL_MB / 3
        reasons = self.claims(Policy(slots=3, min_free_percent=20, admission_gap_seconds=0,
                                     class_max_rss_mb={'wt-setup': 9216}), free, budget)
        self.assertEqual(reasons, ['admitted', 'memory_pressure', 'memory_pressure'])


class AdmissionGapTests(unittest.TestCase):
    policy = Policy(admission_gap_seconds=30)
    now = 1_000 * 10**9

    def gap(self, age_s, rss_mb, budget_mb=4000.0):
        return heavy_runner.admission_gap(self.policy, [{'claimed_ns': self.now - int(age_s * 1e9),
                                                         'rss_mb': rss_mb, 'budget_mb': budget_mb}], self.now)

    def test_a_young_job_below_its_budget_holds_the_gap(self):
        self.assertEqual(self.gap(5, 0.0), 'admission_gap')

    def test_the_gap_ends_at_its_age_or_when_the_job_reaches_its_budget(self):
        self.assertIsNone(self.gap(31, 0.0))
        self.assertIsNone(self.gap(5, 4000.0))

    def test_no_running_job_or_a_zero_gap_never_blocks(self):
        self.assertIsNone(heavy_runner.admission_gap(self.policy, [], self.now))
        self.assertIsNone(heavy_runner.admission_gap(Policy(admission_gap_seconds=0),
                                                     [{'claimed_ns': self.now, 'rss_mb': 0, 'budget_mb': 1}], self.now))


class BurstThroughTheRunnerTests(unittest.TestCase):
    """Three real with-heavy-lock processes queued in one burst: one runs, two defer."""

    def test_three_queued_in_one_burst_start_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            keel = Path(tmp) / '.keel'
            keel.mkdir()
            (keel / 'resource-policy.json').write_text(json.dumps(
                {'slots': 3, 'min_free_percent': 0, 'max_load_per_core': 0, 'protected_apps': [],
                 'wait_seconds': 3, 'admission_gap_seconds': 30}))
            wrapper = isolated_wrapper(tmp)
            env = dict(os.environ, HOME=tmp, KEEL_HEAVY_POLL_SECONDS='0.05')
            jobs = [subprocess.Popen([wrapper, sys.executable, '-c', 'import time; time.sleep(4)'],
                                     env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
                    for _ in range(3)]
            codes = [job.wait(timeout=60) for job in jobs]
            for job in jobs:
                job.stderr.close()
            events = [json.loads(line) for line in (keel / 'heavy.slots' / 'events.jsonl').read_text().splitlines()]
        started = [e for e in events if e['event'] == 'started']
        deferred = [e for e in events if e['event'] == 'deferred']
        self.assertEqual(len(started), 1, events)
        self.assertEqual(sorted(codes), [0, 75, 75])
        # The waiter at the front defers on the gap; the one behind it may last see the queue instead.
        self.assertIn('admission_gap', [e['reason'] for e in deferred])
        self.assertLessEqual({e['reason'] for e in deferred}, {'admission_gap', 'resource_busy'})
        self.assertIsNotNone(started[0].get('budget_mb'))


if __name__ == '__main__':
    unittest.main()
