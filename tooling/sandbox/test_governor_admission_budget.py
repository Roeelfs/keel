#!/usr/bin/env python3
"""Class-aware, JEV-bounded admission (2026-09-30).

Measured: a flat 6 GB budget per job left one usable slot on a 24 GB machine (a second job needed
>=45% free), so 1 GB vitest runs queued behind 6-minute verifies. Each job now reserves its own
class p90 RSS; a fresh JEV admit may take a grey-zone job, never past the run-interrupt floor; and
a memory-refused waiter yields its place to smaller jobs for up to YIELD_MAX_SECONDS.
"""
import json
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest import mock

from heavy_resources import Policy, Process, write_record
import heavy_runner

TOTAL = 24576.0


def pressure(free, others_held=True, budget_mb=None, jev_admit=False, reserve_mb=0.0, job_class=None, **policy):
    with mock.patch.object(heavy_runner, 'free_percent', return_value=free), \
            mock.patch.object(heavy_runner, 'total_memory_mb', return_value=TOTAL):
        return heavy_runner.pressure_reason(Policy(**policy), others_held, budget_mb=budget_mb, jev_admit=jev_admit,
                                        reserve_mb=reserve_mb, job_class=job_class)


class PressureReasonTests(unittest.TestCase):
    def test_a_small_class_runs_beside_others_where_the_flat_budget_refused(self):
        # 33% free: flat 6144 MB -> 8% left (refused); a 1256 MB pnpm run -> 27.9% left (fits).
        self.assertEqual(pressure(33), 'memory_pressure')
        self.assertIsNone(pressure(33, budget_mb=1256))

    def test_a_big_class_still_serializes_on_memory(self):
        self.assertEqual(pressure(33, budget_mb=4522), 'memory_pressure')

    def test_a_job_alone_needs_only_min_free(self):
        self.assertIsNone(pressure(25, others_held=False))
        self.assertEqual(pressure(15, others_held=False), 'memory_pressure')

    def test_a_jev_admit_takes_a_grey_zone_job(self):
        # 33% free - 4522 MB (18.4%) = 14.6% left: under 20, above the 12% JEV floor.
        self.assertIsNone(pressure(33, budget_mb=4522, jev_admit=True))

    def test_a_jev_admit_never_goes_below_the_run_interrupt_floor(self):
        # 28% free - 18.4% = 9.6% left: below run_min_free_percent (10) + 2.
        self.assertEqual(pressure(28, budget_mb=4522, jev_admit=True), 'memory_pressure')

    def test_running_jobs_unreached_peak_denies_though_current_free_passes(self):
        # 40% free, 1256 MB job -> 34.9% left passes; 6144 MB of running-job growth leaves 9.9%.
        self.assertIsNone(pressure(40, budget_mb=1256))
        self.assertEqual(pressure(40, budget_mb=1256, reserve_mb=6144), 'memory_pressure')

    def test_the_jev_override_floor_includes_the_reserve(self):
        # 33% - 18.4% = 14.6% passes the JEV floor alone; 4000 MB reserve drops it to 8.3%.
        self.assertIsNone(pressure(33, budget_mb=4522, jev_admit=True))
        self.assertEqual(pressure(33, budget_mb=4522, jev_admit=True, reserve_mb=4000), 'memory_pressure')

    def test_a_budget_is_capped_at_the_effective_rss_cap(self):
        self.assertEqual(pressure(33, budget_mb=99999), pressure(33))
        # A class entry moves the cap for that class only (heavy_runner.effective_rss_cap).
        self.assertIsNone(pressure(33, budget_mb=99999, job_class='wt', class_max_rss_mb={'wt': 1256.0}))
        self.assertEqual(pressure(33, budget_mb=99999, job_class='other', class_max_rss_mb={'wt': 1256.0}),
                         'memory_pressure')


class JevAdmitsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.governor_dir = Path(self.tmp.name)
        patch = mock.patch.dict(os.environ, {'KEEL_GOVERNOR_STATE_DIR': str(self.governor_dir)})
        patch.start()
        self.addCleanup(patch.stop)

    def _cache(self, decision, age=0):
        (self.governor_dir / 'decision.pnpm.json').write_text(json.dumps(
            {'cached_at': time.time() - age, 'decision': decision}))

    def test_only_enforce_honours_a_verdict(self):
        self._cache({'admit': True, 'source': 'jev'})
        self.assertFalse(heavy_runner.jev_admits(['pnpm'], Policy(jev_admission='shadow')))
        self.assertTrue(heavy_runner.jev_admits(['pnpm'], Policy(jev_admission='enforce')))

    def test_a_fallback_or_stale_verdict_is_not_a_jev_admit(self):
        self._cache({'admit': True, 'source': 'fallback:no_credential'})
        self.assertFalse(heavy_runner.jev_admits(['pnpm'], Policy(jev_admission='enforce')))
        self._cache({'admit': True, 'source': 'jev'}, age=3600)
        self.assertFalse(heavy_runner.jev_admits(['pnpm'], Policy(jev_admission='enforce')))


