"""Tests du rapport de diagnostic."""

from __future__ import annotations

import os
import tempfile
import unittest

from convertia_studio import APP_NAME, __version__, diagnostic


class TestDiagnostic(unittest.TestCase):
    def test_rapport(self):
        text = diagnostic.report()
        self.assertIn(APP_NAME, text)
        self.assertIn(__version__, text)
        self.assertIn("Système", text)
        self.assertIn("ffmpeg", text)
        for label in ("Qt :", "Pillow :", "numpy :", "pillow-heif :",
                      "rawpy :", "Modules optionnels", "Locale :",
                      "Écran :", "Filtres ffmpeg :"):
            self.assertIn(label, text)

    def test_crash(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "crash.txt")
            try:
                raise RuntimeError("boum")
            except RuntimeError:
                import sys

                exc_type, exc, tb = sys.exc_info()
                result = diagnostic.write_crash(exc_type, exc, tb, path)
            self.assertEqual(result, path)
            with open(path, "r", encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn("RuntimeError: boum", text)
            self.assertIn("=== Exception ===", text)

    def test_ecriture(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "diag.txt")
            result = diagnostic.write_report(path)
            self.assertEqual(result, path)
            self.assertTrue(os.path.isfile(path))
            with open(path, "r", encoding="utf-8") as handle:
                self.assertIn(APP_NAME, handle.read())


if __name__ == "__main__":
    unittest.main()
