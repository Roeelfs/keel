#!/usr/bin/env python3
"""The heavy queue serves the job with the shortest usual run time first, with an age limit.

stdlib only: ``python3 tooling/sandbox/test_heavy_queue_order.py``.
"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest

import heavy_runner
from heavy_resources import write_record
from heavy_runner import AGE_LIMIT_SECONDS, UNKNOWN_RUN_SECONDS, turn_delay_seconds, usual_run_seconds
from test_heavy_lock_hold import HoldFixture, wait_for


def history(executable, args, *durations):
    """`started`/`completed` event lines, one finished run per duration."""
    begin = datetime.now(timezone.utc) - timedelta(days=1)
    lines = []
    for number, seconds in enumerate(durations):
        job = {'job_id': f'{executable}-{args}-{number}'}
        lines.append({**job, 'event': 'started', 'executable': executable, 'args': args, 'ts': begin.isoformat()})
        lines.append({**job, 'event': 'completed', 'reason': 'exit',
                      'ts': (begin + timedelta(seconds=seconds)).isoformat()})
    return ''.join(json.dumps(line) + '\n' for line in lines)


class UsualRunTime(unittest.TestCase):
    def runs(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'events.jsonl').write_text(text)
            return heavy_runner.finished_runs(Path(tmp))

    def test_the_most_specific_command_with_enough_runs_answers(self):
        runs = self.runs(history('verify', ['full'], 900, 1000, 1100) + history('verify', ['quick', 'a'], 4, 5, 6)
                         + history('verify', ['quick', 'b'], 50))
        self.assertAlmostEqual(usual_run_seconds('verify', ['full'], runs), 1000)
        self.assertAlmostEqual(usual_run_seconds('verify', ['quick', 'a'], runs), 5)
        self.assertAlmostEqual(usual_run_seconds('verify', ['quick', 'b'], runs), 5.5)  # one run: falls back to `quick`
        self.assertAlmostEqual(usual_run_seconds('verify', ['other'], runs), 50)  # falls back to the executable

    def test_too_few_runs_or_no_history_is_unknown(self):
        self.assertIsNone(usual_run_seconds('new', [], self.runs(history('new', [], 1, 1))))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(heavy_runner.finished_runs(Path(tmp)), [])

    def test_unusable_lines_are_skipped(self):
        text = 'cut": 1}\n[]\n{"event": "background_cpu"}\n' + history('ok', [], 2, 2, 2)
        self.assertEqual([round(run[2]) for run in self.runs(text)], [2, 2, 2])


class TurnDelay(unittest.TestCase):
    def test_shorter_goes_first_and_unknown_sits_between_seconds_and_long(self):
        delays = [turn_delay_seconds(usual) for usual in (5, 20, None, 1200)]
        self.assertEqual(delays, sorted(set(delays)))
        self.assertEqual(turn_delay_seconds(None), turn_delay_seconds(UNKNOWN_RUN_SECONDS))

    def test_the_delay_never_exceeds_the_age_limit(self):
        self.assertEqual(turn_delay_seconds(7200), AGE_LIMIT_SECONDS)

    def test_a_deadline_shortens_the_age_limit_so_a_long_job_gets_its_turn_before_it(self):
        self.assertLess(turn_delay_seconds(7200, 540), 540)
        self.assertEqual(turn_delay_seconds(7200, 0), 0)

    def test_a_prompt_command_takes_its_turn_at_arrival(self):
        self.assertEqual(turn_delay_seconds(1200, prompt=True), 0)
        self.assertEqual(turn_delay_seconds(None, 3600, prompt=True), 0)

    def test_an_older_runners_ticket_keeps_one_order_with_new_ones(self):
        now = time.time_ns()

        def name(arrived, usual):
            return heavy_runner.ticket_name('normal', now + int((arrived + turn_delay_seconds(usual)) * 1e9), 7)

        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / f'{now:020d}-1.json'  # arrival only, as the previous runner names it
            tickets = [old, Path(tmp) / name(1, 5), Path(tmp) / name(-10, 1200)]
            for ticket in tickets:
                write_record(ticket, {})
            fresh = time.time() - 10
            self.assertEqual([heavy_runner.queue_position(tickets, ticket, fresh) for ticket in tickets], [1, 2, 3])
            self.assertEqual(sorted(tickets), tickets)  # the previous runner compares the bare names


class QueueOrder(HoldFixture):
    def test_a_short_job_passes_a_long_one_that_queued_first(self):
        state = self.home / '.keel/heavy.slots'
        state.mkdir(mode=0o700)
        log, gate = self.home / 'log', self.home / 'gate'
        bodies = {name: f'open({str(log)!r}, "a").write("{name} ")' for name in ('long', 'short')}
        for body in bodies.values():
            self.assertLessEqual(len(body), 120)  # longer arguments are recorded as <redacted>
        executable = Path(sys.executable).name
        (state / 'events.jsonl').write_text(history(executable, ['-c', bodies['long']], 900, 900, 900)
                                            + history(executable, ['-c', bodies['short']], 2, 2, 2))
        first = self.start(f'import time,pathlib\nwhile not pathlib.Path({str(gate)!r}).exists(): time.sleep(0.02)',
                           '--hold', '--')
        self.assertTrue(wait_for(lambda: any(e['event'] == 'started' and e.get('slot') for e in self.events())))
        waiting = []
        for count, name in enumerate(('long', 'short'), 1):
            waiting.append(self.start(bodies[name], '--hold', '--'))
            self.assertTrue(wait_for(lambda: len(self.queue()) == count))
        gate.touch()
        for child in [first, *waiting]:
            self.assertEqual(child.wait(timeout=60), 0)
        self.assertEqual(log.read_text().split(), ['short', 'long'])

    def test_a_prompt_command_passes_a_shorter_job_that_queued_first(self):
        state = self.home / '.keel/heavy.slots'
        state.mkdir(mode=0o700)
        log, gate = self.home / 'log', self.home / 'gate'
        bodies = {name: f"open({str(log)!r},'a').write('{name},')" for name in ('short', 'merge')}
        executable = Path(sys.executable).name
        policy = self.home / '.keel/resource-policy.json'
        policy.write_text(json.dumps({**json.loads(policy.read_text()),
                                      'prompt_commands': [f'{executable} -c {bodies["merge"]}']}))
        (state / 'events.jsonl').write_text(history(executable, ['-c', bodies['short']], 2, 2, 2)
                                            + history(executable, ['-c', bodies['merge']], 900, 900, 900))
        first = self.start(f'import time,pathlib\nwhile not pathlib.Path({str(gate)!r}).exists(): time.sleep(0.02)',
                           '--hold', '--')
        self.assertTrue(wait_for(lambda: any(e['event'] == 'started' and e.get('slot') for e in self.events())))
        waiting = []
        for count, name in enumerate(('short', 'merge'), 1):
            waiting.append(self.start(bodies[name], '--hold', '--'))
            self.assertTrue(wait_for(lambda: len(self.queue()) == count))
        gate.touch()
        for child in [first, *waiting]:
            self.assertEqual(child.wait(timeout=60), 0)
        self.assertEqual(log.read_text(), 'merge,short,')


class SideSlot(HoldFixture):
    def run_two(self, **policy_values):
        """Hold the main slot, queue a `setup` command and another job, return what ran before the release."""
        path = self.home / '.keel/resource-policy.json'
        log, gate = self.home / 'log', self.home / 'gate'
        bodies = {name: f"open({str(log)!r},'a').write('{name},')" for name in ('setup', 'test')}
        policy_values = {'max_rss_mb': 1000, **policy_values}
        values = {'side_slot_commands': [f'{Path(sys.executable).name} -c {bodies["setup"]}']} if policy_values.pop(
            'on') else {}
        path.write_text(json.dumps({**json.loads(path.read_text()), **values, **policy_values}))
        first = self.start(f'import time,pathlib\nwhile not pathlib.Path({str(gate)!r}).exists(): time.sleep(0.02)',
                           '--hold', '--')
        self.assertTrue(wait_for(lambda: any(e['event'] == 'started' for e in self.events())))
        jobs = [self.start(bodies[name], '--hold', '--') for name in ('test', 'setup')]
        self.assertTrue(wait_for(lambda: sum(e['event'] == 'queued' for e in self.events()) == 3))
        wait_for(log.exists, 5)
        before = log.read_text() if log.exists() else ''
        gate.touch()
        for child in [first, *jobs]:
            self.assertEqual(child.wait(timeout=60), 0)
        self.assertEqual(sorted(log.read_text().split(',')), ['', 'setup', 'test'])
        return before

    def test_off_by_default_everything_shares_the_one_slot(self):
        self.assertEqual(self.run_two(on=False), '')

    def test_on_a_listed_command_runs_beside_the_main_slot_and_nothing_else_does(self):
        self.assertEqual(self.run_two(on=True), 'setup,')

    def test_on_a_loaded_host_the_listed_command_still_runs(self):
        self.assertEqual(self.run_two(on=True, max_load_per_core=0.000001), 'setup,')

    def test_on_without_memory_for_both_the_listed_command_waits(self):
        self.assertEqual(self.run_two(on=True, max_rss_mb=8000), '')

    def test_side_and_main_tickets_never_wait_for_each_other(self):
        with tempfile.TemporaryDirectory() as tmp:
            tickets = [Path(tmp) / f'{number:020d}-{number}.json' for number in (1, 2, 3, 4)]
            for ticket, record in zip(tickets, ({}, {'side': True}, {}, {'side': True})):
                write_record(ticket, record)
            fresh = time.time() - 10
            self.assertEqual([heavy_runner.queue_position(tickets, ticket, fresh) for ticket in tickets], [1, 1, 2, 2])


if __name__ == '__main__':
    unittest.main()
