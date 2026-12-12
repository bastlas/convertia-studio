"""Tests du traitement par lot (analyse d'un dossier et plan de sortie)."""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from unittest import mock

from PIL import Image

from convertia_studio import batch
from convertia_studio.image import engine as image_engine


def write_image(path, size=(120, 80), color=(40, 120, 220)):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


class TestBatchScan(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name
        write_image(os.path.join(self.root, "photo.jpg"))
        write_image(os.path.join(self.root, "photo.png"))
        write_image(os.path.join(self.root, "sous", "image.png"))
        with open(os.path.join(self.root, "voix.wav"), "wb") as handle:
            handle.write(b"RIFF")
        with open(os.path.join(self.root, "clip.mp4"), "wb") as handle:
            handle.write(b"\x00")
        with open(os.path.join(self.root, "notes.txt"), "w") as handle:
            handle.write("ignoré")
        os.makedirs(os.path.join(self.root, "converti"), exist_ok=True)
        write_image(os.path.join(self.root, "converti", "ancien.jpg"))

    def test_classify(self):
        self.assertEqual(batch.classify("a.jpg"), "image")
        self.assertEqual(batch.classify("a.PNG"), "image")
        self.assertEqual(batch.classify("a.mkv"), "video")
        self.assertEqual(batch.classify("a.wav"), "audio")
        self.assertEqual(batch.classify("a.heic"), "image")
        self.assertEqual(batch.classify("a.dng"), "image")
        self.assertEqual(batch.classify("projet.aup4"), "audio")
        self.assertIsNone(batch.classify("a.txt"))

    def test_scan_non_recursif(self):
        result = batch.scan(self.root, recursive=False)
        self.assertEqual(result.count("image"), 2)
        self.assertEqual(result.count("video"), 1)
        self.assertEqual(result.count("audio"), 1)
        self.assertEqual(result.ignored, 1)
        self.assertGreater(result.size, 0)

    def test_exclure_la_racine_ne_vide_pas_l_analyse(self):
        result = batch.scan(self.root, recursive=True, exclude=[self.root])
        # La racine n'est pas exclue ; converti/ancien.jpg est donc compté.
        self.assertEqual(result.count("image"), 4)
        self.assertEqual(result.count("video"), 1)
        self.assertEqual(result.count("audio"), 1)

    def test_scan_recursif_et_exclusion(self):
        output = os.path.join(self.root, "converti")
        result = batch.scan(self.root, recursive=True, exclude=[output])
        self.assertEqual(result.count("image"), 3)   # sous/image.png inclus
        self.assertEqual(result.count("video"), 1)
        self.assertEqual(result.count("audio"), 1)

    def test_destination_directory(self):
        self.assertTrue(batch.destination_directory(self.root)
                        .endswith(os.path.join("", "converti")))


class TestBatchPlan(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name
        self.output = os.path.join(self.root, "sortie")
        write_image(os.path.join(self.root, "photo.jpg"))
        write_image(os.path.join(self.root, "photo.png"))
        write_image(os.path.join(self.root, "sous", "image.png"))
        self.scan = batch.scan(self.root, recursive=True)
        self.scan_flat = batch.scan(self.root, recursive=False)

    def test_chemins_preserves(self):
        entries = batch.build_entries(
            self.scan, ["image"], {"image": "webp"}, self.root, self.output,
            recursive=True)
        destinations = {os.path.relpath(entry.destination, self.output)
                        for entry in entries}
        self.assertIn("photo.webp", destinations)
        self.assertIn(os.path.join("sous", "image.webp"), destinations)
        self.assertTrue(all(entry.destination.startswith(self.output)
                            for entry in entries))

    def test_collisions_evitees(self):
        entries = batch.build_entries(
            self.scan_flat, ["image"], {"image": "webp"}, self.root,
            self.output, recursive=False)
        names = sorted(os.path.basename(entry.destination) for entry in entries)
        self.assertEqual(names, ["photo-2.webp", "photo.webp"])

    def test_fichier_existant_ignore(self):
        with tempfile.TemporaryDirectory() as root:
            write_image(os.path.join(root, "photo.jpg"))
            output = os.path.join(root, "sortie")
            existing = write_image(os.path.join(output, "photo.webp"))
            os.utime(existing, None)
            scan = batch.scan(root, recursive=False)
            ignored = batch.build_entries(
                scan, ["image"], {"image": "webp"}, root, output,
                skip_existing=True)
            self.assertEqual(ignored, [])
            entries = batch.build_entries(
                scan, ["image"], {"image": "webp"}, root, output)
            self.assertTrue(entries)
            self.assertNotEqual(entries[0].destination, existing)
            self.assertTrue(entries[0].destination.endswith("photo-2.webp"))

    def test_fichier_existant_remplace(self):
        with tempfile.TemporaryDirectory() as root:
            write_image(os.path.join(root, "photo.jpg"))
            output = os.path.join(root, "sortie")
            existing = write_image(os.path.join(output, "photo.webp"))
            scan = batch.scan(root, recursive=False)
            entries = batch.build_entries(
                scan, ["image"], {"image": "webp"}, root, output,
                replace_existing=True)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0].destination, existing)

    def test_fichier_existant_non_ecrase(self):
        os.makedirs(self.output, exist_ok=True)
        existing = os.path.join(self.output, "photo.webp")
        with open(existing, "wb") as handle:
            handle.write(b"deja la")
        entries = batch.build_entries(
            self.scan_flat, ["image"], {"image": "webp"}, self.root,
            self.output, recursive=False)
        destinations = [entry.destination for entry in entries]
        self.assertNotIn(existing, destinations)
        self.assertTrue(all(destination != existing
                            for destination in destinations))

    def test_conversion_image_reelle(self):
        entries = batch.build_entries(
            self.scan_flat, ["image"], {"image": "jpeg"}, self.root,
            self.output, recursive=False)
        entry = entries[0]
        result = batch.convert_entry(
            entry, image_engine.ImageSettings(quality=70))
        self.assertTrue(os.path.isfile(entry.destination))
        self.assertEqual(result["size"], os.path.getsize(entry.destination))
        self.assertTrue(entry.destination.endswith(".jpg"))

    def test_collisions_insensibles_a_la_casse(self):
        with tempfile.TemporaryDirectory() as root:
            write_image(os.path.join(root, "Photo.jpg"))
            write_image(os.path.join(root, "photo.png"))
            scan = batch.scan(root, recursive=False)
            with mock.patch("convertia_studio.batch.normalize_path",
                            side_effect=lambda path: os.path.abspath(path).lower()):
                entries = batch.build_entries(
                    scan, ["image"], {"image": "webp"}, root,
                    os.path.join(root, "sortie"), recursive=False)
            names = sorted(os.path.basename(entry.destination).lower()
                           for entry in entries)
            self.assertEqual(names, ["photo-2.webp", "photo.webp"])

    def test_entree_annulee(self):
        from convertia_studio.cancellation import Cancelled, CancelToken

        entries = batch.build_entries(
            self.scan_flat, ["image"], {"image": "webp"}, self.root,
            self.output, recursive=False)
        token = CancelToken()
        token.cancel()
        with self.assertRaises(Cancelled):
            batch.convert_entry(entry=entries[0],
                                settings=image_engine.ImageSettings(),
                                cancel=token)
        self.assertFalse(os.path.exists(entries[0].destination))

    def _execution_entries(self, names=("a", "b")):
        return [batch.BatchEntry(kind="image", source=name,
                                 destination=name + ".webp",
                                 format_key="webp")
                for name in names]

    def test_execution_parallele(self):
        entries = self._execution_entries(("a", "b"))
        barrier = threading.Barrier(2)

        def fake(entry, settings, progress=None, cancel=None,
                 image_cache=False):
            barrier.wait(timeout=5)
            return {"size": 1}

        with mock.patch.object(batch, "convert_entry", side_effect=fake):
            report = batch.run_entries(entries, {}, concurrency=2)
        self.assertEqual(report.converted, 2)
        self.assertEqual(report.failed, 0)
        self.assertEqual(report.remaining, 0)
        self.assertFalse(report.cancelled)

    def test_echec_isole(self):
        entries = self._execution_entries(("ok", "bad"))

        def fake(entry, settings, progress=None, cancel=None,
                 image_cache=False):
            if entry.name == "bad":
                raise ValueError("échec simulé")
            return {"size": 1}

        failures = []
        with mock.patch.object(batch, "convert_entry", side_effect=fake):
            report = batch.run_entries(
                entries, {}, concurrency=2,
                on_failed=lambda index, message: failures.append(message))
        self.assertEqual(report.converted, 1)
        self.assertEqual(report.failed, 1)
        self.assertEqual(report.remaining, 0)
        self.assertIn("échec simulé", failures[0])

    def test_cache_images_du_lot(self):
        source = write_image(os.path.join(self.root, "cache.png"))
        entries = [
            batch.BatchEntry(kind="image", source=source,
                             destination=os.path.join(self.output, "a.jpg"),
                             format_key="jpeg"),
            batch.BatchEntry(kind="image", source=source,
                             destination=os.path.join(self.output, "b.jpg"),
                             format_key="jpeg"),
        ]
        image_engine.clear_cache()
        self.addCleanup(image_engine.clear_cache)
        with mock.patch.object(image_engine, "_load_uncached",
                               wraps=image_engine._load_uncached) as spy:
            report = batch.run_entries(
                entries,
                {"image": image_engine.ImageSettings(quality=70)},
                concurrency=1, image_cache=True)
        self.assertEqual(report.converted, 2)
        self.assertEqual(spy.call_count, 1)
        self.assertTrue(os.path.isfile(entries[0].destination))
        self.assertTrue(os.path.isfile(entries[1].destination))

    def test_annulation_du_lot(self):
        from convertia_studio.cancellation import CancelToken

        entries = self._execution_entries(("a", "b", "c"))
        token = CancelToken()
        token.cancel()

        def fake(entry, settings, progress=None, cancel=None,
                 image_cache=False):
            raise AssertionError("aucune conversion ne doit démarrer")

        with mock.patch.object(batch, "convert_entry", side_effect=fake):
            report = batch.run_entries(entries, {}, concurrency=2,
                                       cancel=token)
        self.assertEqual(report.converted, 0)
        self.assertEqual(report.failed, 0)
        self.assertEqual(report.remaining, 3)
        self.assertTrue(report.cancelled)

    def test_format_extension(self):
        self.assertEqual(batch.format_extension("image", "webp"), ".webp")
        self.assertEqual(batch.format_extension("video", "webm"), ".webm")
        self.assertEqual(batch.format_extension("audio", "mp3"), ".mp3")


if __name__ == "__main__":
    unittest.main()
