"""Up to `slots` machine-wide heavy jobs, each observed as its complete process tree."""
from dataclasses import asdict, replace
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import signal
import statistics
import subprocess
import sys
import time
import uuid

from heavy_resources import (MAX_SLOTS, account_home, ancestors, command_seconds, background_load, cpu_state, event, free_percent,
                             observed_load1,
                             job_members, load_policy, matches_prefix, processes, read_record, side_slot,
                             total_memory_mb, write_record)
from governor import inventory
from governor.inventory import heartbeat, lease_group_alive, lease_path, lock_available, running_job_count, slot_path
from queue_wait import BACK_RECHECK_POLLS, FRONT_RECHECK_POLLS, QueueWatch, announce_release, wait_for_exit

QUEUE_PROGRESS_SECONDS = 30


def state_directory():
    path = account_home() / '.keel/heavy.slots'
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def valid_lease(directory):
    # Every possible slot, not only the policy's: a lowered policy must not orphan a nested call.
    for slot in range(1, MAX_SLOTS + 1):
        lease = read_record(lease_path(directory, slot))
        if lease and lease.get('job_id') == os.environ.get('KEEL_HEAVY_JOB_ID'):
            break
    else:
        return False
    table = processes()
    owner = table.get(lease.get('supervisor_pid'))
    return bool(owner and owner.identity == lease.get('supervisor_identity')
                and owner.pid in ancestors(os.getpid(), table)
                and not lock_available(directory, slot))


JEV_FLOOR_MARGIN_PERCENT = 2  # a JEV admit may never push free memory within this of the run floor
YIELD_MAX_SECONDS = 300  # a memory-refused waiter lets smaller jobs pass for at most this long


def job_class_of(command):
    return Path(command[0]).name if command else 'other-heavy'


def effective_rss_cap(job_class, policy, env=None):
    """The one owner of "what RSS may this job use", in MiB.

    The class entry (else the policy default) tightened by `KEEL_HEAVY_MAX_RSS_MB` when set: an
    environment ceiling can lower a class cap and never raise it.
    """
    env = os.environ if env is None else env
    cap = float(policy.class_max_rss_mb.get(job_class, policy.max_rss_mb))
    if 'KEEL_HEAVY_MAX_RSS_MB' in env:
        cap = min(cap, float(env['KEEL_HEAVY_MAX_RSS_MB']))
    return cap


def pressure_reason(policy, others_held, budget_mb=None, jev_admit=False, reserve_mb=0.0,
                    job_class=None):
    """A job alone needs min_free_percent. Beside others it needs that much left after ITS budget.

    `budget_mb` is the job's own class p90 RSS (2026-09-30: a flat `max_rss_mb` of 6 GB for every
    job, including 1 GB vitest runs, left one slot usable on a 24 GB machine). When the fit test
    fails, a fresh JEV admit (`jev_admission=enforce`) may still admit -- but never past
    `run_min_free_percent + JEV_FLOOR_MARGIN_PERCENT`, the line below which running jobs are
    interrupted. `reserve_mb` is the running jobs' not-yet-reached peak (rule D's reserve): it is
    subtracted from free memory in both tests, so jobs admitted early in their runs cannot all grow
    to p90 together. Swap/disk floors are enforced by the caller before this point.
    """
    if not policy.min_free_percent:
        return None
    free = free_percent()
    if free < policy.min_free_percent:
        return 'memory_pressure'
    if not others_held:
        return None
    cap = effective_rss_cap(job_class, policy)
    budget = min(budget_mb or cap, cap)
    after = free - 100 * (budget + (reserve_mb or 0.0)) / total_memory_mb()
    if after >= policy.min_free_percent:
        return None
    if jev_admit and after >= policy.run_min_free_percent + JEV_FLOOR_MARGIN_PERCENT:
        return None
    return 'memory_pressure'


class Interrupted(Exception):
    """A termination signal arrived while the job waited in the admission queue."""


def prune_tickets(queue):
    """Acquisition's cleanup, the only place a queue file is ever deleted: returns the live tickets."""
    for temporary in queue.glob('*.tmp.*'):  # A writer interrupted mid-write leaves these behind.
        if time.time() - heartbeat(temporary) > 3600:
            temporary.unlink(missing_ok=True)
    live, dead = inventory.ticket_liveness(queue)
    for path in dead:
        path.unlink(missing_ok=True)  # Dead waiter, reused pid, or unreadable ticket.
    return live


def first_lease(directory, policy):
    for slot in range(1, MAX_SLOTS + 1):
        lease = read_record(lease_path(directory, slot))
        if lease and (slot <= policy.slots or not lock_available(directory, slot)
                      or lease_group_alive(lease)):
            return lease
    return None


def holder_fields(directory, policy):
    try:
        lease = first_lease(directory, policy)
    except (OSError, ValueError):  # The lease can vanish or change during a handoff.
        return None
    return {'executable': lease.get('executable'), 'cwd': lease.get('cwd')} if lease else {}


def holder_description(directory, policy):
    holder = holder_fields(directory, policy)
    if holder is None:
        return 'slot holder unknown'
    if not holder:
        return 'no published slot holder'
    return 'slot held by ' + str(holder['executable']) + ' in ' + str(holder['cwd'])


def caller_runtime():
    # The nearest agent runtime above this process, so a deferral can be traced to the session that asked.
    try:
        result = subprocess.run(['ps', '-axo', 'pid=,ppid=,comm='], text=True, capture_output=True,
                                check=True, timeout=5, env={**os.environ, 'LC_ALL': 'C'})
    except (OSError, subprocess.SubprocessError):
        return None
    parents = {}
    for line in result.stdout.splitlines():
        fields = line.split(None, 2)
        if len(fields) == 3 and fields[0].isdigit() and fields[1].isdigit():
            parents[int(fields[0])] = (int(fields[1]), os.path.basename(fields[2]).lower())
    pid, seen = os.getppid(), set()
    while pid in parents and pid not in seen:
        seen.add(pid)
        parent, name = parents[pid]
        if name == 'claude':
            return 'claude'
        if name.startswith('codex'):
            return 'codex'
        pid = parent
    return None


# A Codex exec yields to the model after about this long, and the runner would keep waiting past
# it. A deferral inside one exec is the useful outcome: the agent retries from fresh state instead
# of idling on a long queue wait (the configured wait can be several minutes).
CODEX_WAIT_CAP_SECONDS = 45


def cap_wait_for_codex(policy):
    """Apply the Codex ceiling after every other source (file and KEEL_HEAVY_WAIT_MAX) has set the wait."""
    if policy.wait_seconds <= CODEX_WAIT_CAP_SECONDS or caller_runtime() != 'codex':
        return policy
    return replace(policy, wait_seconds=CODEX_WAIT_CAP_SECONDS)


def working_directory():
    try:
        return os.getcwd()
    except OSError:  # A deleted cwd; the job itself refuses later, the record must not.
        return None


def job_sessions(directory):
    """The session ids of every recorded heavy job: their CPU is never interactive load."""
    sessions = set()
    for slot in range(1, MAX_SLOTS + 1):
        try:
            lease = read_record(lease_path(directory, slot))
        except (OSError, ValueError):
            continue
        if lease and isinstance(lease.get('pgid'), int):
            sessions.add(lease['pgid'])
    return sessions


