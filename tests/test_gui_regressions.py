"""Tests de non-régression de l'interface (Qt hors écran)."""

from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
    from PIL import Image

    from convertia_studio import batch, jobs
    from convertia_studio.gui import theme
    from convertia_studio.gui.batch_dialog import BatchDialog
    from convertia_studio.gui.pages.audio_page import AudioPage
    from convertia_studio.gui.pages.video_page import VideoPage
    from convertia_studio.gui.track_dialog import TrackDialog
    from convertia_studio.gui.widgets import NeonButton
    from convertia_studio.image import engine as image_engine
    from convertia_studio.video import engine as video_engine

    HAS_QT = True
except Exception:  # noqa: BLE001 - PySide6 ou plateforme hors écran absente
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "PySide6 et plateforme hors écran requis")
class GuiRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._temp = tempfile.TemporaryDirectory()
        cls._old_config = os.environ.get("CONVERTIA_CONFIG_DIR")
        os.environ["CONVERTIA_CONFIG_DIR"] = cls._temp.name
        try:
            cls.app = QApplication.instance() or QApplication([])
        except Exception as error:  # noqa: BLE001 - pas d'affichage possible
            raise unittest.SkipTest("QApplication indisponible : %s" % error)
        theme.apply_palette(cls.app)

    @classmethod
    def tearDownClass(cls):
        if cls._old_config is None:
            os.environ.pop("CONVERTIA_CONFIG_DIR", None)
        else:
            os.environ["CONVERTIA_CONFIG_DIR"] = cls._old_config
        cls._temp.cleanup()

    def test_neonbutton_calcule_sa_largeur(self):
        for text, icon in (("Appliquer", "spark"), ("Convertir", "spark"),
                           ("Convertir l'image", "spark"), ("Fermer", None)):
            with self.subTest(text=text):
                button = NeonButton(text, icon_kind=icon)
                hint = button.sizeHint()
                needed = (button.fontMetrics().horizontalAdvance(text) + 40
                          + (28 if icon else 0))
                self.assertGreaterEqual(hint.width(), needed)
                self.assertGreaterEqual(button.minimumSizeHint().width(),
                                        needed)
                button.deleteLater()

    def test_bouton_trackdialog_non_tronque(self):
        info = SimpleNamespace(audio_tracks=[], subtitle_tracks=[])
        dialog = TrackDialog(info, None, (), "mp4")
        dialog.adjustSize()
        buttons = dialog.findChildren(NeonButton)
        self.assertTrue(buttons)
        button = buttons[0]
        needed = (button.fontMetrics().horizontalAdvance(button.text())
                  + 40 + 28)
        self.assertGreaterEqual(button.sizeHint().width(), needed)
        self.assertGreaterEqual(button.width(), needed)
        dialog.deleteLater()

    def test_benchmark_video_conserve_pistes_et_profil(self):
        page = VideoPage()
        worker = object()
        page._benchmark_worker = worker
        page._benchmarking = True
        page._audio_tracks = (1,)
        page._subtitle_tracks = (0,)
        page._active_profile = {"format": "mkv", "crf": 28}
        page._benchmark_finished(worker)
        self.assertIsNone(page._benchmark_worker)
        self.assertFalse(page._benchmarking)
        self.assertEqual(page._audio_tracks, (1,))
        self.assertEqual(page._subtitle_tracks, (0,))
        self.assertEqual(page._active_profile, {"format": "mkv", "crf": 28})
        page.deleteLater()

    def test_profil_video_reapplique_sur_nouvelle_source(self):
        page = VideoPage()
        page._active_profile = {
            "format": "mkv", "crf": 28, "speed": "fast",
            "size_index": 0, "fill": False, "fps_index": 0,
            "angle_index": 0, "speed_factor_index": 1,
            "audio_mode": "auto", "audio_bitrate": None, "metadata": False,
        }
        info = video_engine.VideoInfo(
            path="/tmp/source-video.mp4", duration=2.0, width=320,
            height=240, fps=25.0, video_codec="h264", audio_codec="aac",
            audio_channels=2, audio_bitrate=128000, bit_rate=1000000,
            size=1000, container="mp4", has_audio=True, audio_tracks=[],
            subtitle_tracks=[])
        with mock.patch.object(page, "_preview_start"), \
                mock.patch.object(page, "_settings_changed"), \
                mock.patch.object(video_engine, "format_supported",
                                  return_value=True), \
                mock.patch.object(video_engine, "default_output_path",
                                  return_value="/tmp/source-video.mkv"):
            page._source_ready(info)
        self.assertEqual(page._active_profile["format"], "mkv")
        self.assertEqual(page._format_key, "mkv")
        self.assertEqual(page.crf_slider.value(), 28)
        self.assertEqual(page.speed_combo.currentData(), "fast")
        self.assertFalse(page.metadata_check.isChecked())
        page.deleteLater()

    def test_batch_demande_confirmation(self):
        folder = tempfile.mkdtemp(prefix="convertia-lot-", dir=self._temp.name)
        Image.new("RGB", (32, 24), (20, 80, 160)).save(
            os.path.join(folder, "photo.png"))
        templates = {
            "image": batch.BatchTemplate(
                "image", "webp", "Page Image · Qualité 80",
                image_engine.ImageSettings(quality=80)),
            "video": batch.BatchTemplate(
                "video", "mp4", "Page Vidéo", None),
            "audio": batch.BatchTemplate(
                "audio", "mp3", "Page Audio · 192k", {}),
        }
        dialog = BatchDialog(folder, templates)
        with mock.patch(
                "convertia_studio.gui.batch_dialog.ConfirmDialog") as confirm:
            confirm.return_value.exec.return_value = False
            dialog._start()
        confirm.assert_called_once()
        rows = dict(confirm.call_args.args[1])
        self.assertIn("photo.png", str(dialog._scan.files["image"]))
        self.assertIn("Fichiers", rows)
        self.assertIn("Images", rows)
        self.assertIn("WebP", rows["Images"])
        self.assertFalse(dialog._busy)
        self.assertIsNone(dialog._worker)
        self.assertIn("photo.png", os.listdir(folder))
        self.assertNotIn("photo.webp", os.listdir(folder))
        dialog.deleteLater()

    def test_estimation_audio_lisible(self):
        page = AudioPage()
        page._source = jobs.SourceInfo(
            path="/tmp/court.wav", kind="audio", title="court.wav",
            duration=1.5, sample_rate=44100, channels=2)
        page._update_size_hint()
        text = page.size_hint.text()
        self.assertTrue(text.startswith("≈ "))
        self.assertNotIn("0.0 Mio", text)
        self.assertNotIn("0,0 Mio", text)
        page.deleteLater()


if __name__ == "__main__":
    unittest.main()
