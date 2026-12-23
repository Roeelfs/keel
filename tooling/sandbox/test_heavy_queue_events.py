#!/usr/bin/env python3
"""The heavy-work queue is event-driven (2026-12-22): one job at a time, and the next one starts when the
running one ends, not at a later poll. `poll_seconds` is 3 here, so its recheck is 30 s: a start within
`PROMPT_SECONDS` can only come from an event.

stdlib only: ``python3 tooling/sandbox/test_heavy_queue_events.py``.
"""
import json
import os
import signal
import subprocess
import time
import unittest
from unittest import mock

import heavy_resources
import queue_wait
from heavy_resources import Policy
from resource_test_support import isolated_wrapper
from test_heavy_lock_hold import HoldFixture, wait_for

PROMPT_SECONDS = 12  # generous for a loaded host, far under the 30 s recheck


@unittest.skipUnless(queue_wait.HAS_KQUEUE, 'event wakes need kqueue')
class QueueEvents(HoldFixture):
    def setUp(self):
        super().setUp()
        policy = self.home / '.keel/resource-policy.json'
        policy.write_text(json.dumps({**json.loads(policy.read_text()), 'poll_seconds': 3}))
        self.env.pop('KEEL_HEAVY_POLL_SECONDS')
        self.log = self.home / 'log'
        self.gate = self.home / 'gate'

    def job(self, name, until_gate=False):
        body = (f"import os,time,pathlib\nlog=open({str(self.log)!r},'a')\n"
                f"log.write('start {name} %f\\n' % time.time()); log.flush()\n"
                + (f"while not pathlib.Path({str(self.gate)!r}).exists(): time.sleep(0.02)\n" if until_gate
                   else 'time.sleep(0.2)\n')
                + f"log.write('end {name} %f\\n' % time.time())\n")
        return self.start(body, '--hold', '--')

    def lines(self):
        return [line.split() for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def started(self, name):
        return any(line[:2] == ['start', name] for line in self.lines())

    def queue_behind_a_running_job(self, *names):
        first = self.job('first', until_gate=True)
        self.assertTrue(wait_for(lambda: self.started('first')))
        waiting = []
        for count, name in enumerate(names, 1):
            waiting.append(self.job(name))
            self.assertTrue(wait_for(lambda: len(self.queue()) == count))
        time.sleep(0.5)  # let the last waiter finish its first check and block
        return first, waiting

    def test_jobs_run_one_at_a_time_in_order_each_starting_as_the_previous_ends(self):
        first, waiting = self.queue_behind_a_running_job('b', 'c', 'd')
        self.gate.touch()
        for child in [first, *waiting]:
            self.assertEqual(child.wait(timeout=90), 0)
        lines = self.lines()
        self.assertEqual([line[:2] for line in lines],
                         [[edge, name] for name in ('first', 'b', 'c', 'd') for edge in ('start', 'end')])
        gaps = [float(lines[i + 1][2]) - float(lines[i][2]) for i in range(1, len(lines) - 1, 2)]
        self.assertLess(max(gaps), PROMPT_SECONDS, gaps)

    def test_a_killed_waiter_ahead_does_not_hold_up_the_next(self):
        first, (ahead, behind) = self.queue_behind_a_running_job('ahead', 'behind')
        ahead.kill()  # leaves its ticket behind
        ahead.wait(timeout=5)
        self.gate.touch()
        self.assertTrue(wait_for(lambda: self.started('behind'), PROMPT_SECONDS))
        self.assertEqual(behind.wait(timeout=60), 0)

    def test_a_killed_supervisor_wakes_the_next_waiter(self):
        first, (waiter,) = self.queue_behind_a_running_job('next')
        lease = json.loads((self.home / '.keel/heavy.slots/lease.1.json').read_text())
        os.killpg(lease['pgid'], signal.SIGSTOP)
        first.kill()  # no release is announced
        os.killpg(lease['pgid'], signal.SIGKILL)
        first.wait(timeout=5)
        self.assertTrue(wait_for(lambda: self.started('next'), PROMPT_SECONDS))
        self.assertEqual(waiter.wait(timeout=60), 0)

    def test_a_blocked_waiter_keeps_its_heartbeat_fresh(self):
        first, (waiter,) = self.queue_behind_a_running_job('next')
        time.sleep(3.5)  # past the 3 s staleness floor
        self.assertLess(time.time() - self.queue()[0].stat().st_mtime, 2.5)
        self.gate.touch()
        self.assertEqual(waiter.wait(timeout=60), 0)

    def test_a_mistyped_option_is_not_queued_as_a_job(self):
        child = self.start('pass', '--help')
        self.assertEqual(child.wait(timeout=60), 64)
        self.assertEqual(self.events(), [])


class SlowProcessListing(HoldFixture):
    def test_a_slow_ps_is_asked_again_with_more_time(self):
        asked = []

        def run(cmd, **kwargs):
            asked.append(kwargs['timeout'])
            if len(asked) < 3:
                raise subprocess.TimeoutExpired(cmd, kwargs['timeout'])
            return subprocess.CompletedProcess(cmd, 0, stdout='7 1 7 1024 S Tue Dec 22 10:00:00 2026\n')
        with mock.patch.object(heavy_resources.process_table, 'read', return_value=None), \
                mock.patch.object(heavy_resources.subprocess, 'run', side_effect=run):
            self.assertEqual(list(heavy_resources.processes()), [7])
        self.assertEqual(asked, [5, 10, 20])

    def test_a_timed_out_ps_keeps_the_job_in_line(self):
        slow = self.home / 'slow'
        self.wrapper = isolated_wrapper(self.home, (
            'import subprocess\n'
            'heavy_resources.free_percent = lambda: 90.0\n'
            'heavy_resources.total_memory_mb = lambda: 16384.0\n'
            'listing = heavy_resources.processes\n'
            f'slow, queue = Path({str(slow)!r}), Path({str(self.home)!r}) / ".keel/heavy.slots/queue"\n'
            'def processes():\n'
            '    seen = slow.read_text() if slow.exists() else ""\n'
            '    if len(seen) < 3 and list(queue.glob("*.json")):  # only while the job waits in line\n'
            '        slow.write_text(seen + "x")\n'
            '        raise subprocess.TimeoutExpired("ps", 5)\n'
            '    return listing()\n'
            'heavy_resources.processes = processes\n'))
        child = self.start('pass', '--hold', '--')
        self.assertEqual(child.wait(timeout=90), 0)
        self.assertEqual(slow.read_text(), 'xxx')
        self.assertEqual([e['reason'] for e in self.events() if e['event'] == 'completed'], ['exit'])


class IdleMachineStartsTheFrontJob(unittest.TestCase):
    def reason(self, running):
        with mock.patch.object(heavy_resources.os, 'getloadavg', return_value=(60.0, 0, 0)), \
                mock.patch.object(heavy_resources, 'interactive_load', return_value=(0.0, 0.0)), \
                mock.patch.object(heavy_resources, 'protected_app_running', return_value=None):
            return heavy_resources.cpu_state(Policy(), running)['reason']

    def test_load_refuses_only_a_second_job(self):
        self.assertIsNone(self.reason(0))
        self.assertEqual(self.reason(1), 'cpu_pressure')


if __name__ == '__main__':
    unittest.main()
