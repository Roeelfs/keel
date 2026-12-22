#!/usr/bin/env python3
"""Small black-box regressions for the resource-aware heavy-op runner.

Run directly with ``python3 tooling/sandbox/test_resource_budget.py``.  The tests
use only temporary state directories and short-lived children they create.
"""
import json
import os
import pwd
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from resource_test_support import isolated_wrapper


HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
WRAPPER = os.path.join(REPO, "tooling", "sandbox", "with-heavy-lock")


def wait_for(path, timeout=4):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if os.path.exists(path):
            return
        time.sleep(0.02)
    raise AssertionError("timed out waiting for %s" % path)


# Replaces the host memory observer with a scripted sequence, one value per call.
SCRIPTED_FREE_PERCENT = (
    "import json, subprocess\n"
    "def _scripted_free_percent(path=Path(%r)):\n"
    "    state = json.loads(path.read_text())\n"
    "    calls = state['calls']\n"
    "    path.write_text(json.dumps({'values': state['values'], 'calls': calls + 1}))\n"
    "    value = state['values'][min(calls, len(state['values']) - 1)]\n"
    "    if value == 'raise':\n"
    "        raise subprocess.CalledProcessError(1, 'memory observer')\n"
    "    return float(value)\n"
    "heavy_resources.free_percent = _scripted_free_percent\n"
)


# Replaces the host memory observer with a value the test sets. Read-only, so concurrent supervisors
# cannot write back a stale value the way the scripted sequence's call counter can.
FILE_FREE_PERCENT = (
    "heavy_resources.free_percent = lambda path=Path(%r): float(path.read_text())\n"
    "heavy_resources.total_memory_mb = lambda: 16384.0\n"
)


# Replaces the process sampler with one that fails the way `ps` does under load, but only once the
# job holds the slot, so acquisition and the lease publish still see a real table.
SCRIPTED_PROCESSES = (
    "import json, subprocess\n"
    "_real_processes = heavy_resources.processes\n"
    "def _scripted_processes(path=Path(%r), lease=Path(%r), limit=%r):\n"
    "    failures = json.loads(path.read_text())['failures']\n"
    # Fail only during supervision: claim_slot writes a provisional lease at admission, and the
    # supervisor publishes `pgid` once the job's child exists.
    "    published = lease.exists() and 'pgid' in json.loads(lease.read_text() or '{}')\n"
    "    if published and failures < limit:\n"
    "        path.write_text(json.dumps({'failures': failures + 1}))\n"
    "        raise subprocess.TimeoutExpired(['ps'], 5)\n"
    "    return _real_processes()\n"
    "heavy_resources.processes = _scripted_processes\n"
)


def real_node():
    # Version-manager shims (asdf, nvm, volta) resolve the binary from $HOME, and
    # the tests override HOME; ask node for its own path under the ambient env.
    result = subprocess.run(["node", "-e", "process.stdout.write(process.execPath)"],
                            capture_output=True, text=True, timeout=10)
    if result.returncode != 0 or not result.stdout:
        raise unittest.SkipTest("node is unavailable: %s" % result.stderr.strip())
    return result.stdout


class ResourceBudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, ".keel", "heavy.slots")
        os.makedirs(os.path.dirname(self.state))
        with open(os.path.join(self.tmp.name, ".keel", "resource-policy.json"), "w") as handle:
            json.dump({"min_free_percent": 0, "max_load_per_core": 0, "admission_gap_seconds": 0, "protected_apps": []}, handle)
        self.wrapper = isolated_wrapper(self.tmp.name)
        self.children = []

    def tearDown(self):
        # These are exclusively test-owned processes.  Never scan or kill by name.
        for child in self.children:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=5)
            for stream in (child.stdin, child.stdout, child.stderr):
                if stream is not None:
                    stream.close()
        self.tmp.cleanup()

    def env(self, **extra):
        # Tests run inside a queued heavy job; its own limits must not reach the fixture runner.
        result = {name: value for name, value in os.environ.items() if not name.startswith("KEEL_HEAVY_")}
        result.update({
            "HOME": self.tmp.name,
            "KEEL_HEAVY_POLL_SECONDS": "0.05",
            "KEEL_HEAVY_MIN_FREE_PERCENT": "0",
        })
        result.update(extra)
        return result

    def popen(self, args, env=None, **kwargs):
        child = subprocess.Popen([self.wrapper] + args, env=env or self.env(), **kwargs)
        self.children.append(child)
        return child

    def invoke(self, args, env=None, **kwargs):
        return subprocess.run([self.wrapper] + args, env=env or self.env(), **kwargs)

    def status(self, env=None):
        result = self.invoke(["--status"], env=env, capture_output=True, text=True,
                          timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def hold_slot(self):
        # The command body runs only after the wrapper holds the slot, so the
        # marker proves the lock is taken; a fixed sleep races under load.
        started = os.path.join(self.tmp.name, "holder-started")
        holder = self.popen([sys.executable, "-c", (
            "import pathlib,time; pathlib.Path(%r).touch(); time.sleep(5)" % started)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        wait_for(started)
        return holder

    def event_rows(self):
        path = os.path.join(self.state, "events.jsonl")
        wait_for(path)
        with open(path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]

    def test_default_is_one_slot_and_status_is_json(self):
        state = self.status(self.env())
        self.assertEqual(state["slots"], 1)

    def test_real_entrypoint_ignores_home_and_lock_dir_environment(self):
        account_root = pwd.getpwuid(os.getuid()).pw_dir
        state = os.path.join(account_root, ".keel", "heavy.slots")
        result = subprocess.run(
            [WRAPPER, "--status"], env=self.env(HOME=self.tmp.name,
                                                 KEEL_HEAVY_LOCK_DIR=self.tmp.name),
            capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["state_dir"], state)

    def test_one_slot_serializes_competing_commands(self):
        first_started = os.path.join(self.tmp.name, "first-started")
        first_finished = os.path.join(self.tmp.name, "first-finished")
        second_started = os.path.join(self.tmp.name, "second-started")
        first = self.popen([sys.executable, "-c", (
            "import pathlib,time; pathlib.Path(%r).touch(); time.sleep(.35); pathlib.Path(%r).touch()"
            % (first_started, first_finished))], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        wait_for(first_started)
        second = self.popen([sys.executable, "-c", (
            "import pathlib,time; pathlib.Path(%r).touch(); time.sleep(.05)" % second_started)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.12)
        state = self.status()
        self.assertEqual(state["slots"], 1)
        self.assertTrue(state["live"], state)
        self.assertFalse(os.path.exists(second_started),
                         "second command body started before the first body finished")
        self.assertEqual(first.wait(timeout=5), 0)
        self.assertEqual(second.wait(timeout=5), 0)
        self.assertTrue(os.path.exists(first_finished))
        self.assertTrue(os.path.exists(second_started))

    def test_forged_marker_cannot_bypass_a_held_slot(self):
        holder = self.hold_slot()
        env = self.env(KEEL_HEAVY_WAIT_MAX="0.10", KEEL_CI_DEFER_BUDGET="0",
                       KEEL_HEAVY_LOCK_HELD="1")
        attempt = self.invoke(["true"], env=env, capture_output=True, text=True, timeout=5)
        self.assertEqual(attempt.returncode, 75, attempt.stderr)
        self.assertNotEqual(self.invoke(["--check-lease"], env=env).returncode, 0,
                            "an ambient marker is not a verified nested lease")
        holder.terminate()
        holder.wait(timeout=5)

    def test_verified_nested_wrapper_succeeds(self):
        result = self.invoke([self.wrapper, "true"], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        lease = self.invoke([self.wrapper, "--check-lease"], capture_output=True, text=True,
                            timeout=5)
        self.assertEqual(lease.returncode, 0, lease.stderr)

    def test_zero_wait_is_not_an_infinite_queue_after_ci_budget_is_spent(self):
        holder = self.hold_slot()
        env = self.env(KEEL_HEAVY_WAIT_MAX="0", KEEL_CI_DEFER_BUDGET="0")
        started = time.monotonic()
        result = self.invoke(["true"], env=env, capture_output=True, text=True, timeout=5)
        self.assertLess(time.monotonic() - started, 1.5, "zero is immediate deferral, never infinite")
        self.assertEqual(result.returncode, 75, result.stderr)
        self.assertNotIn("HAND THIS RUN TO CI", result.stderr)
        holder.terminate()
        holder.wait(timeout=5)

    def test_vitest_node_options_and_worker_flags_are_clamped(self):
        with tempfile.TemporaryDirectory(dir=self.tmp.name) as work:
            fake_vitest = os.path.join(work, "vitest.mjs")
            output = os.path.join(work, "args.json")
            with open(fake_vitest, "w", encoding="utf-8") as handle:
                handle.write(
                    "import { writeFileSync } from 'node:fs';\n"
                    "writeFileSync(process.env.OUT, JSON.stringify({argv: process.argv.slice(2), node: process.env.NODE_OPTIONS || ''}));\n"
                )
            env = self.env(OUT=output, NODE_OPTIONS="--trace-warnings")
            result = self.invoke([real_node(), fake_vitest, "--maxWorkers=99", "--pool=threads"],
                              env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            wait_for(output)
            with open(output, encoding="utf-8") as handle:
                observed = json.load(handle)
            self.assertIn("--maxWorkers=2", observed["argv"])
            self.assertIn("--pool=forks", observed["argv"])
            self.assertNotIn("--maxWorkers=99", observed["argv"])
            self.assertNotIn("--pool=threads", observed["argv"])
            self.assertRegex(observed["node"], r"--require[ =].*heavy_node\.cjs")

    def test_aggregate_memory_limit_kills_only_owned_group_and_logs_reason(self):
        pids = os.path.join(self.tmp.name, "owned-pids.json")
        ready = os.path.join(self.tmp.name, "ready")
        os.mkdir(ready)
        child_code = (
            "import os,pathlib,time; blob=bytearray(20*1024*1024); "
            "pathlib.Path(os.environ['READY'], str(os.getpid())).touch(); time.sleep(3)"
        )
        parent_code = (
            "import json,os,subprocess,sys,time; "
            "children=[subprocess.Popen([sys.executable,'-c',%r]) for _ in range(2)]; "
            "open(os.environ['PIDS'],'w').write(json.dumps([p.pid for p in children])); time.sleep(3)"
        ) % child_code
        unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3)"])
        self.children.append(unrelated)
        env = self.env(KEEL_HEAVY_MAX_RSS_MB="40", PIDS=pids, READY=ready)
        owned = self.popen([sys.executable, "-c", parent_code], env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        wait_for(pids)
        with open(pids, encoding="utf-8") as handle:
            member_pids = json.load(handle)
        for pid in member_pids:
            wait_for(os.path.join(ready, str(pid)))
        sample = subprocess.run(["ps", "-o", "rss=", "-p", ",".join(map(str, member_pids))],
                                capture_output=True, text=True)
        rss = [int(value) / 1024 for value in sample.stdout.split()]
        if len(rss) == len(member_pids):  # Members may already be stopped; the event below is the proof.
            self.assertLess(max(rss), 40, rss)
            self.assertGreater(sum(rss), 40, rss)
        self.assertNotEqual(owned.wait(timeout=12), 0, "aggregate budget must terminate the owned job")
        self.assertIsNone(unrelated.poll(), "resource enforcement must not kill unrelated sessions")
        rows = self.event_rows()
        terminal = [row for row in rows if row.get("reason") == "resource_limit"]
        self.assertTrue(terminal, rows)
        self.assertTrue(terminal[-1].get("job_id"), terminal[-1])
        self.assertGreater(terminal[-1].get("peak_rss_mb", 0), 40, terminal[-1])

    def test_killed_supervisor_keeps_slot_occupied_until_its_group_exits(self):
        started = os.path.join(self.tmp.name, "group-started")
        finished = os.path.join(self.tmp.name, "group-finished")
        command = [sys.executable, "-c", (
            "import pathlib,subprocess,sys,time; subprocess.Popen([sys.executable, '-c', %r]); "
            "pathlib.Path(%r).touch(); time.sleep(.15)"
            % ("import pathlib,time; time.sleep(.8); pathlib.Path(%r).touch()" % finished, started))]
        supervisor = self.popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        wait_for(started)
        supervisor.kill()  # Kill only the test-owned wrapper supervisor, not its group.
        supervisor.wait(timeout=5)
        self.assertTrue(self.status()["live"], "a surviving group still occupies the slot")
        deferred = self.invoke(["true"], env=self.env(KEEL_HEAVY_WAIT_MAX="0.1"),
                               capture_output=True, text=True, timeout=5)
        self.assertEqual(deferred.returncode, 75, deferred.stderr)
        wait_for(finished, timeout=3)
        acquired = self.invoke(["true"], capture_output=True, text=True, timeout=5)
        self.assertEqual(acquired.returncode, 0, acquired.stderr)

    def test_daemon_that_leaves_the_group_does_not_keep_the_slot(self):
        daemon_pid = os.path.join(self.tmp.name, "daemon-pid")
        # fork keeps every inherited descriptor, as a Go daemon (limactl) does.
        command = [sys.executable, "-c", (
            "import os,pathlib,time\n"
            "if os.fork() == 0:\n"
            "    os.setsid()\n"
            "    null = os.open(os.devnull, os.O_RDWR)\n"
            "    for fd in (0, 1, 2): os.dup2(null, fd)\n"
            "    pathlib.Path(%r).write_text(str(os.getpid()))\n"
            "    time.sleep(10)\n"
            "    os._exit(0)\n"
            "while not os.path.exists(%r): time.sleep(.02)\n" % (daemon_pid, daemon_pid))]
        try:
            result = self.invoke(command, capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            state = self.status()
            self.assertIsNone(state["lease"], state)
            self.assertFalse(state["live"], "a detached daemon must not keep the slot held")
            acquired = self.invoke(["true"], env=self.env(KEEL_HEAVY_WAIT_MAX="0"),
                                   capture_output=True, text=True, timeout=5)
            self.assertEqual(acquired.returncode, 0, acquired.stderr)
        finally:
            wait_for(daemon_pid)
            with open(daemon_pid, encoding="utf-8") as handle:
                os.kill(int(handle.read()), 9)  # The test-owned daemon only.

    def write_policy(self, **values):
        with open(os.path.join(self.tmp.name, ".keel", "resource-policy.json"), "w") as handle:
            json.dump({"min_free_percent": 0, "max_load_per_core": 0, "admission_gap_seconds": 0, "protected_apps": [], **values}, handle)

    def tickets(self):
        queue = os.path.join(self.state, "queue")
        return sorted(n for n in os.listdir(queue) if n.endswith(".json")) if os.path.isdir(queue) else []

    def hold_until_released(self):
        started = os.path.join(self.tmp.name, "gated-started")
        release = os.path.join(self.tmp.name, "release")
        holder = self.popen([sys.executable, "-c", (
            "import os,pathlib,time\npathlib.Path(%r).touch()\n"
            "while not os.path.exists(%r): time.sleep(.02)" % (started, release))],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        wait_for(started)
        return holder, release

    def waiter(self, args, **extra):
        # The first stderr line is QUEUED (or DEFERRED): reading it proves the ticket exists.
        return self.popen(args, env=self.env(**extra), stdout=subprocess.DEVNULL,
                          stderr=subprocess.PIPE, text=True)

    def release(self, holder, release):
        open(release, "w").close()
        self.assertEqual(holder.wait(timeout=5), 0)

    def test_staggered_waiters_acquire_in_enqueue_order(self):
        holder, release = self.hold_until_released()
        order = os.path.join(self.tmp.name, "order")
        waiters = []
        for position, label in enumerate(("first", "second", "third"), start=1):
            body = "open(%r, 'a').write(%r)" % (order, label + "\n")
            waiter = self.waiter([sys.executable, "-c", body], KEEL_HEAVY_WAIT_MAX="30")
            line = waiter.stderr.readline()
            self.assertIn("QUEUED at position %d;" % position, line)
            self.assertIn("slot held by " + os.path.basename(sys.executable), line)
            waiters.append(waiter)
        self.assertEqual(len(self.tickets()), 3)
        self.release(holder, release)
        for waiter in waiters:
            self.assertEqual(waiter.wait(timeout=15), 0)
        with open(order, encoding="utf-8") as handle:
            self.assertEqual(handle.read().split(), ["first", "second", "third"])
        self.assertEqual(self.tickets(), [])

    def test_an_urgent_waiter_jumps_the_normal_queue_and_equal_jobs_keep_arrival_order(self):
        holder, release = self.hold_until_released()
        order = os.path.join(self.tmp.name, "order")
        waiters = []
        for label, priority, position in (("normal-1", "normal", 1), ("normal-2", "", 2),
                                          ("urgent-1", "urgent", 1), ("urgent-2", "urgent", 2)):
            body = "open(%r, 'a').write(%r)" % (order, label + "\n")
            waiter = self.waiter([sys.executable, "-c", body], KEEL_HEAVY_WAIT_MAX="30",
                                 KEEL_HEAVY_PRIORITY=priority)
            line = waiter.stderr.readline()
            self.assertIn("at position %d;" % position, line)
            self.assertEqual("(urgent)" in line, priority == "urgent", line)
            waiters.append(waiter)
        self.release(holder, release)
        for waiter in waiters:
            self.assertEqual(waiter.wait(timeout=20), 0)
        with open(order, encoding="utf-8") as handle:
            self.assertEqual(handle.read().split(), ["urgent-1", "urgent-2", "normal-1", "normal-2"])

    def test_sigkilled_waiter_ticket_is_pruned_and_blocks_nobody(self):
        holder, release = self.hold_until_released()
        killed = self.waiter(["true"], KEEL_HEAVY_WAIT_MAX="30")
        self.assertIn("QUEUED at position 1;", killed.stderr.readline())
        stale = self.tickets()
        self.assertEqual(len(stale), 1)
        killed.kill()  # SIGKILL runs no cleanup, so the ticket stays behind.
        killed.wait(timeout=5)
        self.assertEqual(self.tickets(), stale)
        waiter = self.waiter(["true"], KEEL_HEAVY_WAIT_MAX="30")
        self.assertIn("QUEUED at position 1;", waiter.stderr.readline(),
                      "a dead waiter's ticket must not hold a place in the queue")
        self.assertNotIn(stale[0], self.tickets())
        self.release(holder, release)
        self.assertEqual(waiter.wait(timeout=10), 0)
        self.assertEqual(self.tickets(), [])

    def test_signalled_waiter_removes_its_own_ticket(self):
        holder, release = self.hold_until_released()
        waiter = self.waiter(["true"], KEEL_HEAVY_WAIT_MAX="30")
        self.assertIn("QUEUED", waiter.stderr.readline())
        self.assertEqual(len(self.tickets()), 1)
        waiter.terminate()
        self.assertEqual(waiter.wait(timeout=5), 128 + signal.SIGTERM)
        self.assertEqual(self.tickets(), [])
        self.assertTrue(any(row.get("event") == "interrupted" for row in self.event_rows()))
        self.release(holder, release)

    def test_wait_max_environment_raises_and_lowers_the_policy_wait(self):
        self.assertEqual(self.status(self.env(KEEL_HEAVY_WAIT_MAX="1"))["wait_seconds"], 1)
        self.assertEqual(self.status(self.env(KEEL_HEAVY_WAIT_MAX="900"))["wait_seconds"], 900)
        self.write_policy(wait_seconds=0.1)
        holder, release = self.hold_until_released()
        waiter = self.waiter(["true"], KEEL_HEAVY_WAIT_MAX="30")
        self.assertIn("QUEUED", waiter.stderr.readline())
        time.sleep(0.5)  # Well past the 0.1s policy wait.
        self.release(holder, release)
        self.assertEqual(waiter.wait(timeout=10), 0, "a raised wait must outlast the policy wait")

    def test_worker_policy_accepts_one_to_eight_and_environment_cannot_raise_it(self):
        self.write_policy(max_workers=2)
        self.assertEqual(self.status(self.env(KEEL_HEAVY_MAX_WORKERS="8"))["max_workers"], 2)
        self.write_policy(max_workers=8)
        self.assertEqual(self.status()["max_workers"], 8)
        for rejected in (0, 9):
            self.write_policy(max_workers=rejected)
            result = self.invoke(["--status"], capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 69, result.stderr)
            self.assertIn("max_workers must be between 1 and 8", result.stderr)

    def test_node_worker_clamp_is_eight_and_the_runner_passes_the_policy_value(self):
        with tempfile.TemporaryDirectory(dir=self.tmp.name) as work:
            fake_vitest = os.path.join(work, "vitest.mjs")
            output = os.path.join(work, "args.json")
            with open(fake_vitest, "w", encoding="utf-8") as handle:
                handle.write("import { writeFileSync } from 'node:fs';\n"
                             "writeFileSync(process.env.OUT, JSON.stringify(process.argv.slice(2)));\n")
            def observed(argv, **extra):
                result = subprocess.run(argv, env=self.env(OUT=output, **extra),
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                with open(output, encoding="utf-8") as handle:
                    return json.load(handle)
            preload = "--require=" + os.path.join(HERE, "heavy_node.cjs")
            node = real_node()
            self.assertIn("--maxWorkers=8", observed([node, preload, fake_vitest], KEEL_HEAVY_MAX_WORKERS="12"))
            self.assertIn("--maxWorkers=5", observed([node, preload, fake_vitest], KEEL_HEAVY_MAX_WORKERS="5"))
            self.write_policy(max_workers=2)
            self.assertIn("--maxWorkers=2", observed([self.wrapper, node, fake_vitest], KEEL_HEAVY_MAX_WORKERS="8"))

    def test_node_preload_reads_the_policy_when_turbo_strips_keel_variables(self):
        # Turbo's strict environment keeps NODE_OPTIONS but drops every KEEL_* variable.
        with tempfile.TemporaryDirectory(dir=self.tmp.name) as work:
            fake_vitest = os.path.join(work, "vitest.mjs")
            output = os.path.join(work, "args.json")
            with open(fake_vitest, "w", encoding="utf-8") as handle:
                handle.write("import { writeFileSync } from 'node:fs';\n"
                             "writeFileSync(process.env.OUT, JSON.stringify(process.argv.slice(2)));\n")
            node = real_node()
            preload = "--require=" + os.path.join(HERE, "heavy_node.cjs")
            stripped = {"PATH": os.environ.get("PATH", ""), "OUT": output,
                        "KEEL_HEAVY_NODE_ACCOUNT_HOME": self.tmp.name}
            def workers(argv, env):
                result = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                with open(output, encoding="utf-8") as handle:
                    return [arg for arg in json.load(handle) if arg.startswith("--maxWorkers=")]
            direct = [node, preload, fake_vitest]
            self.write_policy(max_workers=5)
            self.assertEqual(workers(direct, stripped), ["--maxWorkers=2"], "no held slot keeps the default")
            os.makedirs(self.state, exist_ok=True)
            lease = os.path.join(self.state, "lease.1.json")
            open(lease, "w").close()
            self.assertEqual(workers(direct, stripped), ["--maxWorkers=5"])
            self.write_policy(max_workers=12)
            self.assertEqual(workers(direct, stripped), ["--maxWorkers=8"])
            with open(os.path.join(self.tmp.name, ".keel", "resource-policy.json"), "w") as handle:
                handle.write("{")
            self.assertEqual(workers(direct, stripped), ["--maxWorkers=2"], "an unreadable policy falls back")
            os.unlink(lease)
            # Through the real runner: its lease is the held slot and `env -u` plays turbo.
            self.write_policy(max_workers=5)
            through_runner = [self.wrapper, "env", "-u", "KEEL_HEAVY_MAX_WORKERS", "-u", "KEEL_HEAVY_LOCK_HELD",
                              node, fake_vitest]
            self.assertEqual(workers(through_runner, self.env(OUT=output, KEEL_HEAVY_NODE_ACCOUNT_HOME=self.tmp.name)),
                             ["--maxWorkers=5"])

    def scripted_pressure(self, values):
        script = os.path.join(self.tmp.name, "free-percent.json")
        with open(script, "w", encoding="utf-8") as handle:
            json.dump({"values": values, "calls": 0}, handle)
        self.wrapper = isolated_wrapper(self.tmp.name, SCRIPTED_FREE_PERCENT % script)
        return script

    def pressure_events(self):
        return [row for row in self.event_rows() if row.get("reason") == "memory_pressure_during_run"]

    def calls(self, script):
        with open(script, encoding="utf-8") as handle:
            return json.load(handle)["calls"]

    def test_policy_rejects_out_of_range_run_pressure_fields(self):
        for values in ({"run_min_free_percent": 101}, {"run_pressure_seconds": 0}):
            self.write_policy(**values)
            result = self.invoke(["--status"], capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 69, (values, result.stderr))
        self.write_policy()
        state = self.status()
        self.assertEqual((state["run_min_free_percent"], state["run_pressure_seconds"]), (10, 15))

    def test_sustained_low_free_memory_stops_the_running_job(self):
        # Admission pressure is off in these tests, so every scripted sample belongs to the run.
        self.write_policy(run_min_free_percent=20, run_pressure_seconds=0.5)
        self.scripted_pressure([5])
        result = self.invoke([sys.executable, "-c", "import time; time.sleep(10)"],
                             capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 137, result.stderr)
        self.assertIn("memory_pressure_during_run", result.stderr)
        stops = self.pressure_events()
        self.assertEqual(len(stops), 1, stops)
        self.assertEqual(stops[0]["exit_code"], 137)

    def test_dip_shorter_than_the_window_does_not_stop_the_job(self):
        self.write_policy(run_min_free_percent=20, run_pressure_seconds=3)
        script = self.scripted_pressure([5, 5, 5, 50])
        result = self.invoke([sys.executable, "-c", "import time; time.sleep(1)"],
                             capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreaterEqual(self.calls(script), 5, "the dip and a recovery were sampled")
        self.assertFalse(self.pressure_events())

    def test_raising_memory_observer_does_not_stop_the_job(self):
        self.write_policy(run_min_free_percent=20, run_pressure_seconds=0.1)
        script = self.scripted_pressure(["raise"])
        result = self.invoke([sys.executable, "-c", "import time; time.sleep(.8)"],
                             capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreaterEqual(self.calls(script), 3, "the failing observer was consulted")
        self.assertFalse(self.pressure_events())

    def test_unexpected_supervisor_error_records_a_completed_event(self):
        self.wrapper = isolated_wrapper(self.tmp.name, (
            "import heavy_runner\n"
            "def _broken_supervise(*_args):\n"
            "    raise ValueError('supervisor fault')\n"
            "heavy_runner.supervise = _broken_supervise\n"))
        result = self.invoke(["true"], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 69, result.stderr)
        errors = [row for row in self.event_rows() if row.get("reason") == "supervisor_error"]
        self.assertEqual(len(errors), 1, errors)
        self.assertEqual(errors[0]["event"], "completed")
        self.assertIn("supervisor fault", errors[0]["error"])

    def scripted_processes(self, limit, setup=""):
        counter = os.path.join(self.tmp.name, "process-samples.json")
        with open(counter, "w", encoding="utf-8") as handle:
            json.dump({"failures": 0}, handle)
        lease = os.path.join(self.state, "lease.1.json")
        self.wrapper = isolated_wrapper(self.tmp.name, SCRIPTED_PROCESSES % (counter, lease, limit) + setup)
        return counter

    def failures(self, counter):
        with open(counter, encoding="utf-8") as handle:
            return json.load(handle)["failures"]

    def test_transient_process_sample_failure_keeps_the_job_running(self):
        counter = self.scripted_processes(3)
        result = self.invoke([sys.executable, "-c", "import time; time.sleep(1)"],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.failures(counter), 3, "the scripted failures were consulted")
        self.assertIn("process sample failed; still supervising", result.stderr)
        rows = self.event_rows()
        self.assertEqual([row for row in rows if row.get("reason") == "supervisor_error"], [], rows)
        completed = [row for row in rows if row.get("event") == "completed"]
        self.assertEqual(completed[-1]["reason"], "exit")
        self.assertEqual(completed[-1]["exit_code"], 0)

    def test_sustained_process_sample_failure_still_refuses_the_job(self):
        self.scripted_processes(10 ** 6, "import heavy_runner\nheavy_runner.SAMPLE_BLIND_SECONDS = 0.3\n")
        result = self.invoke([sys.executable, "-c", "import time; time.sleep(30)"],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 69, result.stderr)
        errors = [row for row in self.event_rows() if row.get("reason") == "supervisor_error"]
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("process sampling failed", errors[0]["error"])

    def test_stopped_head_waiter_does_not_block_the_next_waiter(self):
        holder, release = self.hold_until_released()
        stopped = self.waiter(["true"], KEEL_HEAVY_WAIT_MAX="60")
        self.assertIn("QUEUED at position 1;", stopped.stderr.readline())
        head = self.tickets()
        os.kill(stopped.pid, signal.SIGSTOP)
        try:
            waiter = self.waiter(["true"], KEEL_HEAVY_WAIT_MAX="30")
            self.assertIn("QUEUED", waiter.stderr.readline())
            self.release(holder, release)
            self.assertEqual(waiter.wait(timeout=20), 0, "a stalled head must be skipped")
            self.assertEqual(self.tickets(), head, "a live stalled ticket is skipped, never deleted")
        finally:
            stopped.kill()  # SIGKILL also ends a stopped process.
            stopped.wait(timeout=5)

    def test_prune_removes_only_old_temporary_queue_files(self):
        queue = os.path.join(self.state, "queue")
        os.makedirs(queue)
        old, fresh = os.path.join(queue, "a.tmp.1"), os.path.join(queue, "b.tmp.2")
        for path in (old, fresh):
            open(path, "w").close()
        two_hours_ago = time.time() - 7200
        os.utime(old, (two_hours_ago, two_hours_ago))
        result = self.invoke(["true"], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(fresh))

    def gated_job(self, name, **extra):
        """A job that holds its slot until the test creates its release file."""
        started = os.path.join(self.tmp.name, name + "-started")
        release = os.path.join(self.tmp.name, name + "-release")
        job = self.popen([sys.executable, "-c", (
            "import os,pathlib,time\npathlib.Path(%r).touch()\n"
            "while not os.path.exists(%r): time.sleep(.02)" % (started, release))],
            env=self.env(**extra), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        wait_for(started)
        return job, release

    def test_slots_policy_accepts_one_to_four(self):
        self.write_policy(slots=4)
        self.assertEqual(self.status()["slots"], 4)
        for rejected in (0, 5, 1.5):
            self.write_policy(slots=rejected)
            result = self.invoke(["--status"], capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 69, (rejected, result.stderr))
            self.assertIn("slots must be between 1 and 4", result.stderr)

    def test_two_slots_admit_two_jobs_and_a_third_waits_in_order(self):
        self.write_policy(slots=2)
        first, release_first = self.gated_job("first")
        second, release_second = self.gated_job("second")  # Admitted while the first still runs.
        order = os.path.join(self.tmp.name, "order")
        waiters = []
        for position, label in enumerate(("third", "fourth"), start=1):
            waiter = self.waiter([sys.executable, "-c", "open(%r, 'a').write(%r)" % (order, label + "\n")],
                                 KEEL_HEAVY_WAIT_MAX="30")
            self.assertIn("QUEUED at position %d;" % position, waiter.stderr.readline())
            waiters.append(waiter)
        time.sleep(0.3)
        self.assertFalse(os.path.exists(order), "a third job must wait while both slots are held")
        self.release(first, release_first)
        for waiter in waiters:
            self.assertEqual(waiter.wait(timeout=15), 0)
        with open(order, encoding="utf-8") as handle:
            self.assertEqual(handle.read().split(), ["third", "fourth"])
        self.release(second, release_second)
        started = [row for row in self.event_rows() if row["event"] == "started"]
        self.assertEqual([row["slot"] for row in started[:2]], [1, 2], started)
        self.assertEqual({row["slot"] for row in started[2:]}, {1}, "the freed slot is the one reused")

    def test_status_lists_every_slot_holder(self):
        self.write_policy(slots=2)
        first, release_first = self.gated_job("first")
        second, release_second = self.gated_job("second")
        state = self.status()
        self.assertTrue(state["live"], state)
        self.assertEqual([entry["slot"] for entry in state["leases"]], [1, 2], state)
        for entry in state["leases"]:
            self.assertTrue(entry["live"], entry)
            self.assertEqual(entry["lease"]["executable"], os.path.basename(sys.executable), entry)
        self.assertEqual(state["lease"], state["leases"][0]["lease"], "the first holder keeps the single-slot key")
        self.release(first, release_first)
        state = self.status()
        self.assertEqual([entry["live"] for entry in state["leases"]], [False, True], state)
        self.assertIsNone(state["leases"][0]["lease"], state)
        self.release(second, release_second)
        self.assertFalse(self.status()["live"])

    def free_memory(self, percent):
        path = os.path.join(self.tmp.name, "free-percent")
        if not os.path.exists(path):  # Never rewrite the wrapper while jobs may be starting from it.
            self.wrapper = isolated_wrapper(self.tmp.name, FILE_FREE_PERCENT % path)
        with open(path + ".tmp", "w", encoding="utf-8") as handle:
            handle.write(str(percent))
        os.replace(path + ".tmp", path)  # Atomic: a supervisor never reads a half-written value.

    def test_a_second_job_needs_a_full_job_budget_of_headroom(self):
        # 6144 MiB of a 16384 MiB host is 37.5%: at 50% free a second job would leave 12.5%, under 20%.
        self.write_policy(slots=2, min_free_percent=20, max_rss_mb=6144)
        self.free_memory(50)
        first, release_first = self.gated_job("first")  # Alone, only min_free_percent applies.
        refused = self.invoke(["true"], env=self.env(KEEL_HEAVY_WAIT_MAX="0.3"),
                              capture_output=True, text=True, timeout=10)
        self.assertEqual(refused.returncode, 75, refused.stderr)
        self.assertIn("DEFERRED (memory_pressure)", refused.stderr)
        # The first job has not grown into its budget, so its unreached 6144 MiB is reserved too:
        # 96 - 37.5 (this job) - ~37.4 (the first job's reserve) leaves just over 20% free.
        self.free_memory(70)
        still_refused = self.invoke(["true"], env=self.env(KEEL_HEAVY_WAIT_MAX="0.3"),
                                    capture_output=True, text=True, timeout=10)
        self.assertEqual(still_refused.returncode, 75, still_refused.stderr)
        self.free_memory(96)
        admitted = self.invoke(["true"], capture_output=True, text=True, timeout=10)
        self.assertEqual(admitted.returncode, 0, admitted.stderr)
        self.release(first, release_first)

    def test_run_pressure_stops_only_the_newest_job(self):
        self.write_policy(slots=2, run_min_free_percent=20, run_pressure_seconds=1)
        self.free_memory(50)
        older, release_older = self.gated_job("older")
        newer, _ = self.gated_job("newer")
        self.free_memory(5)
        self.assertEqual(newer.wait(timeout=15), 137, "the most recently started job is stopped")
        self.free_memory(50)  # Stopping the newest relieved the host.
        self.assertIsNone(older.poll(), "an older job must not stop while a newer one runs")
        self.release(older, release_older)
        stops = self.pressure_events()
        self.assertEqual(len(stops), 1, stops)
        started = {row["job_id"]: row["slot"] for row in self.event_rows() if row["event"] == "started"}
        self.assertEqual(started[stops[0]["job_id"]], 2, stops)

    def test_turbo_concurrency_policy_rewrites_the_turbo_flag(self):
        for rejected in (0, 5, 1.5):
            self.write_policy(turbo_concurrency=rejected)
            result = self.invoke(["--status"], capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 69, (rejected, result.stderr))
            self.assertIn("turbo_concurrency must be between 1 and 4", result.stderr)
        with tempfile.TemporaryDirectory(dir=self.tmp.name) as work:
            fake_turbo = os.path.join(work, "turbo")
            output = os.path.join(work, "args.json")
            with open(fake_turbo, "w", encoding="utf-8") as handle:
                handle.write("require('node:fs').writeFileSync(process.env.OUT, JSON.stringify(process.argv.slice(2)));\n")
            node = real_node()
            preload = "--require=" + os.path.join(HERE, "heavy_node.cjs")
            def concurrency(argv, env):
                result = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                with open(output, encoding="utf-8") as handle:
                    return [arg for arg in json.load(handle) if arg.startswith("--concurrency")]
            through_runner = [self.wrapper, node, fake_turbo, "run", "test", "--concurrency=8"]
            self.write_policy()
            self.assertEqual(concurrency(through_runner, self.env(OUT=output)), ["--concurrency=1"],
                             "the default keeps one turbo task")
            self.write_policy(turbo_concurrency=3)
            self.assertEqual(concurrency(through_runner, self.env(OUT=output)), ["--concurrency=3"])
            self.assertEqual(concurrency([node, preload, fake_turbo, "run"],
                                         self.env(OUT=output, KEEL_HEAVY_TURBO_CONCURRENCY="9")),
                             ["--concurrency=4"])
            # Turbo's strict environment drops KEEL_* variables: a held slot falls back to the policy file.
            stripped = {"PATH": os.environ.get("PATH", ""), "OUT": output,
                        "KEEL_HEAVY_NODE_ACCOUNT_HOME": self.tmp.name}
            direct = [node, preload, fake_turbo, "run"]
            self.assertEqual(concurrency(direct, stripped), ["--concurrency=1"], "no held slot keeps one")
            os.makedirs(self.state, exist_ok=True)
            open(os.path.join(self.state, "lease.2.json"), "w").close()
            self.assertEqual(concurrency(direct, stripped), ["--concurrency=3"])

    def test_one_slot_status_lists_its_single_slot(self):
        state = self.status()
        self.assertEqual(state["leases"], [{"slot": 1, "live": False, "lease": None}], state)


if __name__ == "__main__":
    unittest.main(verbosity=2)