def evaluate_load(directory, policy, running_jobs, memory_reason=None, memory='unknown', log=False):
    """The one load evaluator: CPU state, observed load fields and the effective blocker.

    Runs outside any shadow/enforce branch, so `--admit-preview` and the lock cannot disagree on
    `running_jobs` and the 2026-11-15 shadow-branch sunset cannot erase it. `memory_reason` is the
    caller's pressure_reason() result; `memory` is 'ok' | 'pressure' | 'unknown' (unknown unless
    observed). Returns `{blocker, load}`: `blocker` is the effective reason (memory first, then
    cpu_state's), `load` keeps what was observed, including a cpu read error (not collapsed).
    """
    cpu = cpu_state(policy, running_jobs, job_sessions(directory))
    load = {key: cpu[key] for key in ('load1', 'ncpu', 'capacity', 'reserve_cores', 'running_jobs') if key in cpu}
    load['running_jobs'] = running_jobs
    load['cpu_reason'] = cpu['reason']
    load['memory'] = memory
    if 'error' in cpu:
        load['error'] = cpu['error']
    if log:
        try:
            counted, uncounted = background_load(policy, job_sessions(directory))
            event(directory, 'background_cpu', counted_cores=round(counted, 2),
                  uncounted_cores=round(uncounted, 2), load1=load.get('load1'), running_jobs=running_jobs)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass  # Measurement only: it must never change an admission result.
    return {'blocker': memory_reason or cpu['reason'], 'load': load}


def running_leases(directory, slots, table=None):
    """`{class, budget_mb, rss_mb, claimed_ns}` per held slot, read fresh (never cached).

    `budget_mb` and `claimed_ns` are written by `claim_slot` the moment a job is admitted, before
    it has used any memory, so a job admitted 0 ms ago is priced at its full class p90. `rss_mb` is
    the job's session RSS now (0 for a claimed job whose child has not started, or when `ps`
    fails: an unknown RSS reserves the full budget). An unreadable lease counts as a job with no
    recorded budget.
    """
    if table is None and slots:
        try:
            table = processes()
        except (OSError, ValueError, subprocess.SubprocessError):
            table = {}
    result = []
    for slot in slots:
        try:
            lease = read_record(lease_path(directory, slot)) or {}
        except (OSError, ValueError):
            lease = {}
        members = job_members(lease.get('pgid'), lease.get('leader_identity'), table)
        result.append({'class': lease.get('executable'), 'budget_mb': lease.get('budget_mb'),
                       'rss_mb': sum(p.rss_mb for p in members), 'claimed_ns': lease.get('claimed_ns')})
    return result


def admission_gap(policy, running, now_ns=None):
    """'admission_gap' while the newest admitted job is under `admission_gap_seconds` old AND has
    not yet reached its budget, else None.

    Free memory and load1 lag a just-started job (2026-12-08: three wt-setup jobs queued in one
    burst all passed one clean reading and started in the same second; load1 hit 69 on 12 cores
    and one was killed for memory pressure). Spacing admissions lets each job show up in those
    readings before the next is priced against them.
    """
    if not policy.admission_gap_seconds:
        return None
    now_ns = time.time_ns() if now_ns is None else now_ns
    claimed = [job for job in running if job.get('claimed_ns')]
    if not claimed:
        return None
    newest = max(claimed, key=lambda job: job['claimed_ns'])
    young = now_ns - newest['claimed_ns'] < policy.admission_gap_seconds * 1e9
    grown = newest.get('budget_mb') and newest['rss_mb'] >= newest['budget_mb']
    return 'admission_gap' if young and not grown else None


def claim_slot(directory, policy, position, budget_mb=None, jev_admit=False, job_class=None, job_id=None,
               owner=None, *, ticket=None, side=False):
    """Claim an eligible slot when queue position fits the remaining total-job ceiling.

    Returns (stream, slot) or (None, reason). Only slots at or below policy.slots are eligible;
    live jobs in every slot consume capacity, including descendants of killed supervisors.

    Every admission input about running jobs is read here, under the slot locks: their reserve
    (unreached budget, `admission.reserve_mb`) and the admission gap. On success the claimed
    slot's lease is written at once with this job's budget, so the next claimer prices it even
    though it has not used any memory yet.

    The whole check-and-write runs under `admission.lock`, so two claimers never price the host
    from the same reading (2026-12-08: two burst claimers 15 ms apart both saw no young lease).
    Queued callers recheck their position here because waiters can arrive during budget reads.
    The lock is never waited on: a claimer that finds it held defers as `resource_busy` and
    retries on its next poll, so a stopped claimer cannot wedge the queue past its deadline.

    With `side_slot_commands` set, `side` jobs share one extra slot and everything else shares `policy.slots`.
    Memory is priced against every running job, so either lane waits when both would not fit. The load average
    never holds one lane back for the other: on a host that is always loaded the side line would never move.
    A side job still waits out the admission gap and a busy foreground app.
    """
    from governor import admission
    free = []
    orphaned = 0
    low_orphans = 0
    extra = side_slot(policy)
    usable = {extra} if side else set(range(1, policy.slots + 1))
    lane = {extra} if side else set(range(1, MAX_SLOTS + 1)) - {extra}
    gate = (directory / 'admission.lock').open('a')
    try:
        try:
            fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return None, 'resource_busy'
        for slot in range(1, MAX_SLOTS + 1):
            stream = slot_path(directory, slot).open('a')
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                stream.close()
                continue
            free.append((stream, slot))  # Closed by the finally below if the lease cannot be read.
            if lease_group_alive(read_record(lease_path(directory, slot))):
                free.pop()[0].close()
                orphaned += int(slot in lane)
                low_orphans += int(slot in usable)
        free_slots = {number for _, number in free}  # Read while every free slot is still locked here.
        held = len(lane - free_slots)
        eligible = [(stream, slot) for stream, slot in free if slot in usable]
        available = min(len(eligible), max(0, len(usable) - held))
        if ticket is not None:
            position = queue_position(inventory.live_tickets(ticket.parent), ticket, inventory.fresh_after(policy))
        if position > available:
            after_orphans = min(len(eligible) + low_orphans, len(usable) - held + orphaned)
            return None, 'previous_job_alive' if position <= after_orphans else 'resource_busy'
        held_numbers = [n for n in range(1, MAX_SLOTS + 1) if n not in free_slots]
        running = running_leases(directory, held_numbers)
        beside = [job for number, job in zip(held_numbers, running) if side or number in lane]
        stream, slot = eligible[0]
        free = [(other, number) for other, number in free if number != slot]
        for other, _ in free:
            other.close()
        free = []
        cap = effective_rss_cap(job_class, policy)
        budget = min(budget_mb or cap, cap)
        memory_reason = pressure_reason(policy, bool(running), budget_mb=budget, jev_admit=jev_admit,
                                        reserve_mb=admission.reserve_mb(running, {}), job_class=job_class)
        reason = admission_gap(policy, beside) or evaluate_load(directory, policy, len(beside), memory_reason)['blocker']
        if side and reason == 'cpu_pressure':
            reason = None
        if reason:
            stream.close()
            return None, reason
        try:
            owner_fields = {'supervisor_pid': owner.pid, 'supervisor_identity': owner.identity} if owner else {}
            write_record(lease_path(directory, slot), {'job_id': job_id, 'executable': job_class, 'slot': slot,
                                                       'budget_mb': budget, 'claimed_ns': time.time_ns(),
                                                       **owner_fields})
        except OSError:
            stream.close()  # Never admit a job the next claimer cannot price.
            raise
        return stream, slot
    finally:
        for stream, _ in free:
            stream.close()
        gate.close()


def announce_disk_reclaim(directory, command, policy):
    """Best-effort: when free disk is under the soft threshold, queue a `disk_reclaim` context for the
    steward (deduped to one per 30 min), whether or not this job is deferred. Never raises."""
    try:
        from governor import admission, context
        from governor.state import governor_directory
        from governor.snapshot import take as take_snapshot
        governor_dir = governor_directory()
        snapshot = take_snapshot(governor_dir, directory)
        if admission.needs_reclaim(snapshot, policy):
            job_class = job_class_of(command)
            context.append_inbox_deduped(governor_dir, context.build('disk_reclaim', job_class, snapshot, policy))
    except Exception as error:  # noqa: BLE001 - must never block a job
        print(f'with-heavy-lock: disk reclaim check unavailable ({type(error).__name__}: {error})',
              file=sys.stderr)


