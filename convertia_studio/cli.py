"""Interface en ligne de commande de Convertia Studio.

    python3 -m convertia_studio projet.aup4                  # → projet.mp4
    python3 -m convertia_studio projet.aup4 -f flac
    python3 -m convertia_studio chant.mp3 -f opus -b 128k
    python3 -m convertia_studio --list-formats
"""

from __future__ import annotations

import argparse
import os
import re
import sys

from . import APP_NAME, APP_TAGLINE, __version__, ffmpeg_tools
from . import jobs
from .audio import effects, formats
from .image import engine as image_engine
from .image import formats as image_formats
from .video import engine as video_engine
from .video import formats as video_formats


def _positive_float(text):
    try:
        value = float(text)
    except (TypeError, ValueError) as error:
        raise argparse.ArgumentTypeError(
            "nombre positif attendu, reçu %r" % text) from error
    if value != value or value in (float("inf"), float("-inf")) or value <= 0:
        raise argparse.ArgumentTypeError(
            "la valeur doit être un nombre positif (reçu %r)" % text)
    return value


def _fps_type(text):
    try:
        value = int(text)
    except (TypeError, ValueError) as error:
        raise argparse.ArgumentTypeError(
            "fréquence entière attendue, reçu %r" % text) from error
    if not 1 <= value <= 240:
        raise argparse.ArgumentTypeError(
            "la fréquence doit être comprise entre 1 et 240 i/s")
    return value


