"""Tests du moteur vidéo (analyse, vignette, estimation, encodage)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from convertia_studio import cli, ffmpeg_tools
from convertia_studio.video import engine, formats, hardware


def have_ffmpeg():
    return ffmpeg_tools.ffmpeg() is not None and ffmpeg_tools.ffprobe() is not None


@unittest.skipUnless(have_ffmpeg(), "ffmpeg et ffprobe requis")
class VideoTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.sample = os.path.join(cls._tmp.name, "source.mp4")
        command = [
            ffmpeg_tools.require_ffmpeg(), "-hide_banner", "-loglevel", "error",
            "-nostdin", "-y",
            "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-shortest", cls.sample,
        ]
        try:
            completed = subprocess.run(command, capture_output=True, text=True,
                                       timeout=120)
        except (OSError, subprocess.SubprocessError):
            completed = None
        if completed is None or completed.returncode != 0 \
                or not os.path.isfile(cls.sample):
            raise unittest.SkipTest("impossible de fabriquer une vidéo de test")
        cls.multi = os.path.join(cls._tmp.name, "multi.mkv")
        fr = os.path.join(cls._tmp.name, "fr.srt")
        en = os.path.join(cls._tmp.name, "en.srt")
        with open(fr, "w", encoding="utf-8") as handle:
            handle.write("1\n00:00:00,000 --> 00:00:01,000\nBonjour\n")
        with open(en, "w", encoding="utf-8") as handle:
            handle.write("1\n00:00:00,000 --> 00:00:01,000\nHello\n")
        command = [
            ffmpeg_tools.require_ffmpeg(), "-hide_banner", "-loglevel",
            "error", "-y", "-f", "lavfi", "-i",
            "testsrc=size=320x240:rate=25:duration=2", "-f", "lavfi", "-i",
            "sine=frequency=440:duration=2", "-f", "lavfi", "-i",
            "sine=frequency=880:duration=2", "-i", fr, "-i", en,
            "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3:s",
            "-map", "4:s", "-c:v", "libx264", "-preset", "veryfast",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
            "-c:s", "srt", "-metadata:s:a:0", "language=fra",
            "-metadata:s:a:0", "title=VF", "-metadata:s:a:1", "language=eng",
            "-metadata:s:a:1", "title=VO", "-metadata:s:s:0", "language=fra",
            "-metadata:s:s:1", "language=eng", "-t", "2", cls.multi,
        ]
        try:
            completed = subprocess.run(command, capture_output=True, text=True,
                                       timeout=120)
        except (OSError, subprocess.SubprocessError):
            completed = None
        if completed is None or completed.returncode != 0:
            cls.multi = None

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def path(self, name):
        return os.path.join(self._tmp.name, name)

    def test_analyse(self):
        info = engine.describe(self.sample)
        self.assertEqual((info.width, info.height), (320, 240))
        self.assertAlmostEqual(info.duration, 2.0, delta=0.3)
        self.assertAlmostEqual(info.fps, 25.0, delta=0.1)
        self.assertTrue(info.has_audio)
        self.assertIn("H264", info.details[0] + info.details[1])
        self.assertIn("25 i/s", info.details[1])
        self.assertEqual(info.fps_label, "25 i/s")
        self.assertTrue(info.size > 1000)

    def test_formats(self):
        self.assertEqual(len(formats.FORMAT_KEYS), 5)
        self.assertIn("mov", formats.FORMAT_KEYS)
        self.assertEqual(formats.guess_format("film.MOV"), "mov")
        self.assertTrue(formats.is_supported_input("a.mkv"))
        self.assertFalse(formats.is_supported_input("a.png"))
        self.assertTrue(engine.format_supported("mp4"))

    def test_is_video(self):
        self.assertTrue(engine.is_video(self.sample))
        fake = self.path("faux.mp4")
        with open(fake, "wb") as handle:
            handle.write(b"pas une video")
        self.assertFalse(engine.is_video(fake))

    def test_cli_refuse_vitesse_invalide(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as context:
                cli.main(["--video", self.sample, "--speed", "0",
                          "-o", self.path("x.mp4")])
        self.assertEqual(context.exception.code, 2)

    def test_cli_refuse_cadence_invalide(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as context:
                cli.main(["--video", self.sample, "--fps", "0",
                          "-o", self.path("x.mp4")])
        self.assertEqual(context.exception.code, 2)

    def test_timecode(self):
        self.assertEqual(engine.timecode(0), "00:00")
        self.assertEqual(engine.timecode(83), "01:23")
        self.assertEqual(engine.timecode(3723), "1:02:03")
        self.assertEqual(engine.parse_timecode("1:23"), 83)
        self.assertEqual(engine.parse_timecode("1:02:03"), 3723)
        self.assertEqual(engine.parse_timecode("12.5"), 12.5)
        with self.assertRaises(engine.VideoError):
            engine.parse_timecode("abc")

    def test_vignette(self):
        data = engine.thumbnail(self.sample, 0.6, max_side=160)
        self.assertTrue(data.startswith(b"\x89PNG"))
        self.assertGreater(len(data), 200)

    def test_duree_source_inconnue(self):
        from dataclasses import replace

        settings = engine.VideoSettings(start=0.0, end=None)
        self.assertEqual(settings.duration(None), 0.0)
        info = replace(engine.describe(self.sample), duration=None)
        command = engine.build_command(
            info, self.path("x.mp4"), "mp4",
            engine.VideoSettings(start=1.0, end=None))
        self.assertNotIn("-t", command)

    def test_resolution_trop_grande(self):
        destination = self.path("trop-grand.mp4")
        with self.assertRaises(engine.VideoError):
            engine.convert(self.sample, destination, "mp4",
                           engine.VideoSettings(width=8000, height=8000))
        self.assertFalse(os.path.exists(destination))

    def test_estimation_par_echantillon(self):
        info = engine.describe(self.sample)
        settings = engine.VideoSettings(crf=28, speed="fast", width=160,
                                        height=120)
        destination = self.path("estimation.mp4")
        result = engine.convert(self.sample, destination, "mp4", settings)
        estimated = engine.estimate_sample(info, "mp4", settings)
        self.assertAlmostEqual(estimated / result["size"], 1.0, delta=0.15)

    def test_estimation_echantillon_copie(self):
        info = engine.describe(self.sample)
        settings = engine.VideoSettings(copy=True, audio_mode="copy")
        self.assertEqual(
            engine.estimate_sample(info, "mp4", settings),
            engine.estimate_size(info, "mp4", settings))

    def test_estimation_varie_avec_la_qualite(self):
        info = engine.describe(self.sample)
        low = engine.estimate_size(info, "mp4", engine.VideoSettings(
            crf=30, width=160, height=120))
        high = engine.estimate_size(info, "mp4", engine.VideoSettings(
            crf=18, width=160, height=120))
        self.assertGreater(low, 0)
        self.assertGreater(high, low)

    def test_commande_attendue(self):
        info = engine.describe(self.sample)
        settings = engine.VideoSettings(
            crf=25, width=160, height=120, fps=25, rotation=90, start=0.5,
            end=1.5, audio_mode="none")
        command = engine.build_command(info, self.path("x.mp4"), "mp4",
                                       settings)
        joined = " ".join(command)
        self.assertIn("scale=160:120", joined)
        self.assertIn("transpose=clock", joined)
        self.assertIn("fps=25", joined)
        self.assertIn("-crf 25", joined)
        self.assertIn("-an", joined)
        self.assertIn("-ss 0.500", joined)

    def test_conversion_mp4_avec_coupe(self):
        destination = self.path("sortie.mp4")
        settings = engine.VideoSettings(
            crf=28, speed="fast", width=160, height=120, start=0.5, end=1.5)
        result = engine.convert(self.sample, destination, "mp4", settings)
        self.assertTrue(os.path.isfile(destination))
        self.assertEqual(result["size"], os.path.getsize(destination))
        self.assertEqual((result["width"], result["height"]), (160, 120))
        self.assertLess(result["duration"], 1.6)
        output = engine.describe(destination)
        self.assertEqual((output.width, output.height), (160, 120))
        self.assertAlmostEqual(output.duration, 1.0, delta=0.4)
        self.assertTrue(output.has_audio)

    def test_conversion_mov(self):
        destination = self.path("sortie.mov")
        settings = engine.VideoSettings(crf=28, speed="fast", width=160,
                                        height=120, start=0.5, end=1.5)
        engine.convert(self.sample, destination, "mov", settings)
        self.assertTrue(os.path.isfile(destination))
        output = engine.describe(destination)
        self.assertEqual((output.width, output.height), (160, 120))
        self.assertEqual(output.container, "MOV")
        self.assertTrue(output.has_audio)

    def test_conversion_annulee(self):
        from convertia_studio.cancellation import Cancelled, CancelToken

        destination = self.path("annule.mp4")
        token = CancelToken()
        token.cancel()
        with self.assertRaises(Cancelled):
            engine.convert(self.sample, destination, "mp4",
                           engine.VideoSettings(crf=30, speed="fast"),
                           cancel=token)
        self.assertFalse(os.path.exists(destination))

    def test_conversion_sans_audio(self):
        destination = self.path("muet.mp4")
        settings = engine.VideoSettings(crf=30, speed="fast", audio_mode="none")
        engine.convert(self.sample, destination, "mp4", settings)
        output = engine.describe(destination)
        self.assertFalse(output.has_audio)

    def test_sortie_par_defaut(self):
        renamed = self.path("source.mp4")
        self.assertTrue(engine.default_output_path(renamed, "mp4")
                        .endswith("source-converti.mp4"))
        self.assertTrue(engine.default_output_path(renamed, "webm")
                        .endswith("source.webm"))

    def test_commande_metadonnees(self):
        info = engine.describe(self.sample)
        command = engine.build_command(
            info, self.path("x.mp4"), "mp4", engine.VideoSettings())
        joined = " ".join(command)
        self.assertIn("-map_metadata 0", joined)
        self.assertIn("-map_chapters 0", joined)
        command = engine.build_command(
            info, self.path("x.mp4"), "mp4",
            engine.VideoSettings(metadata=False))
        joined = " ".join(command)
        self.assertIn("-map_metadata -1", joined)
        self.assertIn("-map_chapters -1", joined)

    def test_conversion_metadonnees_et_chapitres(self):
        metadata = self.path("meta.txt")
        with open(metadata, "w", encoding="utf-8") as handle:
            handle.write(";FFMETADATA1\ntitle=Mon film\nartist=Studio\n"
                         "\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\n"
                         "title=Intro\n\n[CHAPTER]\nTIMEBASE=1/1000\n"
                         "START=1000\nEND=2000\ntitle=Suite\n")
        tagged = self.path("tagged.mp4")
        command = [
            ffmpeg_tools.require_ffmpeg(), "-hide_banner", "-loglevel", "error",
            "-y", "-i", self.sample, "-i", metadata, "-map_metadata", "1",
            "-map_chapters", "1", "-c", "copy", tagged,
        ]
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=120)
        if completed.returncode != 0:
            self.skipTest("impossible de fabriquer la vidéo avec chapitres")
        destination = self.path("avec-meta.mp4")
        settings = engine.VideoSettings(crf=30, speed="fast", width=160,
                                        height=120)
        engine.convert(tagged, destination, "mp4", settings)
        data = self._probe_metadata(destination)
        self.assertEqual(data["format"].get("tags", {}).get("title"),
                         "Mon film")
        self.assertEqual(len(data.get("chapters", [])), 2)
        stripped = self.path("sans-meta.mp4")
        engine.convert(tagged, stripped, "mp4",
                       engine.VideoSettings(crf=30, speed="fast", width=160,
                                            height=120, metadata=False))
        data = self._probe_metadata(stripped)
        self.assertIsNone(data["format"].get("tags", {}).get("title"))
        self.assertEqual(data.get("chapters", []), [])

    def _probe_metadata(self, path):
        import json

        command = [ffmpeg_tools.ffprobe(), "-v", "error", "-print_format",
                   "json", "-show_format", "-show_chapters", path]
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=60)
        return json.loads(completed.stdout or "{}")

    def test_commande_copie_flux(self):
        info = engine.describe(self.sample)
        settings = engine.VideoSettings(copy=True, audio_mode="copy")
        command = engine.build_command(info, self.path("x.mp4"), "mp4",
                                       settings)
        joined = " ".join(command)
        self.assertIn("-c:v copy", joined)
        self.assertIn("-c:a copy", joined)
        self.assertIn("-movflags +faststart", joined)
        self.assertNotIn("-crf", joined)
        self.assertNotIn("-vf", joined)
        self.assertTrue(engine.copy_compatible(info, "mp4", settings))

    def test_copie_refusee_si_transformation(self):
        info = engine.describe(self.sample)
        settings = engine.VideoSettings(copy=True, width=160, height=120)
        self.assertFalse(engine.copy_available(info, "mp4", settings))
        self.assertFalse(engine.copy_compatible(info, "mp4", settings))
        settings = engine.VideoSettings(copy=True, rotation=90)
        self.assertFalse(engine.copy_available(info, "mp4", settings))
        settings = engine.VideoSettings(copy=True, speed_factor=2.0)
        self.assertFalse(engine.copy_available(info, "mp4", settings))

    def test_copie_refusee_codec_incompatible(self):
        info = engine.describe(self.sample)
        settings = engine.VideoSettings(copy=True, audio_mode="copy")
        self.assertFalse(engine.copy_available(info, "webm", settings))
        destination = self.path("copie.webm")
        with self.assertRaises(engine.VideoError):
            engine.convert(self.sample, destination, "webm", settings)
        self.assertFalse(os.path.exists(destination))

    def test_estimation_copie(self):
        info = engine.describe(self.sample)
        size = engine.estimate_size(
            info, "mp4", engine.VideoSettings(copy=True, audio_mode="copy"))
        self.assertAlmostEqual(size / info.size, 1.0, delta=0.1)

    def test_conversion_copie_flux(self):
        destination = self.path("copie.mkv")
        settings = engine.VideoSettings(copy=True, audio_mode="copy")
        result = engine.convert(self.sample, destination, "mkv", settings)
        self.assertTrue(result["copy"])
        self.assertTrue(os.path.isfile(destination))
        output = engine.describe(destination)
        self.assertEqual((output.width, output.height), (320, 240))
        self.assertAlmostEqual(output.duration, 2.0, delta=0.3)
        self.assertTrue(output.has_audio)

    def test_conversion_copie_sans_audio(self):
        destination = self.path("copie-muet.mp4")
        settings = engine.VideoSettings(copy=True, audio_mode="none")
        engine.convert(self.sample, destination, "mp4", settings)
        self.assertFalse(engine.describe(destination).has_audio)

    def test_sortie_console_encodage(self):
        class FakeStream(io.StringIO):
            encoding = "cp1252"

            def isatty(self):
                return False

            def reconfigure(self, **kwargs):
                self.options = kwargs

        stream = FakeStream()
        with contextlib.redirect_stdout(stream), \
                contextlib.redirect_stderr(io.StringIO()):
            cli._configure_output()
        self.assertEqual(stream.options["encoding"], "utf-8")
        self.assertEqual(stream.options["errors"], "replace")

    def test_cli_copie(self):
        destination = self.path("cli-copie.mkv")
        code = cli.main(["--video", self.sample, "--copy", "-f", "mkv",
                         "-o", destination, "--force", "--quiet"])
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isfile(destination))
        with contextlib.redirect_stderr(io.StringIO()) as error:
            code = cli.main(["--video", self.sample, "--copy", "-f", "webm",
                             "-o", self.path("cli-copie.webm"), "--force"])
        self.assertEqual(code, 2)
        self.assertIn("incompatible", error.getvalue())

    def test_commande_vaapi(self):
        info = engine.describe(self.sample)
        encoder = hardware.HardwareEncoder(
            key="vaapi", label="AMD (VAAPI)", device="/dev/dri/renderD128")
        settings = engine.VideoSettings(crf=26, gpu="vaapi")
        command = engine.build_command(info, self.path("gpu.mp4"), "h265",
                                       settings, hardware=encoder)
        joined = " ".join(command)
        self.assertIn("-vaapi_device /dev/dri/renderD128", joined)
        self.assertIn("format=nv12,hwupload", joined)
        self.assertIn("-c:v hevc_vaapi", joined)
        self.assertIn("-rc_mode CQP", joined)
        self.assertIn("-qp 30", joined)
        self.assertNotIn("libx265", joined)
        self.assertNotIn("-pix_fmt", joined)
        self.assertIn("-tag:v hvc1", joined)

    def test_commande_h264_materielle(self):
        info = engine.describe(self.sample)
        encoder = hardware.HardwareEncoder(
            key="vaapi", label="AMD (VAAPI)", device="/dev/dri/renderD128")
        settings = engine.VideoSettings(crf=23, gpu="vaapi")
        command = engine.build_command(info, self.path("gpu.mp4"), "mp4",
                                       settings, hardware=encoder)
        joined = " ".join(command)
        self.assertIn("-c:v h264_vaapi", joined)
        self.assertIn("-rc_mode CQP", joined)
        self.assertIn("-qp 28", joined)
        self.assertNotIn("-tag:v hvc1", joined)
        self.assertIn("format=nv12,hwupload", joined)

    def test_qualite_materielle(self):
        self.assertEqual(engine.hardware_quality(26, "vaapi", "hevc"), 30)
        self.assertEqual(engine.hardware_quality(23, "vaapi", "h264"), 28)
        self.assertEqual(engine.hardware_quality(26, "nvenc", "hevc"), 28)
        self.assertEqual(engine.hardware_quality(50, "vaapi", "hevc"), 51)

    def test_commande_nvenc_qsv_amf(self):
        info = engine.describe(self.sample)
        expectations = {
            "nvenc": ("hevc_nvenc", "-rc constqp -qp 28"),
            "qsv": ("hevc_qsv", "-global_quality 28"),
            "amf": ("hevc_amf", "-rc cqp"),
        }
        for key, (encoder_name, option) in expectations.items():
            encoder = hardware.HardwareEncoder(key=key, label=key)
            command = engine.build_command(
                info, self.path("gpu.mp4"), "h265",
                engine.VideoSettings(crf=26, gpu=key), hardware=encoder)
            joined = " ".join(command)
            self.assertIn("-c:v " + encoder_name, joined)
            self.assertIn(option, joined)
            self.assertNotIn("libx265", joined)

    def test_resolution_hardware(self):
        settings = engine.VideoSettings(gpu="off")
        self.assertEqual(engine.resolve_hardware("h265", settings),
                         (None, None))
        encoder, warning = engine.resolve_hardware(
            "webm", engine.VideoSettings(gpu="auto"))
        self.assertIsNone(encoder)
        self.assertIn("H.264 et H.265", warning)
        with mock.patch.object(engine, "detect_hardware", return_value=()):
            encoder, warning = engine.resolve_hardware(
                "h265", engine.VideoSettings(gpu="auto"))
            self.assertIsNone(encoder)
            self.assertIn("H.265", warning)
            encoder, warning = engine.resolve_hardware(
                "mp4", engine.VideoSettings(gpu="auto"))
            self.assertIsNone(encoder)
            self.assertIn("H.264", warning)
            encoder, warning = engine.resolve_hardware(
                "h265", engine.VideoSettings(gpu="vaapi"))
            self.assertIsNone(encoder)
            self.assertIn("indisponible", warning)

    def test_repli_sur_le_processeur(self):
        encoder = hardware.HardwareEncoder(key="vaapi", label="AMD (VAAPI)",
                                           device="/dev/dri/renderD128")
        calls = []

        def fake_ffmpeg(command, **_kwargs):
            calls.append(command)
            if len(calls) == 1:
                raise ffmpeg_tools.FFmpegError("échec matériel simulé")
            with open(command[-1], "wb") as handle:
                handle.write(b"x" * 128)

        settings = engine.VideoSettings(crf=28, speed="fast", gpu="vaapi",
                                        width=160, height=120)
        with mock.patch.object(engine, "resolve_hardware",
                               return_value=(encoder, None)), \
                mock.patch.object(engine.ffmpeg_tools, "run_ffmpeg",
                                  side_effect=fake_ffmpeg):
            result = engine.convert(self.sample, self.path("repli.mp4"),
                                    "h265", settings)
        self.assertTrue(result["hardware_fallback"])
        self.assertIsNone(result["hardware"])
        self.assertEqual(result["size"], 128)
        self.assertIn("hevc_vaapi", " ".join(calls[0]))
        self.assertIn("libx265", " ".join(calls[1]))
        self.assertTrue(any("repli" in warning for warning in result["warnings"]))

    def test_benchmark_cpu_seul(self):
        info = engine.describe(self.sample)
        with mock.patch.object(engine, "detect_hardware", return_value=()):
            results = engine.benchmark(
                info, "h265", engine.VideoSettings(crf=28, speed="fast"),
                seconds=0.5)
        self.assertEqual([item["key"] for item in results], ["cpu"])
        self.assertIsNone(results[0]["error"])
        self.assertGreater(results[0]["size"], 0)
        self.assertGreater(results[0]["elapsed"], 0)

    def test_detection_sans_binaire(self):
        hardware.clear_cache()
        try:
            with mock.patch.object(hardware, "_binaries", return_value=[]):
                self.assertEqual(hardware.detect(), ())
        finally:
            hardware.clear_cache()

    def test_cli_liste_gpu(self):
        encoder = hardware.HardwareEncoder(
            key="vaapi", label="AMD (VAAPI)", device="/dev/dri/renderD128")
        stream = io.StringIO()
        with mock.patch.object(engine, "detect_hardware",
                               return_value=(encoder,)), \
                contextlib.redirect_stdout(stream):
            code = cli.main(["--list-gpu"])
        self.assertEqual(code, 0)
        self.assertIn("AMD (VAAPI)", stream.getvalue())
        self.assertIn("/dev/dri/renderD128", stream.getvalue())

    def _multi(self):
        if not self.multi:
            self.skipTest("vidéo multi-pistes indisponible")
        return engine.describe(self.multi)

    def test_pistes_multiples_detectees(self):
        info = self._multi()
        self.assertEqual(len(info.audio_tracks), 2)
        languages = [track.language for track in info.audio_tracks]
        self.assertIn(languages[0], ("fra", "fre"))
        self.assertEqual(languages[1], "eng")
        self.assertEqual(len(info.subtitle_tracks), 2)
        subtitles = [track.language for track in info.subtitle_tracks]
        self.assertIn(subtitles[0], ("fra", "fre"))
        self.assertEqual(subtitles[1], "eng")
        self.assertTrue(info.audio_tracks[0].default)

    def test_piste_audio_par_defaut_et_disposition(self):
        from dataclasses import replace

        info = self._multi()
        tracks = [replace(track, default=(position == 1),
                          forced=(position == 1))
                  for position, track in enumerate(info.audio_tracks)]
        info = replace(info, audio_tracks=tracks)
        settings = engine.VideoSettings()
        selected = engine.selected_audio_tracks(info, settings)
        self.assertEqual([track.index for track in selected], [1])
        command = engine.build_command(
            info, self.path("defaut.mp4"), "mp4", settings, hardware=None)
        joined = " ".join(command)
        self.assertIn("-map 0:a:1", joined)
        self.assertIn("-disposition:a:0 default", joined)
        self.assertIn("-disposition:a:0 forced", joined)
        # source sans drapeau default : la première piste reste choisie
        plain = replace(info, audio_tracks=[
            replace(track, default=False, forced=False)
            for track in info.audio_tracks])
        self.assertEqual(
            [track.index for track in engine.selected_audio_tracks(
                plain, engine.VideoSettings())], [0])

    def test_commande_pistes_multiples(self):
        info = self._multi()
        settings = engine.VideoSettings(
            audio_tracks=(0, 1), subtitle_tracks=(0, 1), crf=28)
        command = engine.build_command(
            info, self.path("multi.mp4"), "mp4", settings)
        joined = " ".join(command)
        self.assertIn("-map 0:a:0", joined)
        self.assertIn("-map 0:a:1", joined)
        self.assertIn("-map 0:s:0", joined)
        self.assertIn("-map 0:s:1", joined)
        self.assertIn("-c:s mov_text", joined)
        self.assertTrue(engine.audio_tracks_copy_supported(
            info, formats.get_format("mkv"), settings))

    def test_conversion_mp4_multi_pistes(self):
        info = self._multi()
        destination = self.path("multi.mp4")
        settings = engine.VideoSettings(
            audio_tracks=(0, 1), subtitle_tracks=(0, 1), crf=30,
            speed="fast", width=160, height=120)
        engine.convert(info.path, destination, "mp4", settings)
        data = self._probe_streams(destination)
        codecs = [(stream["codec_type"], stream["codec_name"])
                  for stream in data["streams"]]
        self.assertEqual(sum(1 for kind, _ in codecs if kind == "audio"), 2)
        self.assertEqual(sum(1 for kind, name in codecs
                             if kind == "subtitle" and name == "mov_text"), 2)

    def test_conversion_webm_sous_titres(self):
        info = self._multi()
        destination = self.path("multi.webm")
        settings = engine.VideoSettings(
            audio_tracks=(0, 1), subtitle_tracks=(0, 1), crf=35,
            speed="fast", width=160, height=120)
        engine.convert(info.path, destination, "webm", settings)
        data = self._probe_streams(destination)
        self.assertEqual(sum(1 for stream in data["streams"]
                             if stream["codec_name"] == "webvtt"), 2)

    def test_copie_toutes_pistes(self):
        info = self._multi()
        destination = self.path("multi-copie.mkv")
        settings = engine.VideoSettings(
            copy=True, audio_mode="copy", audio_tracks=(0, 1),
            subtitle_tracks=(0, 1))
        engine.convert(info.path, destination, "mkv", settings)
        data = self._probe_streams(destination)
        self.assertEqual(sum(1 for stream in data["streams"]
                             if stream["codec_type"] == "audio"), 2)
        self.assertEqual(sum(1 for stream in data["streams"]
                             if stream["codec_type"] == "subtitle"), 2)

    def test_cli_pistes_audio_et_sous_titres(self):
        self._multi()
        destination = self.path("cli-multi.mp4")
        code = cli.main(["--video", self.multi, "-f", "mp4",
                         "--all-audio", "--all-subs", "--resize", "160x120",
                         "-o", destination, "--force", "--quiet"])
        self.assertEqual(code, 0)
        data = self._probe_streams(destination)
        self.assertEqual(sum(1 for stream in data["streams"]
                             if stream["codec_type"] == "audio"), 2)
        self.assertEqual(sum(1 for stream in data["streams"]
                             if stream["codec_type"] == "subtitle"), 2)

    def test_sous_titres_image_ignores_en_mp4(self):
        from dataclasses import replace

        info = self._multi()
        info = replace(info, subtitle_tracks=[engine.SubtitleTrack(
            index=0, codec="hdmv_pgs_subtitle", language="fra")])
        settings = engine.VideoSettings(subtitle_tracks=(0,))
        tracks, codec, warnings = engine.subtitle_plan(info, "mp4", settings)
        self.assertEqual(tracks, [])
        self.assertIsNone(codec)
        self.assertTrue(warnings)

    def _probe_streams(self, path):
        command = [ffmpeg_tools.ffprobe(), "-v", "error", "-print_format",
                   "json", "-show_streams", path]
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=60)
        return json.loads(completed.stdout or "{}")

    def test_copie_audio_selon_conteneur(self):
        info = engine.describe(self.sample)
        self.assertTrue(engine.audio_copy_supported(
            info, formats.get_format("mp4")))
        self.assertFalse(engine.audio_copy_supported(
            info, formats.get_format("webm")))


if __name__ == "__main__":
    unittest.main()