def announce_governor_context(directory, reason, command, policy):
    """The whole reclaim interface (2026-09-29 founder rescope): a compact CONTEXT block to stderr

    plus one instruction line, on every deny/defer. Read-only and best-effort: any failure here
    (missing governor package, a slow probe, a permission error) is swallowed so a deferral is
    never turned into a crash. No kill or delete ever happens as a result of this call.
    """
    try:
        from governor import admission, context, registry as governor_registry
        from governor.state import governor_directory
        from governor.snapshot import take as take_snapshot
        governor_dir = governor_directory()
        snapshot = take_snapshot(governor_dir, directory)
        job_class = job_class_of(command)
        table = processes()
        try:
            registry = governor_registry.build(table=table)
        except Exception:  # noqa: BLE001 - the registry join is best-effort; bare pids still work
            registry = {}
        from governor import jev_client
        # The verdict the queued-time consult (consult_jev) cached for this class, if any.
        jev_decision = jev_client._cached_decision(governor_dir, job_class, time.time(), policy.wait_seconds)
        built = context.build(reason, job_class, snapshot, policy, jev_decision=jev_decision,
                              registry=registry, table=table, runtime=caller_runtime())
        print(context.render_stderr_block(built), file=sys.stderr)
        context.write_last_context(governor_dir, built)
        context.append_inbox(governor_dir, built)
        event(directory, 'governor_decision', job_id=None, reason=reason,
              floors_fired=built['floors_fired'], d_rule=built['d_rule'], jev=jev_decision, enforced=False)
    except Exception as error:  # noqa: BLE001 - this path must never turn a deferral into a crash
        print(f'with-heavy-lock: governor context unavailable ({type(error).__name__}: {error})',
              file=sys.stderr)


def consult_jev(directory, job_id, command, policy):
    """Ask JEV once, when a job first finds itself queued (the contended acquire).

    Records rule D's and JEV's verdicts side by side as a `governor_decision` event (stage
    `queued`) so shadow mode can be graded, and fills the per-class cache `admit_preview` and the
    deferral CONTEXT read. Never changes this job's admission: the slot loop above is the only
    arbiter until `jev_admission=enforce`. Best-effort; never raises. Runs on a daemon thread (see
    `start_jev_consult`) so a JEV call of up to `jev_deadline_ms` never stalls the ticket heartbeat.
    """
    try:
        from governor import admission, jev_client
        from governor.state import governor_directory
        from governor.snapshot import take as take_snapshot
        governor_dir = governor_directory()
        snapshot = take_snapshot(governor_dir, directory, persist=False)
        job_class = job_class_of(command)
        floors = admission.floors_fired(snapshot, policy)
        d_result = admission.rule_d(job_class, snapshot, policy)
        jev_decision = None
        if not floors:
            jev_client.refresh_credential(governor_dir)
            jev_decision = jev_client.decide(job_class, snapshot, policy, governor_dir)
        event(directory, 'governor_decision', job_id=job_id, reason='contended', stage='queued',
              job_class=job_class, floors_fired=floors, d_rule=d_result, jev=jev_decision,
              enforced=policy.jev_admission == 'enforce')
    except Exception as error:  # noqa: BLE001 - a failed consult must never touch the job
        print(f'with-heavy-lock: JEV consult unavailable ({type(error).__name__}: {error})',
              file=sys.stderr)


def ticket_order(path):
    name = path.name
    if name.startswith('0-'):
        return (0, name[2:])
    return (1, name.removeprefix('1-'))  # Legacy and prefixed normal tickets share one order.


def queue_position(live, ticket, fresh_after):
    """1 + the live, fresh, NON-yielding tickets ahead. A yielding ticket (refused for memory,
    within YIELD_MAX_SECONDS) lets a smaller job behind it take the slot it cannot use. Only tickets for the
    same slots compete: side-slot jobs wait behind each other, never behind the main line or ahead of it."""
    order, side = ticket_order(ticket), waits_for_side_slot(ticket)
    return 1 + sum(1 for path in inventory.contending(live, fresh_after)
                   if ticket_order(path) < order and waits_for_side_slot(path) == side)


def waits_for_side_slot(ticket):
    return bool((read_record(ticket) or {}).get('side'))


def job_budget(command, policy):
    """This job's class p90 RSS capped at `effective_rss_cap`, in MiB.

    An unmodeled class (fewer than 10 completions; `class_row` falls back to `other-heavy`) or any
    read failure keeps the conservative flat effective cap. Never raises. The running jobs' reserve
    is not read here: `claim_slot` reads it fresh under the slot locks.
    """
    try:
        from governor import admission
        from governor.state import governor_directory
        from governor.snapshot import take as take_snapshot
        snapshot = take_snapshot(governor_directory(), state_directory(), persist=False)
        job_class = job_class_of(command)
        stats = snapshot.get('class_stats') or {}
        p90 = admission.class_row(stats, job_class).get('rss_p90_mb')
        cap = effective_rss_cap(job_class, policy)
        budget = min(float(p90), cap) if p90 else cap
        return budget
    except Exception:  # noqa: BLE001 - a budget read failure must fall back, never block admission
        return effective_rss_cap(job_class_of(command), policy)


def jev_admits(command, policy):
    """A fresh cached JEV admit for this job's class, honoured only under `jev_admission=enforce`."""
    if policy.jev_admission != 'enforce':
        return False
    try:
        from governor import jev_client
        from governor.state import governor_directory
        job_class = job_class_of(command)
        cached = jev_client._cached_decision(governor_directory(), job_class, time.time(), policy.decision_ttl_s)
        return bool(cached and cached.get('admit') and cached.get('source') == 'jev')
    except Exception:  # noqa: BLE001 - no verdict is simply no JEV admit
        return False


def invalidate_jev_admit(command):
    try:
        from governor import jev_client
        from governor.state import governor_directory
        jev_client.invalidate_decision(governor_directory(), Path(command[0]).name if command else 'other-heavy')
    except Exception:  # noqa: BLE001 - a stale verdict only expires by TTL, never blocks the job
        pass


def start_jev_consult(directory, job_id, command, policy):
    import threading
    thread = threading.Thread(target=consult_jev, args=(directory, job_id, command, policy), daemon=True)
    thread.start()
    return thread


# The urgent lane is served first; `turn_delay_seconds` orders the waiters within a lane. The caller
# decides what is urgent (the runner stays repo-agnostic) and says so with KEEL_HEAVY_PRIORITY.
PRIORITY_LANES = {'urgent': '0', 'normal': '1'}


def job_priority(env=None):
    """'urgent' when the caller set KEEL_HEAVY_PRIORITY=urgent, else 'normal'."""
    value = (os.environ if env is None else env).get('KEEL_HEAVY_PRIORITY', '').strip()
    if value and value not in PRIORITY_LANES:
        print(f'with-heavy-lock: ignoring KEEL_HEAVY_PRIORITY={value!r}; expected urgent or normal.',
              file=sys.stderr)
    return value if value in PRIORITY_LANES else 'normal'


HISTORY_BYTES = 8_000_000  # about a week of events (2026-12-22); parsed once per queued job, in 0.07 s
MIN_RUNS = 3  # fewer finished runs than this is not a usual run time
RECENT_RUNS = 20
UNKNOWN_RUN_SECONDS = 60
DELAY_PER_RUN_SECOND = 30
AGE_LIMIT_SECONDS = 2700
AGE_LIMIT_WAIT_SHARE = 0.75


def run_keys(executable, args):
    """What counts as "the same command", most specific first; `args` are `event_args`."""
    return list(dict.fromkeys([(executable, *args), (executable, *args[:1]), (executable,)]))


