"""The macOS process table read straight from the kernel: one sysctl call, no `ps`.

Every queued waiter and running supervisor needs this table on each check. Starting `ps` for it cost
271 process starts in 60 s with 26 jobs waiting (2026-12-23). `read()` returns None wherever
the table cannot be read or does not describe this very process, and the caller falls back to `ps`.
"""
import ctypes
import errno
import os
import struct
import subprocess
import sys
import time

_KERN_PROC_ALL = (1, 14, 0)  # CTL_KERN, KERN_PROC, KERN_PROC_ALL
_RECORD_BYTES = 648  # struct kinfo_proc, LP64
_START_SECONDS, _STATE, _PID, _PPID_PGID = 0, 36, 40, 560
_STATES = {1: 'I', 2: 'R', 3: 'S', 4: 'T', 5: 'Z'}
_LSTART_WIDTH = 28  # `ps -o lstart=` pads its last column; identities already on disk include the padding.
_PROC_PIDTASKINFO, _TASKINFO_BYTES, _RESIDENT_BYTES = 4, 96, 8
_OLDEST_START_SECONDS = 366 * 86400  # This process cannot have started in the future, or over a year ago.
_library = None


def _libc():
    global _library
    if _library is None:
        _library = ctypes.CDLL('/usr/lib/libSystem.B.dylib', use_errno=True)
    return _library


def _resident_mb(pid):
    """Resident memory, asked only for a process whose memory is summed; 0 once it has exited."""
    info = ctypes.create_string_buffer(_TASKINFO_BYTES)
    size = _libc().proc_pidinfo(pid, _PROC_PIDTASKINFO, ctypes.c_uint64(0), info, _TASKINFO_BYTES)
    if size == _TASKINFO_BYTES:
        return struct.unpack_from('Q', info, _RESIDENT_BYTES)[0] / 1048576
    if ctypes.get_errno() != errno.EPERM:
        return 0.0
    try:  # Another user's process: only the setuid `ps` may read it.
        result = subprocess.run(['ps', '-o', 'rss=', '-p', str(pid)], text=True, capture_output=True, timeout=5)
        return int(result.stdout or 0) / 1024
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0.0


class KernelProcess:
    """The fields of `heavy_resources.Process`, with `rss_mb` read on first use."""
    __slots__ = ('pid', 'ppid', 'pgid', 'identity', 'state', '_rss_mb')

    def __init__(self, pid, ppid, pgid, identity, state):
        self.pid, self.ppid, self.pgid, self.identity, self.state = pid, ppid, pgid, identity, state
        self._rss_mb = None

    @property
    def rss_mb(self):
        if self._rss_mb is None:
            self._rss_mb = 0.0 if self.state == 'Z' else _resident_mb(self.pid)
        return self._rss_mb


def _records():
    name = (ctypes.c_int * 3)(*_KERN_PROC_ALL)
    size = ctypes.c_size_t(0)
    for _ in range(3):  # The table can outgrow the room between the two calls.
        if _libc().sysctl(name, 3, None, ctypes.byref(size), None, 0) != 0:
            return b''
        size.value += 128 * _RECORD_BYTES
        room = ctypes.create_string_buffer(size.value)
        if _libc().sysctl(name, 3, room, ctypes.byref(size), None, 0) == 0:
            return room.raw[:size.value]
    return b''


def _parse(records):
    table, started_at = {}, {}
    for at in range(0, len(records), _RECORD_BYTES):
        pid, = struct.unpack_from('i', records, at + _PID)
        if pid <= 0:
            continue  # The kernel itself. To getsid, kill and killpg, 0 means the caller's own group.
        started, = struct.unpack_from('q', records, at + _START_SECONDS)
        ppid, pgid = struct.unpack_from('ii', records, at + _PPID_PGID)
        identity = time.asctime(time.gmtime(started)).ljust(_LSTART_WIDTH)
        table[pid] = KernelProcess(pid, ppid, pgid, identity, _STATES.get(records[at + _STATE], '?'))
        started_at[pid] = started
    return table, started_at


def read():
    """`{pid: KernelProcess}`, or None when `ps` has to answer instead."""
    if sys.platform != 'darwin':
        return None
    try:
        records = _records()
        if not records or len(records) % _RECORD_BYTES:
            return None
        table, started_at = _parse(records)
    except (OSError, AttributeError, ValueError, OverflowError, struct.error):
        return None
    # A kernel that lays the record out differently must never decide which waiter or job is alive.
    me = table.get(os.getpid())
    if not me or me.pgid != os.getpgrp() or me.ppid != os.getppid():
        return None
    return table if 0 <= time.time() - started_at[me.pid] < _OLDEST_START_SECONDS else None
