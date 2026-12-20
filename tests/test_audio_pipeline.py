"""Tests du décodage des projets Audacity et du mixage.

Lancer avec :  python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from convertia_studio import ffmpeg_tools, jobs  # noqa: E402
from convertia_studio.cancellation import Cancelled, CancelToken  # noqa: E402
from convertia_studio.audio import formats  # noqa: E402
from convertia_studio.audio import project as project_module  # noqa: E402
from convertia_studio.audio.project import Project  # noqa: E402
from tests.make_project import (FLOAT32, INT16, INT24,  # noqa: E402
                                write_project)

RATE = 44100


def tone(frequency=440.0, duration=0.25, amplitude=0.5, rate=RATE):
    """Un sinus de durée et d'amplitude connues."""
    times = np.arange(int(duration * rate), dtype=np.float32) / rate
    return (amplitude * np.sin(2 * np.pi * frequency * times)).astype(np.float32)


class ProjectTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def path(self, name="projet.aup4"):
        return os.path.join(self._tmp.name, name)

    def write(self, tracks, **kwargs):
        return write_project(self.path(), tracks, rate=RATE, **kwargs)

    def render(self, **kwargs):
        with Project(self.path()) as project:
            samples, rate = project.render(progress=None, **kwargs)
        return samples, rate


class TestMonoClip(ProjectTestCase):
    def test_position_gain_et_silence(self):
        samples = tone(amplitude=0.5)
        self.write([{
            "name": "voix", "gain": 0.5,
            "channels": [{"clips": [{"offset": 1.0, "sequences": [samples]}]}],
        }])
        mixed, rate = self.render()

        self.assertEqual(rate, RATE)
        start = int(round(1.0 * RATE))
        # silence avant le clip
        self.assertLess(float(np.abs(mixed[:start - 1]).max()), 1e-6)
        # le clip est présent sur les deux canaux, au gain de la piste
        segment = mixed[start:start + samples.size]
        np.testing.assert_allclose(segment[:, 0], samples * 0.5, atol=2e-6)
        np.testing.assert_allclose(segment[:, 1], samples * 0.5, atol=2e-6)

    def test_trim_left_et_right(self):
        samples = np.arange(1000, dtype=np.float32) / 1000.0
        self.write([{
            "name": "voix",
            "channels": [{"clips": [{
                "offset": 0.0, "trim_left": 100 / RATE, "trim_right": 200 / RATE,
                "sequences": [samples]}]}],
        }])
        mixed, _rate = self.render()
        expected = samples[100:800]
        # le debut audible est offset + trimLeft
        start = int(round((100 / RATE) * RATE))
        np.testing.assert_allclose(mixed[start:start + expected.size, 0], expected,
                                   atol=1e-6)
        self.assertLess(float(np.abs(mixed[:start - 1]).max()), 1e-6)

    def test_panoramique_gauche(self):
        samples = tone(amplitude=0.8)
        self.write([{
            "name": "voix", "pan": -1.0,
            "channels": [{"clips": [{"offset": 0.0, "sequences": [samples]}]}],
        }])
        mixed, _rate = self.render()
        segment = mixed[:samples.size]
        self.assertGreater(float(np.abs(segment[:, 0]).max()), 0.5)
        self.assertLess(float(np.abs(segment[:, 1]).max()), 1e-6)

    def test_enveloppe(self):
        samples = np.ones(1000, dtype=np.float32) * 0.5
        self.write([{
            "name": "voix",
            "channels": [{"clips": [{
                "offset": 0.5, "sequences": [samples],
                "envelope": [(0.5, 1.0), (0.5 + 1000 / RATE, 0.5)]}]}],
        }])
        mixed, _rate = self.render()
        start = int(round(0.5 * RATE))
        segment = mixed[start:start + samples.size, 0]
        times = 0.5 + np.arange(samples.size) / RATE
        gain = np.interp(times, [0.5, 0.5 + 1000 / RATE], [1.0, 0.5])
        np.testing.assert_allclose(segment, samples * gain, atol=2e-3)

    def test_muet_et_solo(self):
        first = tone(440.0, amplitude=0.5)
        second = tone(660.0, amplitude=0.5)
        tracks = [
            {"name": "un", "mute": True,
             "channels": [{"clips": [{"offset": 0.0, "sequences": [first]}]}]},
            {"name": "deux", "solo": True,
             "channels": [{"clips": [{"offset": 0.0, "sequences": [second]}]}]},
        ]
        self.write(tracks)
        mixed, _rate = self.render()
        np.testing.assert_allclose(mixed[:second.size, 0], second, atol=2e-6)

        mixed_all, _rate = self.render(respect_mute_solo=False)
        combined = first + second
        np.testing.assert_allclose(mixed_all[:second.size, 0], combined, atol=2e-6)


