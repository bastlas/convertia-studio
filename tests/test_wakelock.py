"""Tests du verrou d'éveil (sans vraiment inhiber la machine)."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from convertia_studio import wakelock


class _Process:
    pid = 4242

    def __init__(self):
        self.waited = False

    def wait(self, timeout=None):
        self.waited = True

    def kill(self):
        pass


class TestWakeLock(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "chemin systemd-inhibit")
    def test_compte_et_inhibition(self):
        lock = wakelock.WakeLock()
        process = _Process()
        with mock.patch("shutil.which",
                        return_value="/usr/bin/systemd-inhibit"), \
                mock.patch("subprocess.Popen",
                           return_value=process) as popen, \
                mock.patch("os.killpg") as killpg:
            lock.acquire()
            lock.acquire()
            self.assertTrue(lock.active)
            self.assertEqual(popen.call_count, 1)
            lock.release()
            self.assertFalse(killpg.called)
            lock.release()
            self.assertFalse(lock.active)
            killpg.assert_called_once_with(process.pid, 15)
            self.assertTrue(process.waited)

    @unittest.skipIf(os.name == "nt", "chemin systemd-inhibit")
    def test_sans_inhibiteur(self):
        lock = wakelock.WakeLock()
        with mock.patch("shutil.which", return_value=None), \
                mock.patch("subprocess.Popen") as popen:
            lock.acquire()
            lock.release()
        self.assertFalse(popen.called)

    def test_decorateur(self):
        fake = mock.Mock()
        with mock.patch.object(wakelock, "_wake", fake):
            @wakelock.keep_awake
            def action(value):
                return value * 2

            self.assertEqual(action(3), 6)
        fake.acquire.assert_called_once()
        fake.release.assert_called_once()


if __name__ == "__main__":
    unittest.main()