def finished_runs(directory):
    """`(executable, args, seconds)` of the jobs that finished in the recent event history, oldest first."""
    try:
        with (directory / 'events.jsonl').open('rb') as stream:
            stream.seek(max(0, stream.seek(0, os.SEEK_END) - HISTORY_BYTES))
            lines = stream.read().splitlines()
    except OSError:
        return []
    started, runs = {}, []
    for line in lines:
        try:
            record = json.loads(line)
            name, job_id = record['event'], record['job_id']
            if name == 'started':
                started[job_id] = record
            elif name == 'completed' and job_id in started:
                begin = started.pop(job_id)
                seconds = (datetime.fromisoformat(record['ts']) - datetime.fromisoformat(begin['ts'])).total_seconds()
                runs.append((begin['executable'], tuple(begin.get('args') or ()), max(0.0, seconds)))
        except (ValueError, KeyError, TypeError):
            continue  # A line cut by the window, or an event without a job.
    return runs


def usual_run_seconds(executable, args, runs):
    """Median of the latest runs of the most specific command with enough of them, else None."""
    for key in run_keys(executable, args):
        seconds = [run[2] for run in runs if key in run_keys(run[0], run[1])][-RECENT_RUNS:]
        if len(seconds) >= MIN_RUNS:
            return statistics.median(seconds)
    return None


def turn_delay_seconds(usual, wait_seconds=None, prompt=False):
    """The queue's one ordering rule: a job's turn is its arrival plus this delay, earliest turn first.

    The delay grows with the usual run time, so shorter jobs go first, and it is capped, so within its
    lane no job is passed by one arriving more than `AGE_LIMIT_SECONDS` after it. A job with a deadline
    (`wait_seconds`) is delayed by at most a share of it, or it would defer before its turn.

    The turn is fixed at arrival and is the ticket's name, so ordering costs no probe while waiting, and
    a runner without this rule reads the same order from the same names: two versions never each wait
    for the other. Such a runner's own ticket has no delay, so new arrivals never pass it.

    An unknown command counts as `UNKNOWN_RUN_SECONDS`: such jobs had a median of 23 s but a mean of 246 s
    (2026-12), so they go behind commands known to take seconds and ahead of those known to be long.

    A `prompt` command (policy `prompt_commands`) has no delay: its turn is its arrival, so it still waits for
    every job whose turn has come. It stays in the normal lane; only the urgent lane passes everything.
    """
    if prompt:
        return 0
    limit = AGE_LIMIT_SECONDS if wait_seconds is None else min(AGE_LIMIT_SECONDS, AGE_LIMIT_WAIT_SHARE * wait_seconds)
    return min(limit, DELAY_PER_RUN_SECOND * (UNKNOWN_RUN_SECONDS if usual is None else usual))


def ticket_name(priority, turn_ns, pid):
    """Keep normal ticket names compatible with timestamp-only runners."""
    lane = PRIORITY_LANES[priority]
    stamp = f'{turn_ns:020d}-{pid}.json'
    return f'{lane}-{stamp}' if priority == 'urgent' else stamp


def blocking_pids(directory, live, ticket):
    """The processes whose exit can give `ticket` its turn: running jobs' supervisors and leaders, and waiters ahead."""
    def field(path, *names):
        try:
            record = read_record(path) or {}
        except (OSError, ValueError):
            return []
        return [record.get(name) for name in names]
    running = [pid for slot in range(1, MAX_SLOTS + 1)
               for pid in field(lease_path(directory, slot), 'supervisor_pid', 'pgid')]
    order = ticket_order(ticket)
    return running + [pid for path in live if ticket_order(path) < order for pid in field(path, 'pid')]


def acquire(directory, policy, job_id, command, hold=False):
    """Queue for a slot. Returns (stream, slot), or None when the wait deadline defers the job.

    `hold` (`with-heavy-lock --hold`) has no deadline: the job keeps its ticket in this process
    until a slot admits it, re-checking memory pressure and load on every claim, so its caller waits
    on one process exit instead of a deferral it has to requeue by hand (2026-12-16).

    Between checks the waiter blocks in `queue_wait` and is woken by the release of a slot, so the next
    job starts as soon as the previous one ends (2026-12-22).
    """
    queue = directory / 'queue'
    queue.mkdir(exist_ok=True, mode=0o700)
    started = time.monotonic()
    deadline = None if hold else started + policy.wait_seconds
    owner = processes()[os.getpid()]
    priority = job_priority()
    arrived_ns = time.time_ns()
    usual = usual_run_seconds(job_class_of(command), event_args(command), finished_runs(directory))
    prompt = any(matches_prefix(command, prefix) for prefix in policy.prompt_commands)
    delay = turn_delay_seconds(usual, None if hold else policy.wait_seconds, prompt)
    ticket = queue / ticket_name(priority, arrived_ns + int(delay * 1e9), owner.pid)
    # 'class' lets admit_preview price the queue by what is actually waiting, not by the caller.
    record = {'pid': owner.pid, 'identity': owner.identity, 'job_id': job_id, 'enqueued': time.time(),
              'class': Path(command[0]).name if command else 'other-heavy', 'priority': priority}
    side = any(matches_prefix(command, prefix) for prefix in policy.side_slot_commands)
    if side:
        record = {**record, 'side': True}
    capacity = 1 if side else policy.slots
    event(directory, 'queued', job_id=job_id, pid=os.getpid(), cwd=working_directory(),
          executable=Path(command[0]).name, args=event_args(command),
          wait_seconds=None if hold else policy.wait_seconds, hold=hold, caller=caller_runtime(),
          priority=priority, load1=observed_load1(), usual_run_seconds=usual, turn_delay_seconds=round(delay, 1))
    progress_at = None
    budget_mb = None  # this job's class p90 RSS, read once on first reaching the front
    last_consult = time.monotonic()  # the first JEV consult starts with the first QUEUED line
    handlers = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    def interrupted(signum, _frame):
        raise Interrupted(signum)
    for sig in handlers:
        signal.signal(sig, interrupted)
    def beat():
        try:
            os.utime(ticket)  # Heartbeat: a stopped or hung waiter stops refreshing its ticket.
        except FileNotFoundError:
            pass  # Restored on the next check.
    watch = None
    woken = False
    live, position = [], capacity  # until the first check answers
    try:
        watch = QueueWatch(directory)
        write_record(ticket, record)
        while True:
            beat()
            try:
                live = prune_tickets(queue)
                if ticket not in live:
                    write_record(ticket, record)  # Restore a wrongly pruned ticket at its original place.
                    live = sorted([*live, ticket])
                # Skip, never delete, a live waiter whose heartbeat stalled -- or one that is yielding
                # (refused for memory, so a smaller job behind it may use the slot it cannot).
                position = queue_position(live, ticket, inventory.fresh_after(policy))
                reason = 'resource_busy'
                if position <= capacity:  # A waiter behind every slot's worth of waiters cannot be next.
                    if budget_mb is None:
                        budget_mb = job_budget(command, policy)
                    jev_admit = jev_admits(command, policy)
                    stream, claimed = claim_slot(directory, policy, position, budget_mb=budget_mb,
                                                 jev_admit=jev_admit, job_class=job_class_of(command),
                                                 job_id=job_id, owner=owner, ticket=ticket, side=side)
                    if stream:
                        if jev_admit:
                            invalidate_jev_admit(command)  # one admit = one job
                        return stream, claimed
                    reason = claimed
                    if reason == 'memory_pressure' and time.monotonic() - last_consult >= policy.decision_ttl_s:
                        start_jev_consult(directory, job_id, command, policy)  # refresh the grey-zone verdict
                        last_consult = time.monotonic()
            except subprocess.TimeoutExpired:
                # A slow `ps` says nothing about this job: keep its place and check again (2026-12-22, a
                # held job lost position 7 after nine minutes to one 5 s listing).
                reason = 'host_probe_slow'
            yielding = reason == 'memory_pressure' and time.monotonic() - started < YIELD_MAX_SECONDS
            if bool(record.get('yield')) != yielding:
                record = {**record, 'yield': yielding}
                write_record(ticket, record)
                announce_release(directory)  # The waiter behind may now pass this one.
            now = time.monotonic()
            if deadline is not None and now >= deadline:
                event(directory, 'deferred', job_id=job_id, reason=reason,
                      waited_seconds=round(now - started, 1), wait_seconds=policy.wait_seconds,
                      position=position, holder=holder_fields(directory, policy),
                      priority=priority, load1=observed_load1())
                print('with-heavy-lock: DEFERRED (' + reason + '); no command started. '
                      'Do not retry unchanged or treat this as test success. No CI push is authorized.',
                      file=sys.stderr)
                announce_governor_context(directory, reason, command, policy)
                return None
            if progress_at is None or now >= progress_at:
                if progress_at is None:
                    start_jev_consult(directory, job_id, command, policy)
                label = ('QUEUED' if progress_at is None else 'still QUEUED') + \
                    (' (urgent)' if priority == 'urgent' else '')
                waited = '' if progress_at is None else f' after {now - started:.0f}s'
                until = ('held until a slot admits it (--hold)' if deadline is None
                         else f'waiting up to {policy.wait_seconds:g}s')
                print(f'with-heavy-lock: {label} at position {position}{waited}; '
                      f'{holder_description(directory, policy)}; {until}.', file=sys.stderr)
                progress_at = now + QUEUE_PROGRESS_SECONDS
            # One short recheck after a wake covers a lock released just behind its event, and a claim
            # that lost `admission.lock` to another waiter woken by the same event.
            at_front = position <= capacity
            pause = policy.poll_seconds * (1 if woken and at_front else FRONT_RECHECK_POLLS if at_front
                                           else BACK_RECHECK_POLLS)
            if deadline is not None:
                pause = min(pause, max(0, deadline - time.monotonic()))
            woken = watch.wait(pause, policy.poll_seconds, blocking_pids(directory, live, ticket), beat)
    finally:
        if watch is not None:
            watch.close()
        ticket.unlink(missing_ok=True)
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


