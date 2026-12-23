"""Event-driven waiting for the heavy-work queue.

A waiter blocks until something that can change its turn happens: a job releases its slot
(`RELEASE_FILE` is touched after the slot lock closes), or a watched process (the running job's
supervisor, a waiter ahead) exits. A job JOINING the line wakes nobody: it cannot bring a turn closer,
and waking every waiter for it cost one process scan each (2026-12-22, 17 waiters).
While blocked it only refreshes its ticket's heartbeat; no `ps` and no host probe runs.

Conditions that raise no event, such as free memory, are rechecked every `FRONT_RECHECK_POLLS` by the
waiters that could start now, and every `BACK_RECHECK_POLLS` by the rest.
Hosts without kqueue fall back to sleeping one poll interval.
"""
import os
import select
import time

RELEASE_FILE = 'released'
HEARTBEAT_SECONDS = 1.0  # below inventory.fresh_after's 3 s, so a blocked waiter never looks stalled
FRONT_RECHECK_POLLS = 10
BACK_RECHECK_POLLS = 60
HAS_KQUEUE = hasattr(select, 'kqueue')


def announce_release(directory):
    """Wake every waiter. Call only after the slot lock is closed, so the first one up can claim it."""
    try:
        (directory / RELEASE_FILE).touch(mode=0o600)
    except OSError:
        pass  # The supervisor's own exit wakes the waiters a moment later.


def _proc_exit(pid):
    return select.kevent(pid, select.KQ_FILTER_PROC, select.KQ_EV_ADD | select.KQ_EV_ONESHOT, select.KQ_NOTE_EXIT)


def wait_for_exit(pid, seconds):
    """Return as soon as `pid` exits, or after `seconds`. An already-exited pid waits the full time."""
    if not HAS_KQUEUE:
        time.sleep(seconds)
        return
    queue = select.kqueue()
    try:
        events = queue.control([_proc_exit(pid)], 1, seconds)
        if any(e.flags & select.KQ_EV_ERROR for e in events):  # An exited pid is refused as an event, not an OSError.
            time.sleep(seconds)
    except OSError:
        time.sleep(seconds)
    finally:
        queue.close()


class QueueWatch:
    """Events since the previous wait are kept, so a release between a failed claim and the wait is not lost."""

    def __init__(self, directory):
        self.descriptor, self.watched, self.kqueue = None, set(), None
        if not HAS_KQUEUE:
            return
        release = directory / RELEASE_FILE
        release.touch(mode=0o600)
        self.kqueue = select.kqueue()
        try:
            self.descriptor = os.open(release, os.O_RDONLY)
            self.kqueue.control([select.kevent(self.descriptor, select.KQ_FILTER_VNODE,
                                               select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                                               select.KQ_NOTE_WRITE | select.KQ_NOTE_ATTRIB)], 0, 0)
        except OSError:
            self.close()
            raise

    def close(self):
        if self.descriptor is not None:
            os.close(self.descriptor)
            self.descriptor = None
        if self.kqueue is not None:
            self.kqueue.close()
            self.kqueue = None

    def _watch_processes(self, pids):
        """Watch each new pid once. True when one is already gone: its turn may already be free."""
        gone = False
        for pid in {pid for pid in pids if isinstance(pid, int) and pid > 0} - self.watched:
            self.watched.add(pid)
            try:
                self.kqueue.control([_proc_exit(pid)], 0, 0)
            except OSError:
                gone = True
        return gone

    def wait(self, seconds, poll_seconds, pids, heartbeat):
        """Block for an event or `seconds`. Returns True when an event ended the wait."""
        if self.kqueue is None:
            time.sleep(min(seconds, poll_seconds))
            return False
        if self._watch_processes(pids):
            return True
        until = time.monotonic() + seconds
        while True:
            remaining = until - time.monotonic()
            if remaining <= 0:
                return False
            events = self.kqueue.control(None, 16, min(HEARTBEAT_SECONDS, remaining))
            heartbeat()
            if events:
                # A pid can be reused once its watched process is gone; allow it to be watched again.
                self.watched -= {e.ident for e in events if e.filter == select.KQ_FILTER_PROC}
                return True
