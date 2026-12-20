"""Tests des traitements audio avancés (extrait, fondus, tempo, EQ, loudness)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from convertia_studio import batch, cli, ffmpeg_tools, jobs  # noqa: E402
from convertia_studio.audio import effects, formats  # noqa: E402
from convertia_studio.audio import project as audio_project  # noqa: E402
from convertia_studio.video import engine as video_engine  # noqa: E402
from tests.make_project import write_project  # noqa: E402

RATE = 44100


def have_ffmpeg():
    return ffmpeg_tools.ffmpeg() is not None


def tone(frequency=440.0, duration=1.0, amplitude=0.5, rate=RATE):
    times = np.arange(int(duration * rate), dtype=np.float32) / rate
    return (amplitude * np.sin(2 * np.pi * frequency * times)).astype(np.float32)


def decode(path, channels=None):
    command = [ffmpeg_tools.require_ffmpeg(), "-v", "error", "-i", path]
    if channels:
        command += ["-ac", str(channels)]
    command += ["-f", "f32le", "-"]
    raw = subprocess.run(command, capture_output=True, timeout=120).stdout
    data = np.frombuffer(raw, dtype="<f4")
    return data if channels == 1 else data.reshape(-1, channels or 2)


def probe(path):
    command = [ffmpeg_tools.ffprobe(), "-v", "error", "-show_entries",
               "stream=sample_rate,channels,duration", "-of", "default=nw=1",
               path]
    completed = subprocess.run(command, capture_output=True, text=True,
                               timeout=60)
    values = {}
    for line in completed.stdout.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


class TestEffectsOptions(unittest.TestCase):
    def test_parse_time(self):
        self.assertEqual(effects.parse_time("83"), 83.0)
        self.assertEqual(effects.parse_time("1:23"), 83.0)
        self.assertEqual(effects.parse_time("1:02:03"), 3723.0)
        self.assertEqual(effects.parse_time("1:02:03,5"), 3723.5)
        self.assertIsNone(effects.parse_time(None))
        self.assertEqual(effects.parse_time("", 12.0), 12.0)
        with self.assertRaises(effects.TreatmentError):
            effects.parse_time("abc")
        with self.assertRaises(effects.TreatmentError):
            effects.parse_time("1:2:3:4")

    def test_from_options_et_descriptions(self):
        self.assertFalse(effects.from_options({}).active)
        treatment = effects.from_options({
            "start": "1.5", "end": "3", "fade_in": 0.5, "fade_out": 1,
            "normalize": "-16", "tempo": 1.5, "bass_db": 3,
            "treble_db": -2})
        self.assertEqual(treatment.start, 1.5)
        self.assertEqual(treatment.end, 3.0)
        self.assertEqual(treatment.normalize, -16.0)
        self.assertEqual(treatment.tempo, 1.5)
        self.assertEqual(treatment.bass_db, 3.0)
        self.assertEqual(treatment.treble_db, -2.0)
        self.assertTrue(treatment.active)
        summary = treatment.describe()
        for fragment in ("extrait", "fondu entrée", "fondu sortie",
                         "vitesse 1,5×", "normalisation −16 LUFS",
                         "graves +3 dB", "aigus −2 dB"):
            self.assertIn(fragment, summary)

    def test_validation_invalide(self):
        invalid = [
            {"start": -1},
            {"start": 2, "end": 1},
            {"fade_in": -0.5},
            {"tempo": 0.1},
            {"tempo": 5},
            {"bass_db": 13},
            {"treble_db": -20},
            {"normalize": "-60"},
            {"normalize": "fort"},
            {"tempo": float("nan")},
        ]
        for options in invalid:
            with self.subTest(options=options):
                with self.assertRaises(effects.TreatmentError):
                    effects.from_options(options)
        # Bornes valides
        treatment = effects.from_options({
            "tempo": 4, "bass_db": 12, "treble_db": -12,
            "normalize": "-23", "end": 1.5})
        self.assertTrue(treatment.active)

    def test_validation_selon_la_duree(self):
        cases = [
            ({"start": 3}, "dépasse la durée"),
            ({"start": 0.5, "end": 4}, "dépasse la durée"),
            ({"fade_in": 2.5}, "dépasse la durée"),
            ({"fade_out": 2.5}, "dépasse la durée"),
            ({"start": 0.5, "end": 2, "fade_in": 1, "fade_out": 1},
             "somme des fondus"),
        ]
        for options, message in cases:
            with self.subTest(options=options):
                treatment = effects.from_options(options)
                with self.assertRaisesRegex(effects.TreatmentError, message):
                    effects.validate(treatment, 2.0)
        with self.assertRaisesRegex(effects.TreatmentError, "doit être après"):
            effects.from_options({"start": 1, "end": 1})
        effects.validate(effects.from_options({"normalize": "-16"}), None)
        with self.assertRaises(effects.TreatmentError):
            effects.validate(effects.from_options({"fade_out": 1}), None)

    def test_duree_effective(self):
        self.assertEqual(
            effects.effective_duration(10.0, effects.from_options({})), 10.0)
        self.assertAlmostEqual(
            effects.effective_duration(
                10.0, effects.from_options({"start": 2, "end": 5})), 3.0)
        self.assertAlmostEqual(
            effects.effective_duration(
                10.0, effects.from_options({"start": 2, "tempo": 2})), 4.0)
        self.assertAlmostEqual(
            effects.effective_duration(
                10.0, effects.from_options({"start": 2, "end": 5,
                                            "tempo": 0.5})), 6.0)
        self.assertAlmostEqual(
            effects.effective_duration(
                None, effects.from_options({"start": 1, "end": 5})), 4.0)
        self.assertIsNone(
            effects.effective_duration(None, effects.from_options({})))

    def test_chaine_de_filtres(self):
        treatment = effects.from_options({
            "start": 1, "end": 4, "fade_in": 0.5, "fade_out": 0.5,
            "tempo": 1.5, "bass_db": 3, "treble_db": -2, "normalize": "-16"})
        chain = effects.filter_chain(treatment, source_duration=10.0,
                                     source_rate=48000, target_rate=44100)
        parts = chain.split(",")
        expected = [
            "atrim=start=1.000000:end=4.000000",
            "asetpts=PTS-STARTPTS",
            "atempo=1.500000",
            "bass=g=3.000:f=100",
            "treble=g=-2.000:f=8000",
            "afade=t=in:st=0:d=0.500000",
            "afade=t=out:st=1.500000:d=0.500000",
            "loudnorm=I=-16.00:TP=-1.50:LRA=11.00",
            "aresample=44100",
        ]
        self.assertEqual(parts, expected)
        self.assertEqual(effects.filter_chain(effects.from_options({})), "")
        # sans fréquence cible, loudnorm revient à la fréquence de la source
        auto = effects.filter_chain(
            effects.from_options({"normalize": "-16"}), source_duration=2,
            source_rate=48000)
        self.assertTrue(auto.endswith("aresample=48000"))

    def test_atempo_au_dela_des_bornes(self):
        self.assertEqual(
            effects._atempo_chain(4.0), ["atempo=2.000000", "atempo=2.000000"])
        self.assertEqual(
            effects._atempo_chain(0.25),
            ["atempo=0.500000", "atempo=0.500000"])
        self.assertEqual(effects._atempo_chain(1.0), [])
        self.assertEqual(effects._atempo_chain(1.5), ["atempo=1.500000"])

    def test_repli_numpy_extrait_et_fondus(self):
        samples = np.stack([tone(duration=1.0, amplitude=0.8)] * 2, axis=1)
        treatment = effects.from_options({
            "start": 0.2, "end": 0.8, "fade_in": 0.2, "fade_out": 0.2})
        result = effects.apply_to_samples(samples, RATE, treatment)
        self.assertEqual(result.shape, (int(round(0.6 * RATE)), 2))
        self.assertLess(float(np.abs(result[0]).max()), 0.01)
        middle = int(0.3 * RATE)
        self.assertGreater(float(np.abs(result[middle - 100:middle + 100]).max()),
                           0.7)
        self.assertLess(float(np.abs(result[-1]).max()), 0.01)
        with self.assertRaises(effects.TreatmentError):
            effects.apply_to_samples(
                samples, RATE, effects.from_options({"normalize": "-16"}))

    def test_format_seconds_et_db(self):
        self.assertEqual(effects.format_seconds(42), "42,0 s")
        self.assertEqual(effects.format_seconds(65.5), "1:05,5")
        self.assertEqual(effects.format_seconds(3723), "1:02:03,0")
        self.assertEqual(effects.format_db(3), "+3 dB")
        self.assertEqual(effects.format_db(-2.5), "−2,5 dB")
        self.assertEqual(effects.format_db(0), "0 dB")

    def test_durees_courtes_avec_decimale(self):
        for formatter in (audio_project.format_duration,
                          video_engine.format_duration):
            with self.subTest(formatter=formatter.__module__):
                self.assertEqual(formatter(1.5), "1,5 s")
                self.assertEqual(formatter(5.0), "5,0 s")
                self.assertEqual(formatter(9.96), "10 s")
                self.assertEqual(formatter(45.0), "45 s")
                self.assertEqual(formatter(83.0), "1 min 23 s")
        self.assertEqual(video_engine.format_duration(None), "durée inconnue")
        self.assertEqual(audio_project.format_duration(None), "inconnue")


class TestEffectsConversion(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name

    def path(self, name):
        return os.path.join(self.root, name)

    def source_wav(self, frequency=440.0, duration=2.0, amplitude=0.5,
                   name="source.wav"):
        if not have_ffmpeg():
            self.skipTest("ffmpeg requis")
        path = self.path(name)
        samples = tone(frequency=frequency, duration=duration,
                       amplitude=amplitude)
        formats.write_wav(path, np.stack([samples, samples], axis=1), RATE,
                          "16")
        return path

    def test_extrait_et_fondus(self):
        source = self.source_wav(duration=2.0, amplitude=0.5)
        destination = self.path("extrait.wav")
        result = jobs.convert(
            source, destination, "wav",
            {"start": 0.5, "end": 1.5, "fade_in": 0.2, "fade_out": 0.2})
        self.assertAlmostEqual(result["duration"], 1.0, places=3)
        self.assertIn("extrait", result["treatment"])
        info = probe(destination)
        self.assertEqual(info["sample_rate"], str(RATE))
        self.assertAlmostEqual(float(info["duration"]), 1.0, places=2)
        data = decode(destination)
        self.assertEqual(data.shape, (RATE, 2))
        self.assertLess(float(np.abs(data[:100]).max()), 0.05)
        middle = len(data) // 2
        self.assertGreater(float(np.abs(data[middle - 500:middle + 500]).max()),
                           0.45)
        self.assertLess(float(np.abs(data[-100:]).max()), 0.05)

    def test_normalisation_loudness(self):
        source = self.source_wav(duration=3.0, amplitude=0.05)
        destination = self.path("normalise.wav")
        result = jobs.convert(source, destination, "wav",
                              {"normalize": "-16"})
        self.assertAlmostEqual(result["duration"], 3.0, places=2)
        info = probe(destination)
        self.assertEqual(info["sample_rate"], str(RATE))
        self.assertEqual(info["channels"], "2")
        original = decode(source)
        normalized = decode(destination)
        original_rms = float(np.sqrt(np.mean(original ** 2)))
        normalized_rms = float(np.sqrt(np.mean(normalized ** 2)))
        self.assertGreater(normalized_rms, original_rms * 2.0)
        self.assertLess(float(np.abs(normalized).max()), 0.99)

    def test_tempo_conserve_la_hauteur(self):
        source = self.source_wav(duration=2.0, amplitude=0.5)
        destination = self.path("tempo.wav")
        result = jobs.convert(source, destination, "wav", {"tempo": 2.0})
        self.assertAlmostEqual(result["duration"], 1.0, places=2)
        info = probe(destination)
        self.assertAlmostEqual(float(info["duration"]), 1.0, places=2)
        mono = decode(destination, channels=1)
        window = mono[1000:-1000]
        spectrum = np.abs(np.fft.rfft(window))
        frequencies = np.fft.rfftfreq(len(window), 1.0 / RATE)
        peak = float(frequencies[int(np.argmax(spectrum))])
        self.assertAlmostEqual(peak, 440.0, delta=5.0)

    def test_egaliseur_graves(self):
        source = self.source_wav(frequency=100.0, duration=1.0, amplitude=0.1)
        destination = self.path("basses.wav")
        jobs.convert(source, destination, "wav", {"bass_db": 8.0})
        original = decode(source)
        boosted = decode(destination)
        original_rms = float(np.sqrt(np.mean(original ** 2)))
        boosted_rms = float(np.sqrt(np.mean(boosted ** 2)))
        self.assertGreater(boosted_rms, original_rms * 1.5)

    def test_projet_audacity_avec_traitements(self):
        source = self.source_wav(duration=2.0, amplitude=0.05, name="base.wav")
        samples = tone(duration=2.0, amplitude=0.05)
        project = write_project(
            self.path("projet.aup4"),
            [{"name": "voix", "channels": [
                {"clips": [{"offset": 0.0, "sequences": [samples]}]}]}],
            rate=RATE)
        destination = self.path("projet-trim.wav")
        result = jobs.convert(
            project, destination, "wav",
            {"start": 0.5, "end": 1.5, "fade_in": 0.1,
             "fade_out": 0.1, "normalize": "-16"})
        self.assertAlmostEqual(result["duration"], 1.0, places=2)
        info = probe(destination)
        self.assertAlmostEqual(float(info["duration"]), 1.0, places=2)
        self.assertEqual(info["sample_rate"], str(RATE))
        data = decode(destination)
        self.assertLess(float(np.abs(data[:50]).max()), 0.05)
        self.assertLess(float(np.abs(data[-50]).max()), 0.05)
        # La normalisation relève nettement un signal très faible.
        baseline = self.path("base-sans-traitement.wav")
        jobs.convert(source, baseline, "wav", {})
        quiet = decode(baseline)
        self.assertGreater(float(np.sqrt(np.mean(data ** 2))),
                           float(np.sqrt(np.mean(quiet ** 2))) * 2.0)

    def test_lot_audio_applique_les_traitements(self):
        source = self.source_wav(duration=2.0, amplitude=0.1)
        destination = self.path("lot.wav")
        entry = batch.BatchEntry(kind="audio", source=source,
                                 destination=destination, format_key="wav")
        report = batch.run_entries(
            [entry], {"audio": {"tempo": 2.0, "fade_in": 0.2,
                                "normalize": "-16"}})
        self.assertEqual(report.converted, 1)
        self.assertEqual(report.failed, 0)
        info = probe(destination)
        self.assertAlmostEqual(float(info["duration"]), 1.0, places=2)

    def test_options_invalides_refusees(self):
        source = self.source_wav(duration=1.0)
        cases = [
            {"start": 2},
            {"start": 0.5, "end": 0.2},
            {"fade_out": 1.5},
            {"tempo": 0.1},
            {"bass_db": 20},
            {"normalize": "-70"},
        ]
        for options in cases:
            destination = self.path("refuse.wav")
            with self.subTest(options=options):
                with self.assertRaises(jobs.ConvertError):
                    jobs.convert(source, destination, "wav", options)
                self.assertFalse(os.path.exists(destination))

    def test_ligne_de_commande_traitements(self):
        source = self.source_wav(frequency=440.0, duration=2.0,
                                 amplitude=0.05)
        destination = self.path("cli.wav")
        code = cli.main([
            source, "-f", "wav", "-o", destination,
            "--start", "0:00.5", "--end", "0:01.5",
            "--fade-in", "0.1", "--fade-out", "0.1",
            "--normalize", "-14", "--speed", "1.5",
            "--bass", "2", "--treble", "-1", "-q", "--force"])
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isfile(destination))
        info = probe(destination)
        self.assertEqual(info["sample_rate"], str(RATE))
        self.assertAlmostEqual(float(info["duration"]), 1.0 / 1.5, places=2)
        # --normalize seul utilise la cible par défaut -16 LUFS
        other = self.path("cli-norm.wav")
        code = cli.main([source, "-f", "wav", "-o", other,
                         "--normalize", "-q", "--force"])
        self.assertEqual(code, 0)
        # erreur de validation : code non nul, fichier absent
        bad = self.path("cli-invalide.wav")
        code = cli.main([source, "-f", "wav", "-o", bad,
                         "--start", "0:05", "-q", "--force"])
        self.assertNotEqual(code, 0)
        self.assertFalse(os.path.exists(bad))
        code = cli.main([source, "-f", "wav", "-o", bad,
                         "--start", "abc", "-q", "--force"])
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(bad))


if __name__ == "__main__":
    unittest.main()