def child_environment(policy, job_id, command=()):
    preload = Path(__file__).resolve().with_name('heavy_node.cjs')
    if not preload.is_file():
        raise ValueError('worker-cap preload is missing; refusing an uncapped job')
    node_options = os.environ.get('NODE_OPTIONS', '')
    # This is a per-process heap aid. The supervisor enforces aggregate RSS.
    require = '--require=' + json.dumps(str(preload))
    options = node_options if require in node_options else node_options + ' --max-old-space-size=2048 ' + require
    env = {**os.environ, 'KEEL_HEAVY_LOCK_HELD': '1', 'KEEL_HEAVY_JOB_ID': job_id,
            'KEEL_HEAVY_MAX_WORKERS': str(int(policy.max_workers)),
            'KEEL_HEAVY_TURBO_CONCURRENCY': str(int(policy.turbo_concurrency)),
            'NODE_OPTIONS': options.strip()}
    return test_tmpdir_environment(env, command)


def test_tmpdir_environment(env, command):
    # The harness selector alone owns mount, ownership and real-I/O fallback checks.
    if job_class_of(command) not in {'wt-verify.sh', 'cynap-sandbox'}:
        return env
    try:
        from keel_test_tmpdir import command_env
        selected = command_env({**env, 'KEEL_TEST_TMPDIR_ENABLED':
                                env.get('KEEL_TEST_TMPDIR_ENABLED', '1')})
        # Keep the default local to this selection, without enabling nested other classes.
        return {**env, 'TMPDIR': selected['TMPDIR']} if 'TMPDIR' in selected else env
    except (ImportError, OSError):
        return env  # Optional storage must never refuse an otherwise runnable job.


class Job:
    """The supervised command, observed as every live process of the session it leads."""

    def __init__(self, root, lease_path, lease):
        self.root = root
        self.lease_path = lease_path
        self.lease = lease
        self.recorded = None  # The member list last written; None until the lease is published.
        self.lease_error = None
        self.leader_ended = False  # The main process is a zombie: unreaped, so its pid cannot be reused.
        self.detached = {}  # pid -> identity of live descendants that left the session (setsid).

    def members(self):
        table = processes()
        if 'leader_identity' not in self.lease:  # First sample: the child is still behind its gate.
            self.lease = {**self.lease, 'leader_identity': table[self.root].identity}
        members = job_members(self.root, self.lease['leader_identity'], table)
        self.leader_ended = self.root not in table or table[self.root].state.startswith('Z')
        self.detached = detached_descendants(members, self.detached, table)
        recorded = sorted([p.pid, p.pgid, p.identity] for p in members)
        if recorded != self.recorded:
            try:
                write_record(self.lease_path, {**self.lease, 'members': recorded})
            except OSError as error:
                # Best-effort: a lease that cannot be rewritten must never stop the job from being budgeted
                # or stopped. Liveness reads the session, so a stale member list still guards the slot.
                if str(error) != self.lease_error:
                    print('with-heavy-lock: lease update failed; still supervising: ' + str(error), file=sys.stderr)
                self.lease_error = str(error)
            else:
                self.recorded = recorded
                self.lease_error = None
        return members

    def sampled(self):
        try:
            return self.members()
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
            return None  # Unknown, never "gone".

    def stop(self, term_seconds=0.3):
        """TERM, up to `term_seconds` to exit, KILL, then up to 2 s for the job to vanish.

        Returns the members still alive afterwards, or None when sampling failed and survival is unknown.
        """
        for sig in (signal.SIGTERM, signal.SIGKILL):
            members = self.sampled()  # Re-sampled: catches processes started during the grace period.
            if members == []:
                return []
            if members is None:
                print('with-heavy-lock: process sample failed; signalling the job group', file=sys.stderr)
                try:
                    os.killpg(self.root, sig)
                except (ProcessLookupError, PermissionError):
                    pass
            else:
                signal_members(members, self.root, sig)
            if sig == signal.SIGTERM:
                deadline = time.monotonic() + term_seconds
                time.sleep(0.3)
                while time.monotonic() < deadline and self.sampled() != []:
                    time.sleep(0.3)
        # A process forked after the last sample, or stuck in uninterruptible I/O, can outlive KILL.
        deadline = time.monotonic() + 2
        while True:
            survivors = self.sampled()
            if survivors == [] or time.monotonic() >= deadline:
                return survivors
            time.sleep(0.1)


def detached_descendants(members, known, table):
    """`{pid: identity}` of live processes the job started that are no longer in its session.

    Proven by parentage alone: the parent is a member, or a process already proven here, in this same sample.
    """
    inside = {p.pid for p in members}
    found = {pid: identity for pid, identity in known.items()
             if pid in table and table[pid].identity == identity and not table[pid].state.startswith('Z')}
    while True:
        new = {p.pid: p.identity for p in table.values()
               if (p.ppid in inside or p.ppid in found) and p.pid not in inside and p.pid not in found
               and not p.state.startswith('Z')}
        if not new:
            return found
        found = {**found, **new}


def describe_processes(pids):
    """`{pid, cpu_percent, command}` of each pid still running; only the pid when `ps` cannot answer."""
    if not pids:
        return []
    try:
        result = subprocess.run(['ps', '-o', 'pid=,pcpu=,command=', '-p', ','.join(map(str, sorted(pids)))],
                                text=True, errors='replace', capture_output=True, timeout=5,
                                env={**os.environ, 'LC_ALL': 'C'})
        rows = [line.split() for line in result.stdout.splitlines()]
        return [{'pid': int(row[0]), 'cpu_percent': float(row[1]), 'command': ' '.join([row[2], *event_args(row[2:])])}
                for row in rows if len(row) > 2]
    except (OSError, ValueError, subprocess.SubprocessError):
        return [{'pid': pid} for pid in sorted(pids)]


def report_leftovers(leftovers, outcome):
    for process in leftovers:
        print(f"with-heavy-lock: this job's main process ended but left pid {process['pid']} running "
              f"({process.get('command', 'command unknown')}, {process.get('cpu_percent', '?')}% CPU); {outcome}",
              file=sys.stderr)


