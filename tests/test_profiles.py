"""Tests du stockage des profils de conversion."""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from convertia_studio.profiles import ProfileStore, config_directory


class TestProfiles(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "profiles.json")

    def test_sauvegarde_et_relecture(self):
        store = ProfileStore(self.path)
        store.save("audio", "Podcast", {"format": "mp3", "bitrate": "192k"})
        store.save("video", "Web", {"format": "mp4", "crf": 28})
        self.assertEqual(store.names("audio"), ["Podcast"])
        self.assertEqual(store.get("audio", "Podcast")["format"], "mp3")
        self.assertEqual(store.names("video"), ["Web"])
        self.assertIsNone(store.get("image", "absent"))

        again = ProfileStore(self.path)
        self.assertEqual(again.get("audio", "Podcast")["bitrate"], "192k")
        with open(self.path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["profiles"]["audio"]["Podcast"]["format"], "mp3")

    def test_remplacement_et_suppression(self):
        store = ProfileStore(self.path)
        store.save("image", "Web", {"format": "webp", "quality": 75})
        store.save("image", "Web", {"format": "webp", "quality": 60})
        self.assertEqual(store.get("image", "Web")["quality"], 60)
        self.assertTrue(store.delete("image", "Web"))
        self.assertEqual(store.names("image"), [])
        self.assertFalse(store.delete("image", "Web"))

    def test_donnees_invalides(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{ pas du json")
        store = ProfileStore(self.path)
        self.assertEqual(store.names("audio"), [])

    def test_nom_vide_refuse(self):
        store = ProfileStore(self.path)
        with self.assertRaises(ValueError):
            store.save("audio", "   ", {})

    def test_repertoire_configuration(self):
        old = os.environ.get("CONVERTIA_CONFIG_DIR")
        os.environ["CONVERTIA_CONFIG_DIR"] = self._tmp.name
        try:
            self.assertEqual(config_directory(), __import__("pathlib").Path(
                self._tmp.name))
        finally:
            if old is None:
                os.environ.pop("CONVERTIA_CONFIG_DIR", None)
            else:
                os.environ["CONVERTIA_CONFIG_DIR"] = old


if __name__ == "__main__":
    unittest.main()
