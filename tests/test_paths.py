"""Tests des comparaisons de chemins et des options subprocess Windows."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest import mock

from convertia_studio import ffmpeg_tools
from convertia_studio.cancellation import Cancelled, CancelToken
from convertia_studio.paths import normalize_path, same_path


class TestPaths(unittest.TestCase):
    def test_same_path(self):
        self.assertTrue(same_path("/tmp/a.png", "/tmp/a.png"))
        self.assertFalse(same_path("/tmp/a.png", "/tmp/b.png"))
        self.assertFalse(same_path(None, "/tmp/a.png"))
        self.assertEqual(normalize_path("a/../b"), normalize_path("b"))

    def test_liens_symbolique_et_physique(self):
        with tempfile.TemporaryDirectory() as directory:
            real = os.path.join(directory, "reel.wav")
            with open(real, "wb") as handle:
                handle.write(b"source")
            hard = os.path.join(directory, "dur.wav")
            try:
                os.link(real, hard)
            except OSError:
                hard = None
            if hard:
                self.assertTrue(same_path(real, hard))
            link = os.path.join(directory, "lien.wav")
            try:
                os.symlink(real, link)
            except (OSError, NotImplementedError):
                link = None
            if link:
                self.assertTrue(same_path(link, real))
                self.assertEqual(normalize_path(link), normalize_path(real))
                self.assertTrue(same_path(link, os.path.join(directory,
                                                             "reel.wav")))

    def test_run_ffmpeg_annule_avant_lancement(self):
        token = CancelToken()
        token.cancel()
        with self.assertRaises(Cancelled):
            ffmpeg_tools.run_ffmpeg(["ffmpeg", "-version"], cancel=token)

    def test_hidden_window_kwargs(self):
        options = ffmpeg_tools.hidden_window_kwargs()
        if os.name == "nt":
            self.assertIn("creationflags", options)
            self.assertEqual(options["creationflags"],
                             getattr(__import__("subprocess"), "CREATE_NO_WINDOW"))
        else:
            self.assertEqual(options, {})

    @unittest.skipIf(os.name == "nt", "LD_LIBRARY_PATH est propre à Unix")
    def test_environnement_enfant_sans_pyinstaller(self):
        internal = "/opt/convertia/_internal"
        with mock.patch.object(sys, "_MEIPASS", internal, create=True), \
                mock.patch.dict(os.environ,
                                {"LD_LIBRARY_PATH": internal + ":/usr/lib"},
                                clear=False):
            env = ffmpeg_tools._child_environment()
        self.assertEqual(env["LD_LIBRARY_PATH"], "/usr/lib")


if __name__ == "__main__":
    unittest.main()