def signal_members(members, root, sig):
    # A group is signalled whole only when it is the job's own or its leader is a member; any
    # other member is signalled by pid. Never this supervisor or its group.
    pids = {p.pid for p in members}
    groups = {p.pgid for p in members if p.pgid == root or p.pgid in pids} - {os.getpgrp()}
    targets = [(os.killpg, pgid) for pgid in sorted(groups)]
    targets += [(os.kill, p.pid) for p in members if p.pgid not in groups and p.pid != os.getpid()]
    for send, target in targets:
        try:
            send(target, sig)
        except (ProcessLookupError, PermissionError):
            pass  # Exited since the sample.


def observed_free_percent():
    # A failed sample counts as "not low": the observer must never stop a job or crash the supervisor.
    try:
        return free_percent()
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, ValueError, OSError):
        return None


SAMPLE_BLIND_SECONDS = 60
# Once the main process has ended, what it left running gets this long to finish before it is stopped.
LEFTOVER_GRACE_SECONDS = 30
LEFTOVER_TERM_SECONDS = 3  # Between TERM and KILL, so a server can close its files.


def newer_job_running(directory, lease):
    """Whether a job started after this one still has a live supervisor to stop it under pressure."""
    try:
        table = processes()
        for slot in range(1, MAX_SLOTS + 1):
            other = read_record(lease_path(directory, slot))
            if not other or other.get('job_id') == lease['job_id']:
                continue
            supervisor = table.get(other.get('supervisor_pid'))
            if (supervisor and supervisor.identity == other.get('supervisor_identity')
                    and other.get('started_ns', 0) > lease['started_ns']):
                return True
    except (OSError, ValueError, subprocess.SubprocessError):
        return False  # Unknown: stop this job, as a single job would be stopped.
    return False


RSS_HEADROOM_WARN_FRACTION = 0.85


def warn_headroom_low(directory, job_id, job_class, peak, cap):
    """A completed job above 85% of its cap is one growth step from a kill: say so now."""
    if peak <= RSS_HEADROOM_WARN_FRACTION * cap:
        return
    event(directory, 'rss_headroom_low', job_id=job_id, job_class=job_class,
          peak_rss_mb=round(peak, 2), cap_mb=cap)
    print(f'with-heavy-lock: rss_headroom_low; job peak {peak:.1f} MiB is over '
          f'{RSS_HEADROOM_WARN_FRACTION:.0%} of its {cap:g} MiB cap.', file=sys.stderr)


def finish(child, job, members, directory, job_id, job_class, peak, cap):
    """Close a job whose main process ended: stop what it left in its session, and name every leftover.

    The main process is reaped only after the stop, so the session id signalled cannot belong to anyone else.
    A detached leftover is named, never stopped: leaving the session is how a daemon asks to outlive its job.
    """
    leftovers = describe_processes([p.pid for p in members])
    survivors = job.stop(LEFTOVER_TERM_SECONDS) if members else []
    code = child.wait(timeout=5)
    result = code if code >= 0 else 128 - code
    detached = describe_processes(job.detached)
    left = {key: value for key, value in (('leftovers', leftovers), ('detached', detached)) if value}
    if survivors != []:
        left['survivors'] = 'unknown' if survivors is None else len(survivors)
    event(directory, 'completed', job_id=job_id, reason='exit', peak_rss_mb=round(peak, 2), exit_code=result, **left)
    outcome = f'stopped it after {LEFTOVER_GRACE_SECONDS:g}s to hand on the slot' if survivors == [] else \
        'tried to stop it, but not everything ended'
    report_leftovers(leftovers, outcome + '. Work that must finish has to be waited for by the main process.')
    report_leftovers(detached, 'it detached itself, so it was not stopped and now runs beside the next job. '
                               'Stop it only if this job started it for itself.')
    warn_headroom_low(directory, job_id, job_class, peak, cap)
    return result


def supervise(child, job, policy, max_seconds, directory, job_id, interruption, job_class=None):
    started = time.monotonic()
    peak = 0.0
    low_since = None
    blind_since = None
    ended_at = None
    cap = effective_rss_cap(job_class, policy)
    while True:
        if interruption():
            raise InterruptedError(interruption())
        # `ps` can time out or be signalled under load. That says nothing about the job, so a failed
        # sample keeps supervising; only sustained blindness means the job can no longer be budgeted.
        members = job.sampled()
        now = time.monotonic()
        if members is None:
            if blind_since is None:
                blind_since = now
                print('with-heavy-lock: process sample failed; still supervising', file=sys.stderr)
            if now - blind_since >= SAMPLE_BLIND_SECONDS:
                raise OSError('process sampling failed for '
                              f'{SAMPLE_BLIND_SECONDS:g}s; the job cannot be budgeted')
            time.sleep(policy.poll_seconds)
            continue
        blind_since = None
        rss = sum(p.rss_mb for p in members)
        peak = max(peak, rss)
        # Admission checks free memory once; sustained host pressure during the run stops it too.
        sample = observed_free_percent() if members and policy.run_min_free_percent else None
        low = sample is not None and sample < policy.run_min_free_percent
        low_since = (now if low_since is None else low_since) if low else None
        if low and now - low_since >= policy.run_pressure_seconds and newer_job_running(directory, job.lease):
            low_since = now  # The newest job is stopped first; this one gets a fresh window after it goes.
        reason = ('resource_limit' if rss > cap else
                  'wall_time_budget' if now - started > max_seconds else
                  'memory_pressure_during_run' if low and now - low_since >= policy.run_pressure_seconds
                  else None)
        if reason:
            survivors = job.stop()
            child.wait(timeout=5)
            budget = {'budget_seconds': max_seconds} if reason == 'wall_time_budget' else {}
            if survivors != []:
                budget['survivors'] = 'unknown' if survivors is None else len(survivors)
            event(directory, 'completed', job_id=job_id, reason=reason,
                  peak_rss_mb=round(peak, 2), exit_code=137, **budget)
            print(f'with-heavy-lock: {reason}; job peak {peak:.1f} MiB '
                  f'(budget {cap:g} MiB). Only this job was stopped.', file=sys.stderr)
            return 137
        if job.leader_ended and not members:
            # A descendant forked just before the root exited can be missing from the sample that saw the
            # exit (observed under load: completed at peak 0.0 MiB while a forked child ran). Only a
            # sample taken after the exit was observed can say the job is gone.
            members = job.sampled()
        if job.leader_ended and members is not None:
            ended_at = now if ended_at is None else ended_at
            if not members or now - ended_at >= LEFTOVER_GRACE_SECONDS:
                return finish(child, job, members, directory, job_id, job_class, peak, cap)
        wait_for_exit(child.pid, policy.poll_seconds)


def event_args(command):
    # Enough to tell `verify --quick` from `verify`; an argument that may carry a secret is not recorded.
    return ['<redacted>' if '=' in arg or len(arg) > 120 else arg for arg in command[1:4]]