def build_parser():
    parser = argparse.ArgumentParser(
        prog="convertia_studio",
        description="%s — %s" % (APP_NAME, APP_TAGLINE),
        epilog="Sources acceptées : projets Audacity (.aup3/.aup4, y compris "
               "*unsaved), fichiers audio courants (wav, mp3, m4a, flac…), "
               "images (png, jpg, webp, avif, tiff, bmp) et vidéos (mp4, "
               "mkv, webm, mov, avi…) avec --video.")
    parser.add_argument("source", nargs="?",
                        help="fichier à convertir (projet Audacity, audio ou image)")
    parser.add_argument("-o", "--output", metavar="FICHIER",
                        help="fichier de sortie (défaut : <source>.<format>)")
    parser.add_argument("-f", "--format", metavar="FORMAT",
                        help="format de sortie audio (%s) ou image (%s)"
                             % (", ".join(formats.FORMAT_KEYS),
                                ", ".join(image_formats.FORMAT_KEYS)))
    parser.add_argument("-b", "--bitrate", metavar="DÉBIT",
                        help="débit pour les formats audio compressés (ex. 192k)")
    parser.add_argument("--depth", default=None,
                        choices=[value for _, value in formats.DEPTH_CHOICES],
                        help="profondeur PCM pour wav/aiff (16, 24 ou 32f)")
    parser.add_argument("--sample-rate", type=int, metavar="HZ",
                        help="fréquence de sortie (par défaut celle de la source)")
    parser.add_argument("--mono", action="store_true", help="mixe en un canal")
    parser.add_argument("-Q", "--quality", type=int, metavar="1-100",
                        help="qualité des images compressées (jpeg, webp, heic, avif)")
    parser.add_argument("--resize", metavar="LxH",
                        help="redimensionne l'image : 1920x1080, 1280x ou x720 "
                             "ou 50%%")
    parser.add_argument("--crop", metavar="X,Y,L,H",
                        help="recadre l'image (position et taille en pixels)")
    parser.add_argument("--rotate", type=float, default=0.0, metavar="DEGRÉS",
                        help="rotation horaire de l'image")
    parser.add_argument("--flip-h", action="store_true",
                        help="miroir horizontal de l'image")
    parser.add_argument("--flip-v", action="store_true",
                        help="miroir vertical de l'image")
    parser.add_argument("--video", action="store_true",
                        help="traite la source comme une vidéo (sinon un MP4 "
                             "est lu comme un fichier audio)")
    parser.add_argument("--crf", type=int, metavar="16-45",
                        help="qualité vidéo (plus bas = meilleur)")
    parser.add_argument("--video-speed", choices=tuple(video_engine.SPEED_PRESETS),
                        help="vitesse d'encodage vidéo (fast, balanced, quality)")
    parser.add_argument("--start", metavar="TEMPS",
                        help="début de l'extrait (secondes ou mm:ss)")
    parser.add_argument("--end", metavar="TEMPS",
                        help="fin de l'extrait (secondes ou mm:ss)")
    parser.add_argument("--fps", type=_fps_type, metavar="IMAGES/S",
                        help="fréquence d'images de sortie (1 à 240)")
    parser.add_argument("--speed", type=_positive_float, metavar="FACTEUR",
                        help="vitesse de lecture positive (0.5, 1.5, 2…) ; "
                             "en audio, change le tempo sans la hauteur")
    parser.add_argument("--fade-in", type=_positive_float, metavar="SECONDES",
                        help="fondu d'entrée audio (secondes)")
    parser.add_argument("--fade-out", type=_positive_float, metavar="SECONDES",
                        help="fondu de sortie audio (secondes)")
    parser.add_argument("--normalize", nargs="?", const="-16",
                        metavar="LUFS",
                        help="normalise la loudness audio (EBU R128) vers la "
                             "cible en LUFS (défaut : -16)")
    parser.add_argument("--bass", type=float, metavar="DB",
                        help="gain des graves audio en dB (-12 à +12)")
    parser.add_argument("--treble", type=float, metavar="DB",
                        help="gain des aigus audio en dB (-12 à +12)")
    parser.add_argument("--fill", action="store_true",
                        help="remplir le cadre vidéo en rognant les bords")
    parser.add_argument("--no-audio", action="store_true",
                        help="supprime les pistes audio vidéo")
    parser.add_argument("--audio-tracks", metavar="LISTE",
                        help="pistes audio à garder (ex. 0,2 ; défaut : 0)")
    parser.add_argument("--all-audio", action="store_true",
                        help="garde toutes les pistes audio")
    parser.add_argument("--sub-tracks", metavar="LISTE",
                        help="pistes de sous-titres à garder (ex. 0,1)")
    parser.add_argument("--all-subs", action="store_true",
                        help="garde tous les sous-titres")
    parser.add_argument("--copy", action="store_true",
                        help="copier les flux sans réencodage (remux) ; "
                             "incompatible avec les transformations")
    parser.add_argument("--audio-copy", action="store_true",
                        help="copie la piste audio sans réencodage")
    parser.add_argument("--audio-bitrate", metavar="DÉBIT",
                        help="débit audio vidéo (ex. 192k)")
    parser.add_argument("--info", action="store_true",
                        help="affiche les informations sur la source et s'arrête")
    parser.add_argument("--list-formats", action="store_true",
                        help="liste les formats audio de sortie disponibles")
    parser.add_argument("--list-image-formats", action="store_true",
                        help="liste les formats d'image de sortie disponibles")
    parser.add_argument("--list-video-formats", action="store_true",
                        help="liste les formats vidéo de sortie disponibles")
    parser.add_argument("--gpu", default="off",
                        choices=("off", "auto", "vaapi", "nvenc", "qsv", "amf"),
                        help="accélération H.264/H.265 matérielle (auto ou "
                             "backend)")
    parser.add_argument("--list-gpu", action="store_true",
                        help="liste les encodeurs matériels détectés")
    parser.add_argument("--benchmark", action="store_true",
                        help="compare le processeur et les encodeurs "
                             "matériels sur un court extrait")
    parser.add_argument("--diagnostic", action="store_true",
                        help="affiche un rapport de diagnostic et s'arrête")
    parser.add_argument("--check-update", action="store_true",
                        help="vérifie la dernière version publiée sur GitHub")
    parser.add_argument("--strip-metadata", action="store_true",
                        help="ne recopie ni tags, ni EXIF, ni chapitres")
    parser.add_argument("--strip-gps", action="store_true",
                        help="retire la position GPS des images "
                             "(EXIF/XMP)")
    parser.add_argument("-q", "--quiet", action="store_true",
                        help="n'affiche pas la progression")
    parser.add_argument("--force", action="store_true",
                        help="écrase la sortie si elle existe déjà")
    parser.add_argument("--version", action="version",
                        version="%s %s" % (APP_NAME, __version__))
    return parser


def _configure_output():
    """Évite les erreurs d'encodage de la console (Windows cp1252).

    Les écarts de poids utilisent « − » et « ≈ », absents de cp1252.  Sur un
    terminal on garde l'encodage local en remplaçant seulement les caractères
    impossibles ; sur une sortie redirigée (pipe, fichier) on passe en UTF-8.
    """
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        try:
            if stream.isatty():
                stream.reconfigure(errors="replace")
            else:
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            pass


