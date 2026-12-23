#!/usr/bin/env python3
"""The Chrome relauncher: waits for every Chrome to exit without polling, then becomes Chrome."""
import os
import subprocess
import threading
import time
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from unittest import mock

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "launch-chrome-silent-debugger")


def load():
    loader = SourceFileLoader("launch_chrome", PATH)
    module = module_from_spec(spec_from_loader("launch_chrome", loader))
    exec(loader.source_to_code(loader.get_data(PATH), PATH), module.__dict__)  # no __pycache__ beside the script
    return module


@unittest.skipUnless(os.uname().sysname == "Darwin", "kqueue NOTE_EXIT")
class Launcher(unittest.TestCase):
    def setUp(self):
        self.launcher = load()

    def child(self, seconds):
        proc = subprocess.Popen(["sleep", str(seconds)])
        threading.Thread(target=proc.wait, daemon=True).start()
        return proc.pid

    def test_waits_for_the_last_process(self):
        begun = time.monotonic()
        self.assertTrue(self.launcher.wait_for_exit([self.child(0.1), self.child(0.6)]))
        self.assertGreater(time.monotonic() - begun, 0.5)

    def test_a_pid_that_is_already_gone_does_not_hang(self):
        proc = subprocess.Popen(["true"])
        proc.wait()
        self.assertTrue(self.launcher.wait_for_exit([proc.pid]))

    def test_execs_only_when_pgrep_says_none(self):
        steps = []
        looks = iter([[1], None, [2], []])
        with mock.patch.object(self.launcher, "chrome_pids", lambda: next(looks)), \
             mock.patch.object(self.launcher, "wait_for_exit", lambda pids: steps.append(pids) or pids == [1]), \
             mock.patch.object(self.launcher.time, "sleep", steps.append), \
             mock.patch.object(self.launcher.os, "execv", lambda path, argv: steps.append(argv)):
            self.launcher.main()
        self.assertEqual(steps, [[1], 30, [2], 30, [self.launcher.BINARY, "--silent-debugger-extension-api"]])

    def test_pgrep_answers(self):
        for code, out, pids in ((0, "12\n34\n", [12, 34]), (1, "", []), (3, "", None)):
            done = subprocess.CompletedProcess([], code, out, "")
            with mock.patch.object(self.launcher.subprocess, "run", return_value=done):
                self.assertEqual(self.launcher.chrome_pids(), pids)


if __name__ == "__main__":
    unittest.main()
