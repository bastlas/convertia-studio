"""Empêche la mise en veille de la machine pendant une conversion.

Le verrou est partagé par tous les moteurs et compte les conversions actives :
le premier démarre l'inhibition, le dernier la relâche.  Linux utilise
``systemd-inhibit`` (idle + sleep), macOS ``caffeinate`` et Windows
``SetThreadExecutionState``.
"""

from __future__ import annotations

import atexit
import functools
import os
import shutil
import signal
import subprocess
import sys
import threading


class WakeLock:
    """Verrou d'éveil réentrant, partagé entre les fils de conversion."""

    def __init__(self):
        self._lock = threading.Lock()
        self._count = 0
        self._process = None
        self._thread = None
        self._stop_event = None

    @property
    def active(self):
        with self._lock:
            return self._count > 0

    def acquire(self):
        with self._lock:
            self._count += 1
            if self._count == 1:
                self._start()

    def release(self):
        with self._lock:
            if self._count == 0:
                return
            self._count -= 1
            if self._count == 0:
                self._reset()

    def _start(self):
        if os.name == "nt":
            self._start_windows()
        elif sys.platform == "darwin":
            binary = shutil.which("caffeinate")
            if binary:
                self._spawn([binary, "-dimsu"])
        else:
            binary = shutil.which("systemd-inhibit")
            if binary:
                self._spawn([
                    binary, "--what=idle:sleep",
                    "--who=Convertia Studio",
                    "--why=Conversion en cours",
                    "--mode=block", "sleep", "infinity",
                ])

    def _spawn(self, command):
        try:
            self._process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)
        except OSError:
            self._process = None

    def _reset(self):
        process, self._process = self._process, None
        if process is not None:
            try:
                if os.name != "nt":
                    os.killpg(process.pid, signal.SIGTERM)
                else:
                    process.terminate()
            except (OSError, ProcessLookupError):
                pass
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                try:
                    process.kill()
                except OSError:
                    pass
        if self._thread is not None:
            event, thread = self._stop_event, self._thread
            self._stop_event = self._thread = None
            event.set()
            thread.join(timeout=2)

    def _start_windows(self):
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._windows_loop,
                                        daemon=True)
        self._thread.start()

    def _windows_loop(self):
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            continuous = 0x80000000
            system_required = 0x00000001
            kernel32.SetThreadExecutionState(continuous | system_required)
            self._stop_event.wait()
            kernel32.SetThreadExecutionState(continuous)
        except Exception:  # noqa: BLE001 - API Windows indisponible
            pass


_wake = WakeLock()


def keep_awake(function):
    """Décorateur : maintient la machine éveillée pendant l'appel."""

    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        _wake.acquire()
        try:
            return function(*args, **kwargs)
        finally:
            _wake.release()

    return wrapper


@atexit.register
def _cleanup():
    if _wake is not None:
        while _wake.active:
            _wake.release()