def main(argv=None):
    _configure_output()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_formats:
        _print_formats()
        return 0
    if args.list_image_formats:
        _print_image_formats()
        return 0
    if args.list_video_formats:
        _print_video_formats()
        return 0
    if args.list_gpu:
        _print_gpu()
        return 0
    if args.diagnostic:
        from . import diagnostic

        print(diagnostic.report())
        return 0
    if args.check_update:
        from . import update

        try:
            available, release = update.check()
        except update.UpdateError as error:
            print("erreur : %s" % error, file=sys.stderr)
            return 1
        if available:
            print("Nouvelle version disponible : %s (actuelle : %s)"
                  % (release.tag, __version__))
        else:
            print("Vous utilisez la dernière version (%s)." % __version__)
        print(release.url)
        return 0
    if not args.source:
        parser.print_help()
        return 2

    if args.benchmark and not args.video:
        print("erreur : --benchmark nécessite --video", file=sys.stderr)
        return 2
    if args.video:
        return _convert_video(args)

    if image_engine.is_image(args.source):
        return _convert_image(args)

    if args.format:
        if args.format not in formats.FORMAT_KEYS:
            print("erreur : format inconnu %r (voir --list-formats)" % args.format,
                  file=sys.stderr)
            return 2
        format_key = args.format
    else:
        format_key = formats.guess_format(args.output) if args.output else "mp4"

    fmt = formats.get_format(format_key)
    try:
        start = effects.parse_time(args.start, 0.0)
        end = effects.parse_time(args.end, None)
    except effects.TreatmentError as error:
        print("erreur : %s" % error, file=sys.stderr)
        return 2
    options = {
        "bitrate": args.bitrate or fmt.default_bitrate,
        "depth": args.depth or "24",
        "sample_rate": args.sample_rate,
        "mono": args.mono,
        "metadata": not args.strip_metadata,
        "start": start,
        "end": end,
        "fade_in": args.fade_in or 0.0,
        "fade_out": args.fade_out or 0.0,
        "normalize": args.normalize,
        "tempo": args.speed or 1.0,
        "bass_db": args.bass or 0.0,
        "treble_db": args.treble or 0.0,
    }

    try:
        info = jobs.describe(args.source)
    except jobs.ConvertError as error:
        print("erreur : %s" % error, file=sys.stderr)
        return 1

    print("%s · %s · %s · %s" % (info.kind_label, info.title,
                                 info.duration_label,
                                 (fmt.label)))
    for line in info.details:
        print("  " + line)
    _print_warnings(info.warnings)

    if args.info:
        return 0

    output = args.output or jobs.default_output_path(info.path, format_key)
    if os.path.exists(output) and not args.force:
        print("erreur : %s existe déjà (utiliser --force pour l'écraser)" % output,
              file=sys.stderr)
        return 2

    try:
        result = jobs.convert(args.source, output, format_key, options,
                              progress=_progress_printer(args.quiet))
    except jobs.ConvertError as error:
        print("\nerreur : %s" % error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\ninterrompu", file=sys.stderr)
        return 130

    _print_warnings(result["warnings"])
    print("OK : %s (%s · %s · %.1f Mio · %.1f s)"
          % (result["path"], result["format"].label,
             jobs.format_duration(result["duration"] or 0),
             result["size"] / (1024 * 1024), result["elapsed"]))
    return 0


def _convert_image(args):
    """Parcourt le mode image de la ligne de commande."""
    try:
        info = image_engine.describe(args.source)
    except image_engine.ImageError as error:
        print("erreur : %s" % error, file=sys.stderr)
        return 1

    print("Image · %s" % info.title)
    for line in info.details:
        print("  " + line)
    _print_warnings(info.warnings)
    if args.info:
        return 0

    format_key = args.format or image_formats.guess_format(args.output) or "jpeg"
    if format_key not in image_formats.FORMAT_KEYS:
        print("erreur : format image inconnu %r (voir --list-image-formats)"
              % format_key, file=sys.stderr)
        return 2
    image_format = image_formats.get_format(format_key)
    if not image_engine.output_supported(format_key):
        print("erreur : %s n'est pas disponible avec cette version de Pillow"
              % image_format.label, file=sys.stderr)
        return 2

    try:
        crop = _parse_crop(args.crop)
        width, height = _parse_resize(args.resize, info, crop)
    except ValueError as error:
        print("erreur : %s" % error, file=sys.stderr)
        return 2

    quality = image_format.default_quality if args.quality is None else args.quality
    if not 1 <= quality <= 100:
        print("erreur : la qualité doit être comprise entre 1 et 100",
              file=sys.stderr)
        return 2

    settings = image_engine.ImageSettings(
        crop=crop, width=width, height=height, angle=args.rotate,
        flip_h=args.flip_h, flip_v=args.flip_v, quality=quality,
        keep_metadata=not args.strip_metadata, strip_gps=args.strip_gps)
    output = args.output or image_engine.default_output_path(
        info.path, format_key)
    if os.path.exists(output) and not args.force:
        print("erreur : %s existe déjà (utiliser --force pour l'écraser)"
              % output, file=sys.stderr)
        return 2

    try:
        result = image_engine.convert(
            info.path, output, format_key, settings,
            progress=_progress_printer(args.quiet))
    except image_engine.ImageError as error:
        print("\nerreur : %s" % error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\ninterrompu", file=sys.stderr)
        return 130

    _print_warnings(result["warnings"])
    delta = " · " + image_engine.delta_label(result["source_size"],
                                             result["size"])
    print("OK : %s (%s · %d × %d px · %s%s · %.2f s)"
          % (result["path"], result["format"].label, result["width"],
             result["height"], image_engine.human_size(result["size"]), delta,
             result["elapsed"]))
    return 0


def _track_indices(text, total, label):
    if not text:
        return None if label == "audio" else ()
    if total <= 0:
        raise ValueError("aucune piste %s dans ce fichier" % label)
    indices = []
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            index = int(part)
        except ValueError as error:
            raise ValueError("piste %s invalide : %r" % (label, part)) from error
        if not 0 <= index < total:
            raise ValueError("piste %s %d hors limites (0 à %d)"
                             % (label, index, total - 1))
        if index not in indices:
            indices.append(index)
    return tuple(indices)


def _parse_crop(text):
    if not text:
        return None
    parts = [part.strip() for part in text.replace(";", ",").split(",")]
    if len(parts) != 4:
        raise ValueError("recadrage attendu sous la forme X,Y,LARGEUR,HAUTEUR")
    try:
        x, y, width, height = (int(float(part)) for part in parts)
    except ValueError as error:
        raise ValueError("recadrage invalide : %r" % text) from error
    if width <= 0 or height <= 0:
        raise ValueError("la largeur et la hauteur du recadrage doivent être "
                         "positives")
    return max(0, x), max(0, y), width, height


def _parse_resize(text, info, crop):
    if not text:
        return None, None
    text = text.strip()
    base_width, base_height = info.width, info.height
    if crop:
        base_width, base_height = crop[2], crop[3]
    if text.endswith("%"):
        try:
            factor = float(text[:-1])
        except ValueError as error:
            raise ValueError("pourcentage invalide : %r" % text) from error
        if factor <= 0:
            raise ValueError("le pourcentage doit être positif")
        return (max(1, round(base_width * factor / 100.0)),
                max(1, round(base_height * factor / 100.0)))
    match = re.fullmatch(r"(\d*)\s*[x×]\s*(\d*)", text)
    if match and (match.group(1) or match.group(2)):
        width = int(match.group(1)) if match.group(1) else None
        height = int(match.group(2)) if match.group(2) else None
        if (width is not None and width <= 0) or (
                height is not None and height <= 0):
            raise ValueError("les dimensions doivent être positives")
        return width, height
    if text.isdigit() and int(text) > 0:
        return int(text), None
    raise ValueError("redimensionnement invalide : %r (ex. 1920x1080, 50%%)"
                     % text)


def _convert_video(args):
    """Convertit une vidéo (mode --video)."""
    try:
        info = video_engine.describe(args.source)
    except video_engine.VideoError as error:
        print("erreur : %s" % error, file=sys.stderr)
        return 1

    print("Vidéo · %s" % info.title)
    for line in info.details:
        print("  " + line)
    _print_warnings(info.warnings)
    if args.info:
        return 0

    format_key = (args.format
                  or (video_formats.guess_format(args.output)
                      if args.output else None)
                  or ("h265" if args.benchmark else "mp4"))
    if format_key not in video_formats.FORMAT_KEYS:
        print("erreur : format vidéo inconnu %r (voir --list-video-formats)"
              % format_key, file=sys.stderr)
        return 2
    video_format = video_formats.get_format(format_key)
    if not args.copy and not video_engine.format_supported(format_key):
        print("erreur : l'encodeur %s est absent de ffmpeg"
              % video_format.video_codec, file=sys.stderr)
        return 2

    try:
        start = video_engine.parse_timecode(args.start, 0.0) or 0.0
        end = video_engine.parse_timecode(args.end, None)
        width, height = _parse_resize(args.resize, info, None)
    except (video_engine.VideoError, ValueError) as error:
        print("erreur : %s" % error, file=sys.stderr)
        return 2
    if info.duration and start >= info.duration:
        print("erreur : le début de l'extrait dépasse la durée (%.1f s)"
              % info.duration, file=sys.stderr)
        return 2
    if end is not None and end <= start:
        print("erreur : la fin de l'extrait doit suivre le début", file=sys.stderr)
        return 2
    if width and not height and info.width:
        height = max(2, round(width * info.height / info.width))
    elif height and not width and info.height:
        width = max(2, round(height * info.width / info.height))
    if args.rotate and int(args.rotate) % 90:
        print("erreur : la rotation vidéo doit être un multiple de 90°",
              file=sys.stderr)
        return 2

    crf = args.crf if args.crf is not None else video_format.default_crf
    if not video_format.crf_min <= crf <= video_format.crf_max:
        print("erreur : le CRF doit être compris entre %d et %d pour %s"
              % (video_format.crf_min, video_format.crf_max,
                 video_format.label), file=sys.stderr)
        return 2
    try:
        audio_tracks = _track_indices(args.audio_tracks,
                                      len(info.audio_tracks), "audio")
        subtitle_tracks = _track_indices(args.sub_tracks,
                                         len(info.subtitle_tracks),
                                         "sous-titres")
    except ValueError as error:
        print("erreur : %s" % error, file=sys.stderr)
        return 2
    if args.all_audio:
        audio_tracks = tuple(range(len(info.audio_tracks)))
    if args.all_subs:
        subtitle_tracks = tuple(range(len(info.subtitle_tracks)))

    audio_mode = "none" if args.no_audio else (
        "copy" if (args.audio_copy or args.copy) else "auto")
    settings = video_engine.VideoSettings(
        crf=crf, speed=args.video_speed or "balanced", width=width,
        height=height, fill=args.fill, fps=args.fps,
        rotation=int(args.rotate or 0), speed_factor=float(args.speed or 1.0),
        start=start, end=end, audio_mode=audio_mode,
        audio_bitrate=args.audio_bitrate or video_format.default_audio_bitrate,
        copy=args.copy, gpu=args.gpu,
        metadata=not args.strip_metadata,
        audio_tracks=audio_tracks, subtitle_tracks=subtitle_tracks)
    if audio_mode == "copy" and abs(settings.speed_factor - 1.0) > 1e-6:
        print("erreur : --audio-copy est incompatible avec --speed",
              file=sys.stderr)
        return 2
    if args.copy:
        transforms = []
        if args.resize:
            transforms.append("--resize")
        if args.fps:
            transforms.append("--fps")
        if int(args.rotate or 0) % 360:
            transforms.append("--rotate")
        if args.fill:
            transforms.append("--fill")
        if abs(float(args.speed or 1.0) - 1.0) > 1e-6:
            transforms.append("--speed")
        if args.crf is not None:
            transforms.append("--crf")
        if args.video_speed:
            transforms.append("--video-speed")
        if args.audio_bitrate:
            transforms.append("--audio-bitrate")
        if transforms:
            print("erreur : --copy est incompatible avec %s"
                  % ", ".join(transforms), file=sys.stderr)
            return 2
        if not video_engine.copy_compatible(info, format_key, settings):
            print("erreur : copie sans réencodage impossible (codec %s ou "
                  "audio %s incompatible avec %s)"
                  % (info.video_codec, info.audio_codec or "absent",
                     video_format.label), file=sys.stderr)
            return 2

    if args.benchmark:
        try:
            results = video_engine.benchmark(
                info, format_key, settings,
                on_step=None if args.quiet else
                lambda message: print(message))
        except KeyboardInterrupt:
            print("\ninterrompu", file=sys.stderr)
            return 130
        _print_benchmark(results)
        return 0

    output = args.output or video_engine.default_output_path(info.path,
                                                            format_key)
    if os.path.exists(output) and not args.force:
        print("erreur : %s existe déjà (utiliser --force pour l'écraser)"
              % output, file=sys.stderr)
        return 2

    try:
        result = video_engine.convert(
            info.path, output, format_key, settings,
            progress=_progress_printer(args.quiet))
    except video_engine.VideoError as error:
        print("\nerreur : %s" % error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\ninterrompu", file=sys.stderr)
        return 130

    _print_warnings(result["warnings"])
    delta = " · " + image_engine.delta_label(result["source_size"],
                                             result["size"])
    if result["copy"]:
        mode = ", copie de flux"
    elif result.get("hardware_fallback"):
        mode = ", repli processeur"
    elif result.get("hardware"):
        mode = ", " + (result.get("hardware_label") or result["hardware"])
    else:
        mode = ""
    print("OK : %s (%s%s · %d × %d px · %s · %s%s · %.1f s)"
          % (result["path"], result["format"].label, mode,
             result["width"], result["height"],
             video_engine.format_duration(result["duration"]),
             image_engine.human_size(result["size"]), delta,
             result["elapsed"]))
    return 0


def _print_gpu():
    encoders = video_engine.detect_hardware()
    if not encoders:
        print("Aucun encodeur H.265 matériel utilisable.")
        print("Le processeur reste disponible pour toutes les conversions.")
        return
    print("Encodeurs matériels détectés :")
    for encoder in encoders:
        codecs = " / ".join(video_engine.hardware_codec_label(codec)
                            for codec in encoder.codecs)
        detail = " · %s" % encoder.device if encoder.device else ""
        print("  %-22s %-12s%s" % (encoder.label, codecs, detail))
    print("Backend automatique : %s" % encoders[0].label)


def _print_benchmark(results):
    if not results:
        print("Aucun résultat de benchmark.")
        return
    cpu = next((item for item in results if item["key"] == "cpu"), None)
    duration = results[0]["duration"]
    print("Benchmark %s · extrait %.1f s"
          % (results[0].get("format", "vidéo"), duration))
    print("%-24s %9s %11s %10s" % ("ENCODEUR", "TEMPS", "POIDS", "VS CPU"))
    for item in results:
        if item["error"]:
            print("%-24s échec : %s"
                  % (item["label"], item["error"].splitlines()[0][:60]))
            continue
        weight = image_engine.human_size(item["size"])
        if cpu and cpu["elapsed"] and cpu["size"] and item is not cpu:
            speed = cpu["elapsed"] / item["elapsed"]
            size = "%.0f %%" % (100.0 * item["size"] / cpu["size"])
            comparison = "×%.1f · %s" % (speed, size)
        else:
            comparison = "référence"
        print("%-24s %8.2f s %11s %10s"
              % (item["label"], item["elapsed"], weight, comparison))
    print("Le poids du GPU peut être plus élevé à qualité comparable.")


def _print_video_formats():
    print("%-8s %-12s %-8s %s" % ("CLÉ", "FORMAT", "EXT.", "DESCRIPTION"))
    for fmt in video_formats.FORMATS:
        state = "" if video_engine.format_supported(
            fmt.key) else "  (encodeur absent)"
        print("%-8s %-12s %-8s %s%s" % (fmt.key, fmt.label, fmt.extension,
                                        fmt.description, state))


def _print_image_formats():
    print("%-8s %-10s %-8s %s" % ("CLÉ", "FORMAT", "EXT.", "DESCRIPTION"))
    for fmt in image_formats.FORMATS:
        print("%-8s %-10s %-8s %s" % (fmt.key, fmt.label, fmt.extension,
                                      fmt.description))


def _print_formats():
    print("%-8s %-14s %-8s %s" % ("CLÉ", "FORMAT", "EXT.", "DESCRIPTION"))
    for fmt in formats.FORMATS:
        print("%-8s %-14s %-8s %s" % (fmt.key, fmt.label, fmt.extension,
                                      fmt.description))
    version = ffmpeg_tools.version()
    print("\nffmpeg : %s" % (version or "introuvable"))


def _print_warnings(warnings):
    for warning in warnings:
        print("attention : %s" % warning)


def _progress_printer(quiet):
    if quiet:
        return None
    state = {"last": -1}

    def report(fraction, message):
        percent = int(max(0.0, min(1.0, fraction)) * 100)
        if percent != state["last"]:
            state["last"] = percent
            sys.stderr.write("\r  %3d %%  %-44s" % (percent, message[:44]))
            sys.stderr.flush()
            if percent >= 100:
                sys.stderr.write("\n")
    return report


if __name__ == "__main__":
    sys.exit(main())
