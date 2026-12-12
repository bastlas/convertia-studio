"""Tests du contrôle d'espace disque."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from PIL import Image

from convertia_studio import space
from convertia_studio.image import engine


class TestSpace(unittest.TestCase):
    def test_espace_suffisant(self):
        usage = mock.Mock(free=200 * 1024 * 1024)
        with mock.patch("shutil.disk_usage", return_value=usage):
            space.ensure_space(".", 1 * 1024 * 1024)

    def test_espace_insuffisant(self):
        usage = mock.Mock(free=2 * 1024 * 1024)
        with mock.patch("shutil.disk_usage", return_value=usage):
            with self.assertRaises(space.SpaceError) as context:
                space.ensure_space(".", 100 * 1024 * 1024)
        self.assertIn("espace disque insuffisant", str(context.exception))

    def test_erreur_systeme_ignoree(self):
        with mock.patch("shutil.disk_usage", side_effect=OSError("inconnu")):
            space.ensure_space(".", 100 * 1024 * 1024)

    def test_nettoyage_temporaires_anciens(self):
        import time

        with tempfile.TemporaryDirectory() as directory:
            old = os.path.join(directory, ".convertia-vieux.mp4")
            recent = os.path.join(directory, ".convertia-recent.mp4")
            with open(old, "wb") as handle:
                handle.write(b"x")
            with open(recent, "wb") as handle:
                handle.write(b"x")
            two_days = time.time() - 2 * 24 * 3600
            os.utime(old, (two_days, two_days))
            removed = space.cleanup_temporary(directory)
            self.assertEqual(removed, 1)
            self.assertFalse(os.path.exists(old))
            self.assertTrue(os.path.exists(recent))

    def test_human_size(self):
        self.assertEqual(space.human_size(512), "512 o")
        self.assertEqual(space.human_size(1024 * 1024), "1,0 Mio")

    def test_image_refuse_disque_plein(self):
        with tempfile.TemporaryDirectory() as directory:
            source = os.path.join(directory, "source.png")
            destination = os.path.join(directory, "sortie.webp")
            Image.new("RGB", (80, 40), (20, 60, 120)).save(source)
            usage = mock.Mock(free=1024 * 1024)
            with mock.patch("shutil.disk_usage", return_value=usage):
                with self.assertRaises(engine.ImageError):
                    engine.convert(source, destination, "webp",
                                   engine.ImageSettings())
            self.assertFalse(os.path.exists(destination))


if __name__ == "__main__":
    unittest.main()