def run_job(command, directory, policy, job_id, stream, slot):
    child = None
    job = None
    gate_read, gate_write = os.pipe()
    received_signal = 0
    original_handlers = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    def interrupted(signum, _frame):
        nonlocal received_signal
        received_signal = signum
    for sig in original_handlers:
        signal.signal(sig, interrupted)
    try:
        # claim_slot wrote the budget, claim time and this supervisor's identity (read by acquire before
        # the claim): no `ps` runs between admission and the job's start.
        claimed = read_record(lease_path(directory, slot)) or {}
        bootstrap = Path(__file__).resolve().with_name('heavy_child.py')
        if not bootstrap.is_file():
            raise ValueError('job startup gate is missing')
        # Only the supervisor holds the slot: a daemon that leaves the group must not inherit it.
        child = subprocess.Popen([sys.executable, str(bootstrap), str(gate_read), *command],
                                 env=child_environment(policy, job_id, command), start_new_session=True,
                                 pass_fds=(gate_read,))
        os.close(gate_read)
        gate_read = None
        # The child is session and group leader: pgid and session id are both its pid. The budget and
        # claim time claim_slot recorded stay on the lease: the next claimer prices this job by them.
        lease = {'budget_mb': claimed.get('budget_mb'), 'claimed_ns': claimed.get('claimed_ns'), 'job_id': job_id,
                 'supervisor_pid': claimed.get('supervisor_pid'),
                 'supervisor_identity': claimed.get('supervisor_identity'), 'pgid': child.pid,
                 'cwd': os.getcwd(), 'executable': Path(command[0]).name, 'slot': slot}
        # The start time orders jobs for run-time pressure; the started event already has its own `ts`.
        job = Job(child.pid, lease_path(directory, slot), {**lease, 'started_ns': time.time_ns()})
        job.members()  # Publishes the lease with the gated child's identity.
        if job.recorded is None:
            raise OSError('the resource lease could not be published')  # Never run a job without one.
        event(directory, 'started', **lease, args=event_args(command), policy=asdict(policy))
        if received_signal:
            raise InterruptedError(received_signal)
        os.write(gate_write, b'1')  # The job cannot run before its lease is published.
        os.close(gate_write)
        gate_write = None
        return supervise(child, job, policy, command_seconds(policy, command), directory, job_id,
                         lambda: received_signal, job_class_of(command))
    except InterruptedError as error:
        event(directory, 'interrupted', job_id=job_id, reason='signal', signal=error.args[0])
        return 128 + int(error.args[0])
    except Exception as error:
        if child is not None:  # The job started; close its record before the error propagates.
            event(directory, 'completed', job_id=job_id, reason='supervisor_error',
                  error=type(error).__name__ + ': ' + str(error))
        raise
    finally:
        # Ignore repeated interruption during owned-process cleanup.
        for sig in original_handlers:
            signal.signal(sig, signal.SIG_IGN)
        for descriptor in (gate_read, gate_write):
            if descriptor is not None:
                os.close(descriptor)
        survivors = job.stop() if job is not None else []
        if child is not None:
            child.wait(timeout=5)
        if survivors == []:
            try:
                lease_path(directory, slot).unlink(missing_ok=True)
            except OSError as error:
                print('with-heavy-lock: lease could not be removed: ' + str(error), file=sys.stderr)
        else:
            # The session check keeps the slot busy until they exit; the next admission then reclaims it.
            count = 'an unknown number of' if survivors is None else str(len(survivors))
            print(f'with-heavy-lock: {count} job processes outlived SIGKILL; the lease is kept until they exit.',
                  file=sys.stderr)
        stream.close()
        announce_release(directory)
        for sig, handler in original_handlers.items():
            signal.signal(sig, handler)


# Probes whose unknown never gates the preview: hang reports feed only the shadow-only app_hang floor.
PREVIEW_UNNEEDED_PROBES = frozenset({'hang_reports'})


def preview_pressure(directory, policy, snapshot, running_jobs, job_class):
    """Machine pressure for `--admit-preview` only: `evaluate_load()` plus the preview floors.

    Returns `(pressure, evaluation)`. `pressure` is `{state, reasons, shadow}`:
    `reasons` is evaluate_load's blocker (cpu_pressure, interactive_foreground, memory_pressure, or
    a protected app) plus the enforced floors (disk, swap_growth, mem_critical); `shadow` holds the
    floors reported but never acted on (app_hang). `state` is 'pressure' when any reason fired, else
    'unknown' when any needed probe is unknown, else 'clear'. The floors stay preview-only:
    `claim_slot` and `evaluate_load` never see them.
    """
    from governor import admission

    unknown = sorted(set(snapshot.get('unknown') or ()) - PREVIEW_UNNEEDED_PROBES)
    held = inventory.held_slots(directory)
    running = running_leases(directory, held)
    main = [job for slot, job in zip(held, running) if slot != side_slot(policy)]
    memory_reason = None if 'memory' in unknown else pressure_reason(
        policy, bool(running), job_class=admission.canonical_class(job_class),
        reserve_mb=admission.reserve_mb(running, {}))
    memory = 'unknown' if 'memory' in unknown else ('pressure' if memory_reason else 'ok')
    evaluation = evaluate_load(directory, policy, running_jobs, memory_reason or admission_gap(policy, main),
                               memory, log=True)
    if 'error' in evaluation['load']:
        unknown.append('cpu_state')
    fired = admission.floors_fired(snapshot, policy)
    reasons = ([evaluation['blocker']] if evaluation['blocker'] else []) + [
        floor for floor in fired if floor not in admission.SHADOW_FLOORS]
    shadow = [floor for floor in fired if floor in admission.SHADOW_FLOORS]
    state = 'pressure' if reasons else ('unknown' if unknown else 'clear')
    return {'state': state, 'reasons': reasons, 'shadow': shadow}, evaluation


def admit_preview(directory, policy, job_class):
    """Read-only admission preview for cynap's `verify-route` (spec §7).

    Never queues (no ticket is written), never claims a slot (no flock is held past the read),
    and never makes a fresh live JEV call -- only a JEV verdict already cached by a real contended
    acquire informs it, so `verify-route`'s per-push preview volume can never drive JEV traffic.
    Any internal failure raises, so the caller (`main()`) fails closed to a non-zero exit -- that
    is what makes `verify-route`'s R4 ("preview unavailable") the safe default.

    Returns exactly the shape verify-route's `admitPreview()` consumes:
    `{decision, source, slots_now, running, queued, eta_wait_p90_s, eta_run_p50_s, eta_total_s,
    pressure}`. `running` and `queued` come from the shared read-only inventory (held slots, live
    tickets), the same rule acquisition counts by; the preview never prunes a ticket. The fast-path
    admit needs `pressure.state == 'clear'`: an unknown probe never fast-admits.

    `job_class` may be a synthetic preview-only name (`cynap-verify-<mode>`) that never appears in
    a recorded lease/event; `admission.canonical_class()` is the one place that maps it to the
    executable it actually runs as (`cynap-sandbox`), so every `class_stats` lookup here goes
    through `admission.class_row()` rather than a raw dict `.get(job_class)`.
    """
    from governor import admission, jev_client
    from governor.state import governor_directory
    from governor.snapshot import take as take_snapshot

    governor_dir = governor_directory()
    snapshot = take_snapshot(governor_dir, directory, persist=False)
    # The previewed job waits for the main line only; a side-slot job is neither ahead of it nor in its slot.
    extra = side_slot(policy)
    leases = [lease for lease in snapshot.get('leases') or [] if extra is None or lease.get('slot') != extra]
    running = running_job_count(directory) - int(extra is not None and extra in inventory.held_slots(directory))
    tickets = [path for path in inventory.live_tickets(directory / 'queue') if not waits_for_side_slot(path)]
    queued = len(tickets)
    class_stats = snapshot.get('class_stats') or {}
    class_row = admission.class_row(class_stats, job_class)
    run_p50 = class_row.get('run_p50_s')
    run_p90 = class_row.get('run_p90_s')

    pressure, evaluation = preview_pressure(directory, policy, snapshot, running, job_class)
    floors = [floor for floor in pressure['reasons'] if floor in admission.FLOOR_NAMES]

    cached_jev = None
    if pressure['state'] == 'clear' and running < policy.slots:
        decision, source, slots_now = 'admit', 'fast_path', policy.slots
    else:
        d_result = admission.cheap_class_bonus(
            job_class, snapshot, policy, admission.rule_d(job_class, snapshot, policy, running=running))
        source, slots_now, admit = 'd_rule', d_result['slots_now'], d_result['admit']
        if not floors:
            cached_jev = jev_client._cached_decision(governor_dir, job_class, time.time(), policy.decision_ttl_s)
        # The slot loop admits only below the fixed `policy.slots` with no pressure (the fast path
        # above), so anything else really queues. Rule D and JEV are reported for grading, never
        # applied -- a preview that promised an admit the loop will not honor would keep verify
        # local behind a queue it never priced. 'shadow_queue' is verify-route's contract value.
        decision, source, slots_now = 'deny', 'shadow_queue', policy.slots

    if decision == 'admit':
        eta_wait_p90_s = 0.0
    else:
        wait_candidates = []
        for lease in leases:
            lease_row = admission.class_row(class_stats, lease.get('class'))
            lease_p90 = lease_row.get('run_p90_s')
            if lease_p90 is not None:
                wait_candidates.append(max(0.0, lease_p90 - lease.get('age_s', 0)))
        if wait_candidates:
            min_wait = min(wait_candidates)
        elif running > 0:
            # A deny with running jobs but no per-class run-time data (a brand-new class, or a
            # cold class_stats before any job of this kind has ever completed) must not silently
            # report ETA 0 -- verify-route's R6 (ETA>600s -> CI) can never fire on a false 0
            # (live bug, 2026-09-29). `policy.wait_seconds` (with-heavy-lock's own queue timeout)
            # is the conservative, always-available floor for "unknown, but definitely not zero".
            min_wait = float(policy.wait_seconds)
        else:
            min_wait = 0.0
        # Price the queue by what is actually waiting: each ticket's own class p90, shared across
        # the slots that really drain it. A ticket with no recorded class (written before tickets
        # carried one) or an unmodeled class is priced as the caller's class, the old estimate.
        ahead = []
        for path in tickets:
            ticket_class = (read_record(path) or {}).get('class')
            ahead.append(admission.class_row(class_stats, ticket_class).get('run_p90_s') if ticket_class else None)
        queue_term = sum(p90 if p90 is not None else (run_p90 or 0) for p90 in ahead) / max(slots_now, 1)
        eta_wait_p90_s = min_wait + queue_term
    eta_run_p50_s = run_p50 if run_p50 is not None else 0.0
    eta_total_s = eta_wait_p90_s + eta_run_p50_s

    deny_reason = None if decision == 'admit' else (evaluation['blocker'] or 'queue')
    return {'decision': decision, 'source': source, 'slots_now': slots_now, 'running': running,
            'load': evaluation['load'], 'deny_reason': deny_reason, 'queued': queued, 'eta_wait_p90_s': round(eta_wait_p90_s, 1),
            'eta_run_p50_s': round(eta_run_p50_s, 1), 'eta_total_s': round(eta_total_s, 1),
            'jev': cached_jev, 'pressure': pressure}