class TestStereoAndFormats(ProjectTestCase):
    def test_paire_stereo_deux_wavetracks(self):
        left = tone(440.0, amplitude=0.4)
        right = tone(880.0, amplitude=0.4)
        self.write([{
            "name": "musique",
            "channels": [
                {"clips": [{"offset": 0.0, "sequences": [left]}]},
                {"clips": [{"offset": 0.0, "sequences": [right]}]},
            ],
        }])
        mixed, _rate = self.render()
        np.testing.assert_allclose(mixed[:left.size, 0], left, atol=2e-6)
        np.testing.assert_allclose(mixed[:right.size, 1], right, atol=2e-6)

    def test_ancien_format_deux_sequences_dans_un_clip(self):
        left = tone(300.0, amplitude=0.3)
        right = tone(500.0, amplitude=0.3)
        self.write([{
            "name": "stereo 3.3",
            "channels": [{"clips": [{"offset": 0.0, "sequences": [left, right]}]}],
        }])
        mixed, _rate = self.render()
        np.testing.assert_allclose(mixed[:left.size, 0], left, atol=2e-6)
        np.testing.assert_allclose(mixed[:right.size, 1], right, atol=2e-6)

    def test_blocs_int16_et_int24(self):
        samples = tone(440.0, amplitude=0.5)
        for sample_format, tolerance in ((INT16, 1e-3), (INT24, 1e-5), (FLOAT32, 1e-6)):
            with self.subTest(format=hex(sample_format)):
                self.write([{
                    "name": "voix",
                    "channels": [{"clips": [{"offset": 0.0, "sequences": [samples]}]}],
                }], sample_format=sample_format)
                mixed, _rate = self.render()
                np.testing.assert_allclose(mixed[:samples.size, 0], samples,
                                           atol=tolerance)

    def test_sauvegarde_automatique(self):
        samples = tone(amplitude=0.2)
        self.write([{
            "name": "voix",
            "channels": [{"clips": [{"offset": 0.0, "sequences": [samples]}]}],
        }], document="autosave")
        with Project(self.path()) as project:
            self.assertEqual(project.doc_source, "autosave")
            self.assertTrue(any("autosave" in w for w in project.warnings))


