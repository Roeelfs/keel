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
from heavy_runner import (AGE_LIMIT_SECONDS, PROMPT_HEAD_START_SECONDS, UNKNOWN_RUN_SECONDS, turn_delay_seconds,
                          usual_run_seconds)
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

    def test_a_prompt_command_gets_one_fixed_head_start(self):
        self.assertEqual(PROMPT_HEAD_START_SECONDS, 1800)
        for usual, wait_seconds in ((1200, None), (None, 3600), (5, 0)):
            self.assertEqual(turn_delay_seconds(usual, wait_seconds, prompt=True), -1800)

    def test_the_head_start_passes_a_backlog_but_not_a_job_that_waited_longer(self):
        now = time.time_ns()

        def turn(arrived, usual, prompt=False):
            return heavy_runner.ticket_name(
                'normal', now + int((arrived + turn_delay_seconds(usual, prompt=prompt)) * 1e9), 7)
        waiting = turn(0, 2)  # Its own delay is 60 s, so the bound is 1860 s after its arrival.
        self.assertLess(turn(1800, 11, prompt=True), waiting)
        self.assertGreater(turn(1900, 11, prompt=True), waiting)
        longest = turn(0, 7200)
        self.assertLess(turn(4400, 11, prompt=True), longest)
        self.assertGreater(turn(AGE_LIMIT_SECONDS + 1801, 11, prompt=True), longest)
        self.assertLess(heavy_runner.ticket_name('urgent', now + int(9e12), 7), turn(0, 11, prompt=True))

    def test_the_head_start_never_passes_a_job_past_its_share_of_the_deadline(self):
        now = time.time_ns()

        def second(value):
            return now + int(value * 1e9)

        with tempfile.TemporaryDirectory() as tmp:
            queue = Path(tmp)

            def prompt_turn(arrived):
                return heavy_runner.turn_ns(queue, second(arrived), -PROMPT_HEAD_START_SECONDS, True)
            self.assertEqual(prompt_turn(0), second(-1800))
            # Deadline 3600 s, long command: turn and protection both 2700 s after arrival.
            write_record(queue / heavy_runner.ticket_name('normal', second(2700), 7),
                         {'protected_from_ns': second(2700)})
            self.assertEqual(prompt_turn(2600), second(800))
            for arrived in (2700, 3000, 3599):
                self.assertEqual(prompt_turn(arrived), second(2700) + 1)
            self.assertEqual(prompt_turn(5000), second(3200))  # Already behind it.
            self.assertEqual(heavy_runner.turn_ns(queue, second(3000), 60, False), second(3060))
            # A job without a deadline, an urgent one and a damaged ticket change nothing.
            write_record(queue / heavy_runner.ticket_name('normal', second(2900), 8), {})
            write_record(queue / heavy_runner.ticket_name('urgent', second(2900), 9), {'protected_from_ns': 0})
            (queue / heavy_runner.ticket_name('normal', second(2900), 10)).write_text('{')
            self.assertEqual(prompt_turn(3000), second(2700) + 1)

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

    def run_short_then_merge(self, short_flags=('--hold', '--'), protect=False, priority='normal'):
        """Queue `short`, then `merge` (a prompt command), behind a held slot; return the order they ran in."""
        state = self.home / '.keel/heavy.slots'
        state.mkdir(mode=0o700)
        log, gate = self.home / 'log', self.home / 'gate'
        bodies = {name: f"open({str(log)!r},'a').write('{name},')" for name in ('short', 'merge')}
        executable = Path(sys.executable).name
        policy = self.home / '.keel/resource-policy.json'
        policy.write_text(json.dumps({**json.loads(policy.read_text()), 'wait_seconds': 3600,
                                      'prompt_commands': [f'{executable} -c {bodies["merge"]}']}))
        (state / 'events.jsonl').write_text(history(executable, ['-c', bodies['short']], 2, 2, 2)
                                            + history(executable, ['-c', bodies['merge']], 900, 900, 900))
        self.env['KEEL_HEAVY_PRIORITY'] = priority
        first = self.start(f'import time,pathlib\nwhile not pathlib.Path({str(gate)!r}).exists(): time.sleep(0.02)',
                           '--hold', '--')
        self.assertTrue(wait_for(lambda: any(e['event'] == 'started' and e.get('slot') for e in self.events())))
        short = self.start(bodies['short'], *short_flags)
        self.assertTrue(wait_for(lambda: len(self.queue()) == 1))
        ticket = self.queue()[0]
        self.short_record = json.loads(ticket.read_text())
        if protect:  # As if three quarters of its wait limit had passed.
            write_record(ticket, {**self.short_record, 'protected_from_ns': 0})
        merge = self.start(bodies['merge'], '--hold', '--')
        self.assertTrue(wait_for(lambda: len(self.queue()) == 2))
        gate.touch()
        for child in [first, short, merge]:
            self.assertEqual(child.wait(timeout=60), 0)
        return log.read_text()

    def test_a_prompt_command_passes_a_shorter_job_that_queued_first(self):
        self.assertEqual(self.run_short_then_merge(), 'merge,short,')
        self.assertNotIn('protected_from_ns', self.short_record)

    def test_a_prompt_command_passes_a_job_early_in_its_deadline(self):
        self.assertEqual(self.run_short_then_merge(('--',)), 'merge,short,')
        waited = self.short_record['protected_from_ns'] / 1e9 - self.short_record['enqueued']
        self.assertAlmostEqual(waited, 2700, delta=30)

    def test_a_prompt_command_waits_behind_a_job_late_in_its_deadline(self):
        self.assertEqual(self.run_short_then_merge(('--',), protect=True), 'short,merge,')

    def test_an_urgent_prompt_command_gets_no_head_start(self):
        self.assertEqual(self.run_short_then_merge(priority='urgent'), 'short,merge,')
        self.assertTrue(all(e['turn_delay_seconds'] >= 0 for e in self.events() if e['event'] == 'queued'))


if __name__ == '__main__':
    unittest.main()