def custom_rules(home=None):
    """`~/.keel/resource-commands.json`, the classifier hook's custom heavy-command rules ({} when absent or invalid)."""
    path = (home or Path(os.path.expanduser('~/.keel'))) / 'resource-commands.json'
    try:
        value = json.loads(path.read_text()) if path.exists() else {}
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def heavy_command_module():
    """The classifier the hook uses, so the runner and the hook can never disagree."""
    # <keel>/.claude/hooks from the source tree, ~/.claude/hooks from the installed ~/.keel/resource-hooks.
    hooks = str(Path(__file__).resolve().parents[2] / '.claude' / 'hooks')
    if hooks not in sys.path:
        sys.path.insert(0, hooks)
    import heavy_command
    return heavy_command


def classifier_rules():
    return {name: verbs for name, verbs in custom_rules().items() if name != 'background_required'}


def classify_argv(argv):
    """`--classify -- <argv>`: the classifier hook's verdict for one argv.

    Read-only: no policy load, no state directory, no lease, no queue ticket. Custom rules come
    from the same `resource-commands.json` the hook reads, so the two can never disagree.
    """
    return heavy_command_module().inspect_words(list(argv), classifier_rules(), working_directory()) is not None


def main():
    command = sys.argv[1:]
    if command[:1] == ['--classify']:
        argv = command[2:] if command[1:2] == ['--'] else command[1:]
        try:
            print('heavy' if classify_argv(argv) else 'light')
        except (OSError, ValueError, ImportError) as error:
            print('with-heavy-lock: --classify unavailable: ' + str(error), file=sys.stderr)
            return 69
        return 0
    try:
        policy = load_policy()
        directory = state_directory()
        if command == ['--status']:
            leases = []
            for slot in range(1, MAX_SLOTS + 1):
                lease = read_record(lease_path(directory, slot))
                live = not lock_available(directory, slot) or lease_group_alive(lease)
                if slot <= policy.slots or live:
                    leases.append({'slot': slot, 'live': live, 'lease': lease})
            print(json.dumps({**asdict(policy), 'live': any(entry['live'] for entry in leases),
                              'lease': next((entry['lease'] for entry in leases if entry['lease']), None),
                              'leases': leases, 'state_dir': str(directory)}))
            return 0
        if command == ['--cpu-check']:  # dry: the CPU admission decision for one more job, nothing claimed
            held = running_job_count(directory)
            print(json.dumps({**cpu_state(policy, held, job_sessions(directory)),
                              'max_load_per_core': policy.max_load_per_core,
                              'interactive_max_jobs': policy.interactive_max_jobs}, sort_keys=True))
            return 0
        if command == ['--check-lease']:
            return 0 if valid_lease(directory) else 75
        if command[:1] == ['--admit-preview']:
            try:
                job_class = command[command.index('--class') + 1]
            except (ValueError, IndexError):
                print('with-heavy-lock: --admit-preview requires --class <name>', file=sys.stderr)
                return 64
            try:
                result = admit_preview(directory, policy, job_class)
            except Exception as error:  # noqa: BLE001 - any failure here must fail closed (verify-route R4)
                print(f'with-heavy-lock: admit-preview unavailable: {type(error).__name__}: {error}',
                      file=sys.stderr)
                return 70
            print(json.dumps(result, sort_keys=True))
            return 0
        hold = command[:1] == ['--hold']
        if hold:
            command = command[1:]
        if command[:1] == ['--']:
            command = command[1:]
        if not command or command[0].startswith('--') and sys.argv[1:2] != ['--']:  # `--help` or a mistyped option is never a job
            print('usage: with-heavy-lock [--status|--check-lease|--cpu-check|--classify -- ARGV] '
                  '| [--hold] [--] COMMAND [ARGS...]', file=sys.stderr)
            return 64
        # The project's own gate (its `verify`) already chose to run here, and its steps are its own.
        project_gate = os.environ.get('KEEL_PROJECT_GATE') == '1'
        classifier, rules = heavy_command_module(), classifier_rules()
        route = None if project_gate else classifier.routed_suite(command, rules, working_directory())
        if route:
            print(classifier.suite_refusal(route) + '\nwith-heavy-lock: nothing ran.', file=sys.stderr)
            return 64
        if valid_lease(directory):
            os.execvpe(command[0], command, child_environment(policy, os.environ['KEEL_HEAVY_JOB_ID'], command))
        steps = [] if project_gate else classifier.bundle_steps(command, rules, working_directory())
        if steps:
            print('next: put `with-heavy-lock --hold --` before each heavy command inside the script, then run the '
                  'script itself without it, in the background.\n'
                  f'with-heavy-lock: {len(steps)} heavy steps in one script would hold the only slot together '
                  f'({", ".join(kind for kind, _queued in steps)}); nothing ran.', file=sys.stderr)
            return 64
        policy = cap_wait_for_codex(policy)
        job_id = uuid.uuid4().hex
        announce_disk_reclaim(directory, command, policy)
        try:
            claimed = acquire(directory, policy, job_id, command, hold=hold)
        except Interrupted as error:
            event(directory, 'interrupted', job_id=job_id, reason='signal', signal=error.args[0])
            return 128 + int(error.args[0])
        return run_job(command, directory, policy, job_id, *claimed) if claimed else 75
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print('with-heavy-lock: resource control unavailable; command refused: ' + str(error), file=sys.stderr)
        if isinstance(error, PermissionError) and os.environ.get('CODEX_SANDBOX'):
            # The Codex sandbox cannot write the lock dir, so every retry is refused the same way.
            print('with-heavy-lock: Codex sandbox: heavy commands cannot run here. '
                  'Tests NOT RUN, do not retry; report them as Unverified.', file=sys.stderr)
        return 69


if __name__ == '__main__':
    raise SystemExit(main())
