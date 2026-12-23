"""The kernel process table must say exactly what `ps` says, or step aside for it."""
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

import heavy_resources
import process_table


def ps_table():
    with mock.patch.object(process_table, 'read', return_value=None):
        return heavy_resources.processes()


@unittest.skipUnless(sys.platform == 'darwin', 'the kernel table is read on macOS only')
class KernelTable(unittest.TestCase):
    def test_every_process_matches_ps(self):
        kernel, listed = heavy_resources.processes(), ps_table()
        shared = [pid for pid in listed if pid in kernel]
        self.assertGreater(len(shared), 0.8 * len(listed))
        differ = [pid for pid in shared if (kernel[pid].identity, kernel[pid].ppid, kernel[pid].pgid)
                  != (listed[pid].identity, listed[pid].ppid, listed[pid].pgid)]
        # A process can be reparented, or its pid reused, between the two reads; never many of them.
        self.assertLessEqual(len(differ), 3, differ)

    def test_the_identity_is_byte_identical_to_the_one_older_runners_stored(self):
        me = os.getpid()
        self.assertEqual(heavy_resources.processes()[me].identity, ps_table()[me].identity)

    def test_a_job_reads_the_same_memory_as_ps(self):
        child = subprocess.Popen([sys.executable, '-c', 'import time; held = b"x" * 80_000_000; '
                                  'print(1, flush=True); time.sleep(60)'], stdout=subprocess.PIPE)
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        child.stdout.readline()
        kernel, listed = heavy_resources.processes()[child.pid].rss_mb, ps_table()[child.pid].rss_mb
        self.assertGreater(kernel, 70)
        self.assertAlmostEqual(kernel, listed, delta=5)

    def test_another_users_process_is_still_measured(self):
        self.assertGreater(heavy_resources.processes()[1].rss_mb, 0)  # launchd, root

    def test_an_exited_process_is_a_zombie_until_reaped_then_gone(self):
        child = subprocess.Popen(['/usr/bin/true'])
        deadline = time.monotonic() + 10
        while (state := heavy_resources.processes()[child.pid].state) != 'Z' and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(state, 'Z')
        child.wait()
        self.assertNotIn(child.pid, heavy_resources.processes())

    def test_no_process_is_started(self):
        with mock.patch.object(subprocess, 'Popen', side_effect=AssertionError('started a process')):
            self.assertIn(os.getpid(), heavy_resources.processes())

    def test_an_unreadable_or_unfamiliar_record_falls_back_to_ps(self):
        for records in (b'', b'\0' * 100, b'\0' * process_table._RECORD_BYTES):
            with self.subTest(size=len(records)), \
                    mock.patch.object(process_table, '_records', return_value=records):
                self.assertIsNone(process_table.read())
                self.assertIn(os.getpid(), heavy_resources.processes())


if __name__ == '__main__':
    unittest.main()