class TestPcmWriters(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def _decode(self, path, channels=2):
        out = subprocess.run(["ffmpeg", "-v", "error", "-i", path,
                              "-f", "f32le", "-"], capture_output=True).stdout
        return np.frombuffer(out, dtype="<f4").reshape(-1, channels)

    @unittest.skipUnless(formats.ffmpeg_tools.ffmpeg(), "ffmpeg requis")
    def test_wav_et_aiff(self):
        samples = tone(duration=0.1, amplitude=0.6)
        stereo = np.stack([samples, -samples * 0.5], axis=1)
        for key in ("wav", "aiff"):
            for depth, tolerance in (("16", 1e-4), ("24", 1e-6), ("32f", 0.0)):
                with self.subTest(format=key, depth=depth):
                    path = os.path.join(self._tmp.name, "sortie_%s_%s.%s"
                                        % (key, depth, key))
                    formats.write_pcm_file(path, stereo, RATE, key, depth)
                    decoded = self._decode(path)
                    np.testing.assert_allclose(decoded, stereo, atol=tolerance)


class TestAudioMetadata(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def path(self, name):
        return os.path.join(self._tmp.name, name)

    def _tagged_mp3(self):
        if ffmpeg_tools.ffmpeg() is None:
            self.skipTest("ffmpeg requis")
        destination = self.path("tagged.mp3")
        command = [
            ffmpeg_tools.require_ffmpeg(), "-hide_banner", "-loglevel",
            "error", "-y", "-f", "lavfi", "-i",
            "sine=frequency=440:duration=0.5", "-f", "lavfi", "-i",
            "color=c=red:s=64x64:d=1", "-map", "0:a", "-map", "1:v",
            "-c:a", "libmp3lame", "-b:a", "128k", "-frames:v", "1",
            "-id3v2_version", "3", "-metadata", "title=Titre test",
            "-metadata", "artist=Artiste", "-metadata:s:v", "title=Cover",
            "-metadata:s:v", "comment=Cover (front)", destination,
        ]
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=120)
        if completed.returncode != 0:
            self.skipTest("impossible de fabriquer le MP3 taggé")
        return destination

    def _tags(self, path):
        command = [ffmpeg_tools.ffprobe(), "-v", "error", "-print_format",
                   "json", "-show_format", "-show_streams", path]
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=60)
        data = json.loads(completed.stdout or "{}")
        tags = dict(data.get("format", {}).get("tags") or {})
        for stream in data.get("streams", []):
            for key, value in (stream.get("tags") or {}).items():
                tags.setdefault(key, value)
        return tags

    def test_tags_et_pochette(self):
        source = self._tagged_mp3()
        destination = self.path("sortie.flac")
        jobs.convert(source, destination, "flac", {"metadata": True})
        tags = self._tags(destination)
        self.assertEqual(tags.get("title"), "Titre test")
        self.assertEqual(tags.get("artist"), "Artiste")
        self.assertEqual(ffmpeg_tools.attached_picture(destination), 1)

    def test_pochette_mp4_et_m4a(self):
        source = self._tagged_mp3()
        for key in ("mp4", "m4a"):
            with self.subTest(format=key):
                destination = self.path("sortie-pochette." + key)
                jobs.convert(source, destination, key, {"bitrate": "128k"})
                self.assertEqual(
                    ffmpeg_tools.attached_picture(destination), 1)

    def test_tags_supprimes(self):
        source = self._tagged_mp3()
        destination = self.path("nu.flac")
        jobs.convert(source, destination, "flac", {"metadata": False})
        tags = self._tags(destination)
        self.assertNotEqual(tags.get("title"), "Titre test")
        self.assertIsNone(ffmpeg_tools.attached_picture(destination))

    def test_tags_projet_audacity(self):
        samples = tone(duration=0.2, amplitude=0.3)
        source = write_project(
            self.path("tags.aup4"),
            [{"name": "voix", "channels": [
                {"clips": [{"offset": 0.0, "sequences": [samples]}]}]}],
            rate=RATE, tags={"title": "Projet", "artist": "Studio"})
        with Project(source) as project:
            self.assertEqual(project.tags["title"], "Projet")
        destination = self.path("projet.mp3")
        jobs.convert(source, destination, "mp3",
                     {"bitrate": "128k", "metadata": True})
        tags = self._tags(destination)
        self.assertEqual(tags.get("title"), "Projet")
        self.assertEqual(tags.get("artist"), "Studio")

    def test_conversion_video_en_audio_ne_copie_pas_image(self):
        source = self.path("clip.mp4")
        command = [
            ffmpeg_tools.require_ffmpeg(), "-hide_banner", "-loglevel",
            "error", "-y", "-f", "lavfi", "-i",
            "testsrc=size=64x64:rate=10:duration=0.5", "-f", "lavfi", "-i",
            "sine=frequency=440:duration=0.5", "-c:v", "libx264",
            "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-shortest", source,
        ]
        subprocess.run(command, capture_output=True, timeout=120, check=False)
        if not os.path.isfile(source):
            self.skipTest("impossible de fabriquer la vidéo")
        destination = self.path("audio.flac")
        jobs.convert(source, destination, "flac", {"metadata": True})
        self.assertIsNone(ffmpeg_tools.attached_picture(destination))


