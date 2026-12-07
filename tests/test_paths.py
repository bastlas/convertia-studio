"""Tests des comparaisons de chemins et des options subprocess Windows."""

from __future__ import annotations

import os
import unittest

from convertia_studio import ffmpeg_tools
from convertia_studio.cancellation import Cancelled, CancelToken
from convertia_studio.paths import normalize_path, same_path


class TestPaths(unittest.TestCase):
    def test_same_path(self):
        self.assertTrue(same_path("/tmp/a.png", "/tmp/a.png"))
        self.assertFalse(same_path("/tmp/a.png", "/tmp/b.png"))
        self.assertFalse(same_path(None, "/tmp/a.png"))
        self.assertEqual(normalize_path("a/../b"), normalize_path("b"))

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


if __name__ == "__main__":
    unittest.main()
