"""Tests de la vérification des mises à jour."""

from __future__ import annotations

import json
import unittest
from unittest import mock

from convertia_studio import update


class _Response:
    def __init__(self, payload):
        self._payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self._payload


class TestUpdate(unittest.TestCase):
    def test_comparaison_versions(self):
        self.assertTrue(update.is_newer("v2.13.0", "2.12.0"))
        self.assertFalse(update.is_newer("v2.12.0", "2.12.0"))
        self.assertFalse(update.is_newer("2.9.0", "2.12.0"))
        self.assertTrue(update.is_newer("v3.0", "2.99.9"))

    def test_latest(self):
        payload = {"tag_name": "v2.13.0", "html_url": "https://example/x",
                   "body": "Nouveautés"}
        with mock.patch("urllib.request.urlopen",
                        return_value=_Response(payload)):
            release = update.latest()
        self.assertEqual(release.tag, "v2.13.0")
        self.assertEqual(release.url, "https://example/x")
        self.assertEqual(release.notes, "Nouveautés")

    def test_check(self):
        payload = {"tag_name": "v2.13.0", "html_url": "https://example/x"}
        with mock.patch("urllib.request.urlopen",
                        return_value=_Response(payload)):
            available, release = update.check("2.12.0")
        self.assertTrue(available)
        self.assertEqual(release.tag, "v2.13.0")

    def test_erreur_reseau(self):
        with mock.patch("urllib.request.urlopen",
                        side_effect=OSError("hors ligne")):
            with self.assertRaises(update.UpdateError):
                update.latest()


if __name__ == "__main__":
    unittest.main()