class TestOutputPaths(unittest.TestCase):
    def test_sortie_ne_remplace_pas_la_source(self):
        self.assertTrue(jobs.default_output_path("/tmp/voix.wav", "wav")
                        .endswith("voix-converti.wav"))
        self.assertTrue(jobs.default_output_path("/tmp/voix.flac", "flac")
                        .endswith("voix-converti.flac"))
        self.assertTrue(jobs.default_output_path("/tmp/voix.wav", "mp3")
                        .endswith("voix.mp3"))


class TestClipStretch(unittest.TestCase):
    @unittest.skipUnless(ffmpeg_tools.ffmpeg(), "ffmpeg requis")
    def test_etirement_utilise_le_ffmpeg_detecte(self):
        binary = ffmpeg_tools.ffmpeg()
        samples = tone(duration=0.2, amplitude=0.5)
        with mock.patch.object(project_module.ffmpeg_tools, "ffmpeg",
                               return_value=binary), \
                mock.patch("shutil.which", return_value=None):
            result = project_module._transform_audio(
                samples, RATE, RATE, 0.5)
        self.assertIsNotNone(result)
        expected = samples.size * 0.5
        self.assertLessEqual(abs(result.size - expected), 4)


class TestJobs(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_describe_et_convert(self):
        samples = tone(duration=0.3, amplitude=0.4)
        source = write_project(
            os.path.join(self._tmp.name, "source.aup4"),
            [{"name": "voix", "channels": [
                {"clips": [{"offset": 0.0, "sequences": [samples]}]}]}],
            rate=RATE)
        info = jobs.describe(source)
        self.assertEqual(info.kind, "audacity")
        self.assertAlmostEqual(info.duration, 0.3, places=3)

        if formats.ffmpeg_tools.ffmpeg() is None:
            self.skipTest("ffmpeg requis")
        destination = os.path.join(self._tmp.name, "sortie.mp3")
        result = jobs.convert(source, destination, "mp3", {"bitrate": "192k"})
        self.assertTrue(os.path.isfile(destination))
        self.assertGreater(result["size"], 1000)
        self.assertEqual(result["format"].key, "mp3")

    def test_disque_plein_refuse(self):
        source = os.path.join(self._tmp.name, "source.wav")
        formats.write_wav(source, np.stack([tone(), tone()], axis=1), RATE,
                          "16")
        destination = os.path.join(self._tmp.name, "plein.mp3")
        with mock.patch("shutil.disk_usage",
                        return_value=mock.Mock(free=1024 * 1024)):
            with self.assertRaises(jobs.ConvertError):
                jobs.convert(source, destination, "mp3",
                             {"bitrate": "128k"})
        self.assertFalse(os.path.exists(destination))

    def test_conversion_annulee(self):
        samples = tone(duration=0.2, amplitude=0.5)
        source = os.path.join(self._tmp.name, "source.wav")
        formats.write_wav(source, np.stack([samples, samples], axis=1), RATE,
                          "16")
        destination = os.path.join(self._tmp.name, "annule.mp3")
        token = CancelToken()
        token.cancel()
        with self.assertRaises(Cancelled):
            jobs.convert(source, destination, "mp3", {"bitrate": "128k"},
                         cancel=token)
        self.assertFalse(os.path.exists(destination))

    def test_entree_audio_quelconque(self):
        if formats.ffmpeg_tools.ffmpeg() is None:
            self.skipTest("ffmpeg requis")
        source = os.path.join(self._tmp.name, "bruit.wav")
        formats.write_wav(source, np.stack([tone(), tone()], axis=1), RATE, "16")
        info = jobs.describe(source)
        self.assertEqual(info.kind, "audio")
        self.assertAlmostEqual(info.duration, 0.25, places=2)

        destination = os.path.join(self._tmp.name, "bruit.opus")
        jobs.convert(source, destination, "opus", {"bitrate": "96k"})
        self.assertTrue(os.path.isfile(destination))


if __name__ == "__main__":
    unittest.main()
