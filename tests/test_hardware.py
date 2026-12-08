"""Tests de la détection matérielle (sans GPU requis)."""

from __future__ import annotations

import unittest
from unittest import mock

from convertia_studio.video import hardware


class TestHardwareDetection(unittest.TestCase):
    def setUp(self):
        hardware.clear_cache()
        self.addCleanup(hardware.clear_cache)

    def test_aucun_binaire(self):
        with mock.patch.object(hardware, "_binaries", return_value=[]):
            self.assertEqual(hardware.detect(), ())

    def test_backend_valide_et_dedoublonne(self):
        with mock.patch.object(hardware, "_binaries",
                               return_value=["/faux/ffmpeg"]), \
                mock.patch.object(hardware, "_hardware_encoders",
                                  return_value={"hevc_vaapi", "h264_vaapi", "hevc_nvenc", "h264_nvenc"}), \
                mock.patch.object(hardware, "_vaapi_devices",
                                  return_value=["/dev/dri/renderD128"]), \
                mock.patch.object(hardware, "_probe", return_value=True):
            found = hardware.detect()
        self.assertEqual([encoder.key for encoder in found],
                         ["nvenc", "vaapi"])
        self.assertEqual(found[0].binary, "/faux/ffmpeg")
        self.assertEqual(found[1].device, "/dev/dri/renderD128")
        self.assertEqual(found[0].codecs, ("hevc", "h264"))

    def test_encodeur_liste_mais_inutilisable(self):
        with mock.patch.object(hardware, "_binaries",
                               return_value=["/faux/ffmpeg"]), \
                mock.patch.object(hardware, "_hardware_encoders",
                                  return_value={"hevc_amf", "h264_amf"}), \
                mock.patch.object(hardware, "_probe", return_value=False):
            self.assertEqual(hardware.detect(), ())

    def test_priorite_automatique(self):
        with mock.patch.object(hardware, "_binaries",
                               return_value=["/faux/ffmpeg"]), \
                mock.patch.object(hardware, "_hardware_encoders",
                                  return_value={"hevc_qsv", "h264_qsv", "hevc_nvenc", "h264_nvenc"}), \
                mock.patch.object(hardware, "_probe", return_value=True):
            found = hardware.detect()
        self.assertEqual(found[0].key, "nvenc")
        self.assertEqual(found[1].key, "qsv")

    def test_cache(self):
        with mock.patch.object(hardware, "_binaries",
                               return_value=["/faux/ffmpeg"]), \
                mock.patch.object(hardware, "_hardware_encoders",
                                  return_value=set()) as encoders:
            hardware.detect()
            hardware.detect()
        self.assertEqual(encoders.call_count, 1)


if __name__ == "__main__":
    unittest.main()