class AdmitIsOneJobTests(JevAdmitsTests):
    def test_invalidate_drops_the_class_verdict_so_the_next_waiter_consults(self):
        self._cache({'admit': True, 'source': 'jev'})
        self.assertTrue(heavy_runner.jev_admits(['pnpm'], Policy(jev_admission='enforce')))
        heavy_runner.invalidate_jev_admit(['pnpm'])
        self.assertFalse(heavy_runner.jev_admits(['pnpm'], Policy(jev_admission='enforce')))

    def test_a_jev_admitted_claim_invalidates_the_cache(self):
        self._cache({'admit': True, 'source': 'jev'})
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(heavy_runner, 'job_budget', return_value=1000.0), \
                mock.patch.object(heavy_runner, 'claim_slot', return_value=('stream', 1)):
            stream, slot = heavy_runner.acquire(Path(tmp), Policy(jev_admission='enforce'), 'job1', ['pnpm'])
        self.assertEqual(slot, 1)
        self.assertFalse((self.governor_dir / 'decision.pnpm.json').exists())


class PriorityLaneTests(unittest.TestCase):
    def test_only_urgent_is_urgent_and_an_unknown_value_is_normal(self):
        self.assertEqual(heavy_runner.job_priority({'KEEL_HEAVY_PRIORITY': 'urgent'}), 'urgent')
        self.assertEqual(heavy_runner.job_priority({}), 'normal')
        with mock.patch('sys.stderr'):
            self.assertEqual(heavy_runner.job_priority({'KEEL_HEAVY_PRIORITY': 'URGENT!'}), 'normal')

    def test_ticket_names_sort_by_lane_then_enqueue_time(self):
        names = [heavy_runner.ticket_name('normal', 1, 9), heavy_runner.ticket_name('urgent', 5, 9),
                 heavy_runner.ticket_name('normal', 2, 9), heavy_runner.ticket_name('urgent', 3, 9)]
        self.assertEqual(names[0], '00000000000000000001-9.json')
        self.assertEqual(sorted(names), [names[3], names[1], names[0], names[2]])

    def test_legacy_and_prefixed_normal_tickets_share_fifo(self):
        names = ('00000000000000000001-1.json', '1-00000000000000000002-2.json',
                 '00000000000000000003-3.json', '0-00000000000000000004-4.json')
        with tempfile.TemporaryDirectory() as tmp:
            tickets = [Path(tmp) / name for name in names]
            for ticket in tickets:
                write_record(ticket, {})
            fresh = time.time() - 10
            self.assertEqual([heavy_runner.queue_position(tickets, ticket, fresh) for ticket in tickets],
                             [2, 3, 4, 1])

    def test_urgent_ticket_published_during_budget_read_blocks_normal_claim(self):
        with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=1) as executor:
            directory = Path(tmp)
            owner = Process(os.getpid(), os.getppid(), os.getpgrp(), 10.0, 'test-start', 'R')
            process_table = {owner.pid: owner}
            budget_started = Event()

            def publish_urgent():
                if not budget_started.wait(timeout=5):
                    raise AssertionError('normal waiter never reached the budget read')
                ticket = directory / 'queue' / heavy_runner.ticket_name('urgent', time.time_ns(), owner.pid)
                write_record(ticket, {'pid': owner.pid, 'identity': owner.identity, 'priority': 'urgent'})

            publication = executor.submit(publish_urgent)

            def read_budget(*_args):
                budget_started.set()
                publication.result(timeout=5)
                return 1000.0

            policy = Policy(slots=1, wait_seconds=0, min_free_percent=0, max_load_per_core=0,
                            protected_apps=[])
            with mock.patch.dict(os.environ, {'KEEL_HEAVY_PRIORITY': 'normal'}), \
                    mock.patch.object(heavy_runner, 'processes', return_value=process_table), \
                    mock.patch.object(heavy_runner.inventory, 'processes', return_value=process_table), \
                    mock.patch.object(heavy_runner, 'job_budget', side_effect=read_budget), \
                    mock.patch.object(heavy_runner, 'announce_governor_context'):
                claim = heavy_runner.acquire(directory, policy, 'normal', ['true'])
            if claim:
                claim[0].close()
            self.assertIsNone(claim, 'the only slot belongs to the newly queued urgent waiter')


class BudgetAndBackfillTests(unittest.TestCase):
    def test_a_budget_read_failure_falls_back_to_max_rss(self):
        with mock.patch('governor.snapshot.take', side_effect=RuntimeError('boom')):
            self.assertEqual(heavy_runner.job_budget(['pnpm'], Policy()), 6144.0)

    def test_a_yielding_ticket_ahead_does_not_count_toward_position(self):
        with tempfile.TemporaryDirectory() as tmp:
            queue = Path(tmp)
            big, small = queue / '00000000000000000001-1.json', queue / '00000000000000000002-2.json'
            write_record(big, {'job_id': 'big', 'yield': True})
            write_record(small, {'job_id': 'small'})
            fresh = time.time() - 10
            self.assertEqual(heavy_runner.queue_position([big, small], small, fresh), 1)
            write_record(big, {'job_id': 'big', 'yield': False})
            self.assertEqual(heavy_runner.queue_position([big, small], small, fresh), 2)


if __name__ == '__main__':
    unittest.main()
