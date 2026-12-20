"""Moteur vidéo : analyse, vignette, estimation et encodage via ffmpeg."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from dataclasses import dataclass, field, replace

from .. import ffmpeg_tools
from ..cancellation import Cancelled, is_cancelled
from ..image.engine import human_size
from ..paths import same_path
from ..space import SpaceError, cleanup_temporary, ensure_space
from ..wakelock import keep_awake
from . import formats, hardware as hardware_mod

SPEED_PRESETS = {
    # clé -> (libellé, preset x264/x265, cpu-used VP9)
    "fast": ("Rapide", "veryfast", 4),
    "balanced": ("Équilibré", "medium", 2),
    "quality": ("Qualité", "slow", 0),
}

class VideoError(Exception):
    """Erreur de traitement vidéo (message destiné à l'utilisateur)."""


#: Codecs de sous-titres image (non convertibles en texte).
BITMAP_SUBTITLES = ("hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle",
                    "xsub", "dvb_teletext")


@dataclass
class AudioTrack:
    """Une piste audio du fichier source."""

    index: int
    codec: str | None
    channels: int | None
    bitrate: int | None
    language: str | None = None
    title: str | None = None
    default: bool = False
    forced: bool = False

    @property
    def label(self):
        parts = [(self.codec or "?").upper()]
        if self.channels:
            parts.append("%d canal%s" % (self.channels,
                                         "x" if self.channels > 1 else ""))
        if self.language:
            parts.append(self.language)
        if self.title:
            parts.append(self.title)
        if self.forced:
            parts.append("forcé")
        if self.default:
            parts.append("défaut")
        return " · ".join(parts)


@dataclass
class SubtitleTrack:
    """Une piste de sous-titres du fichier source."""

    index: int
    codec: str | None
    language: str | None = None
    title: str | None = None
    default: bool = False
    forced: bool = False

    @property
    def bitmap(self):
        return (self.codec or "") in BITMAP_SUBTITLES

    @property
    def label(self):
        parts = [(self.codec or "?").upper()]
        if self.language:
            parts.append(self.language)
        if self.title:
            parts.append(self.title)
        if self.forced:
            parts.append("forcé")
        if self.default:
            parts.append("défaut")
        if self.bitmap:
            parts.append("image")
        return " · ".join(parts)


@dataclass
class VideoInfo:
    path: str
    duration: float | None
    width: int
    height: int
    fps: float | None
    video_codec: str
    audio_codec: str | None
    audio_channels: int | None
    audio_bitrate: int | None
    bit_rate: int | None
    size: int
    container: str
    has_audio: bool
    rotation: int = 0
    audio_tracks: list = field(default_factory=list)
    subtitle_tracks: list = field(default_factory=list)
    details: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def title(self):
        return os.path.basename(self.path)

    @property
    def kind_label(self):
        return "Vidéo"

    @property
    def dimensions(self):
        return "%d × %d px" % (self.width, self.height)

    @property
    def fps_label(self):
        if not self.fps:
            return "i/s inconnues"
        return ("%.2f" % self.fps).rstrip("0").rstrip(".") + " i/s"

    @property
    def duration_label(self):
        return format_duration(self.duration)

    @property
    def size_label(self):
        return human_size(self.size)


@dataclass
class VideoSettings:
    """Réglages d'encodage vidéo."""

    crf: int = 23
    speed: str = "balanced"          # fast / balanced / quality
    width: int | None = None         # cadre cible exact
    height: int | None = None
    fill: bool = False               # remplir le cadre (rogner) au lieu de letterbox
    fps: int | None = None
    rotation: int = 0                # 0 / 90 / 180 / 270 (horaire)
    speed_factor: float = 1.0        # 0.5 / 1 / 1.5 / 2
    start: float = 0.0
    end: float | None = None
    audio_mode: str = "auto"         # auto / copy / none
    audio_bitrate: str | None = None
    audio_tracks: tuple | None = None   # None = première piste
    subtitle_tracks: tuple = ()         # indices relatifs (0:s:n)
    copy: bool = False               # remux sans réencodage
    gpu: str = "off"                 # off / auto / vaapi / nvenc / qsv / amf
    metadata: bool = True            # métadonnées et chapitres

    def duration(self, source_duration):
        """Durée produite, en secondes (coupe et vitesse comprises)."""
        start = max(0.0, float(self.start or 0.0))
        if self.end is not None:
            end = float(self.end)
        elif source_duration:
            end = float(source_duration)
        else:
            # Durée source inconnue et pas de fin imposée : on ne peut pas
            # l'estimer ; l'encodage se fera jusqu'à la fin du fichier.
            return 0.0
        if source_duration:
            end = min(end, source_duration)
        length = max(0.0, end - start)
        factor = self.speed_factor or 1.0
        return length / factor


def format_duration(seconds):
    """« 2 min 14 s », « 45 s » ou « 1,5 s » sous 10 secondes."""
    if seconds is None:
        return "durée inconnue"
    seconds = max(0.0, float(seconds))
    rounded = round(seconds, 1)
    if rounded < 10.0:
        return ("%.1f s" % rounded).replace(".", ",")
    total = int(round(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return "%d h %02d min" % (hours, minutes)
    if minutes:
        return "%d min %02d s" % (minutes, secs)
    return "%d s" % secs


def timecode(seconds):
    """« 01:23 » ou « 1:02:03 », pour les repères de lecture."""
    if seconds is None:
        return "—"
    seconds = max(0, int(round(seconds)))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return "%d:%02d:%02d" % (hours, minutes, secs)
    return "%02d:%02d" % (minutes, secs)


def parse_timecode(text, default=None):
    """Lit « 83 », « 1:23 » ou « 1:02:03 » et retourne des secondes."""
    if text is None:
        return default
    text = str(text).strip().replace(",", ".")
    if not text:
        return default
    parts = text.split(":")
    try:
        values = [float(part) for part in parts]
    except ValueError as error:
        raise VideoError("temps invalide : %r" % text) from error
    if len(values) == 1:
        return values[0]
    if len(values) == 2:
        return values[0] * 60 + values[1]
    if len(values) == 3:
        return values[0] * 3600 + values[1] * 60 + values[2]
    raise VideoError("temps invalide : %r" % text)


def _fraction(text):
    if not text:
        return None
    try:
        if "/" in text:
            numerator, denominator = text.split("/", 1)
            denominator = float(denominator)
            return float(numerator) / denominator if denominator else None
        return float(text)
    except (TypeError, ValueError):
        return None


def _rotation_of(stream):
    try:
        for side in stream.get("side_data_list", []) or []:
            if "rotation" in side:
                return int(round(float(side["rotation"])))
    except (TypeError, ValueError):
        pass
    try:
        return int(round(float(stream.get("tags", {}).get("rotate", 0))))
    except (TypeError, ValueError):
        return 0


def _probe_command():
    binary = ffmpeg_tools.ffprobe()
    if binary is None:
        raise VideoError("ffprobe est introuvable ou inutilisable : installe "
                         "ffmpeg (paquet ffmpeg) ou place un binaire valide "
                         "dans bin/.")
    return binary


def describe(path):
    """Analyse une vidéo (pistes, dimensions affichées, débit, durée)."""
    path = os.fspath(path)
    if not os.path.isfile(path):
        raise VideoError("fichier introuvable : %s" % path)
    command = [_probe_command(), "-v", "error", "-print_format", "json",
               "-show_format", "-show_streams", path]
    try:
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=120, **ffmpeg_tools.hidden_window_kwargs())
    except (OSError, subprocess.SubprocessError) as error:
        raise VideoError("impossible d'analyser la vidéo : %s" % error) from error
    if completed.returncode != 0 or not completed.stdout:
        message = (completed.stderr or "").strip().splitlines()
        raise VideoError("ffprobe a échoué : %s"
                         % (message[-1] if message else "format inconnu"))
    try:
        data = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise VideoError("réponse ffprobe illisible") from error

    streams = data.get("streams", [])
    video = next((stream for stream in streams
                  if stream.get("codec_type") == "video"
                  and not (stream.get("disposition") or {}).get("attached_pic")),
                 None)
    if video is None:
        raise VideoError("aucune piste vidéo dans ce fichier")
    audio_streams = [stream for stream in streams
                     if stream.get("codec_type") == "audio"]
    subtitle_streams = [stream for stream in streams
                        if stream.get("codec_type") == "subtitle"]
    audio = audio_streams[0] if audio_streams else None
    container = data.get("format", {})
    duration = _fraction(container.get("duration"))
    if duration is None:
        duration = _fraction(video.get("duration"))
    width = int(video.get("width") or 0)
    height = int(video.get("height") or 0)
    rotation = _rotation_of(video)
    if abs(rotation) % 180 == 90:
        width, height = height, width
    fps = _fraction(video.get("avg_frame_rate")) or _fraction(
        video.get("r_frame_rate"))
    try:
        bit_rate = int(container.get("bit_rate") or video.get("bit_rate") or 0)
    except (TypeError, ValueError):
        bit_rate = 0
    try:
        size = int(container.get("size") or os.path.getsize(path))
    except (TypeError, ValueError):
        size = os.path.getsize(path)
    audio_bitrate = None
    if audio:
        try:
            audio_bitrate = int(audio.get("bit_rate") or 0) or None
        except (TypeError, ValueError):
            audio_bitrate = None

    audio_tracks = []
    for index, stream in enumerate(audio_streams):
        tags = stream.get("tags") or {}
        try:
            track_bitrate = int(stream.get("bit_rate") or 0) or None
        except (TypeError, ValueError):
            track_bitrate = None
        disposition = stream.get("disposition") or {}
        audio_tracks.append(AudioTrack(
            index=index, codec=stream.get("codec_name"),
            channels=stream.get("channels"), bitrate=track_bitrate,
            language=tags.get("language"), title=tags.get("title"),
            default=bool(disposition.get("default")),
            forced=bool(disposition.get("forced"))))
    subtitle_tracks = []
    for index, stream in enumerate(subtitle_streams):
        tags = stream.get("tags") or {}
        disposition = stream.get("disposition") or {}
        subtitle_tracks.append(SubtitleTrack(
            index=index, codec=stream.get("codec_name"),
            language=tags.get("language"), title=tags.get("title"),
            default=bool(disposition.get("default")),
            forced=bool(disposition.get("forced"))))

    fps_label = (("%.2f" % fps).rstrip("0").rstrip(".") + " i/s"
                 if fps else "i/s inconnues")
    details = [
        "%s · %d × %d px · %s"
        % (formats_label(container.get("format_name"), path), width, height,
           human_size(size)),
        "%s · %s · %s%s" % (
            (video.get("codec_name") or "?").upper(), fps_label,
            format_duration(duration),
            " · %s" % _bitrate_label(bit_rate) if bit_rate else ""),
    ]
    if audio_tracks:
        for number, track in enumerate(audio_tracks, 1):
            details.append("Audio %d · %s · %s"
                           % (number, track.label,
                              _bitrate_label(track.bitrate)
                              if track.bitrate else "débit inconnu"))
    else:
        details.append("Aucune piste audio")
    for number, track in enumerate(subtitle_tracks, 1):
        details.append("Sous-titres %d · %s" % (number, track.label))

    warnings = []
    if duration is None:
        warnings.append("durée inconnue : la progression sera approximative")
    if rotation:
        warnings.append("vidéo tournée de %d° (appliquée à l'affichage)"
                        % rotation)
    if fps and fps < 1:
        warnings.append("fréquence d'images inhabituelle : %s" % fps)
    if not audio:
        warnings.append("aucune piste audio")

    return VideoInfo(
        path=path, duration=duration, width=width, height=height, fps=fps,
        video_codec=video.get("codec_name") or "?", audio_codec=(
            audio.get("codec_name") if audio else None),
        audio_channels=(audio.get("channels") if audio else None),
        audio_bitrate=audio_bitrate, bit_rate=bit_rate or None, size=size,
        container=formats_label(container.get("format_name"), path),
        has_audio=audio is not None, rotation=rotation,
        audio_tracks=audio_tracks, subtitle_tracks=subtitle_tracks,
        details=details, warnings=warnings)


def formats_label(name, path=None):
    """Nom lisible d'un conteneur (« mp4,mov » → « MP4 »)."""
    extension = os.path.splitext(path)[1].lower() if path else ""
    by_extension = {".mp4": "MP4", ".m4v": "M4V", ".mov": "MOV",
                    ".mkv": "MKV", ".webm": "WebM", ".avi": "AVI",
                    ".ts": "TS", ".m2ts": "M2TS", ".wmv": "WMV",
                    ".flv": "FLV", ".ogv": "OGV", ".3gp": "3GP"}
    if extension in by_extension:
        return by_extension[extension]
    if not name:
        return "?"
    first = str(name).split(",")[0]
    return {"matroska": "MKV", "webm": "WebM", "mov": "MOV",
            "mpegts": "TS", "avi": "AVI"}.get(first, first.upper())


def _bitrate_label(bits_per_second):
    if not bits_per_second:
        return "débit inconnu"
    return "%.0f kb/s" % (bits_per_second / 1000.0)


def is_video(path):
    """Vrai si le fichier contient une piste vidéo (analyse rapide)."""
    if not formats.is_supported_input(path):
        return False
    binary = ffmpeg_tools.ffprobe()
    if binary is None:
        return True
    try:
        completed = subprocess.run(
            [binary, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=codec_name", "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=30,
            **ffmpeg_tools.hidden_window_kwargs())
    except (OSError, subprocess.SubprocessError):
        return True
    return bool((completed.stdout or "").strip())


_encoder_cache = None


def known_encoders():
    """Encodeurs vidéo disponibles dans le ffmpeg courant."""
    global _encoder_cache
    if _encoder_cache is not None:
        return _encoder_cache
    binary = ffmpeg_tools.ffmpeg()
    if binary is None:
        _encoder_cache = set()
        return _encoder_cache
    try:
        completed = subprocess.run([binary, "-hide_banner", "-encoders"],
                                   capture_output=True, text=True, timeout=30,
                                   **ffmpeg_tools.hidden_window_kwargs())
    except (OSError, subprocess.SubprocessError):
        _encoder_cache = set()
        return _encoder_cache
    names = set()
    for line in (completed.stdout or "").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].startswith("V"):
            names.add(parts[1])
    _encoder_cache = names
    return names


def format_supported(key):
    return formats.get_format(key).video_codec in known_encoders()


def detect_hardware(refresh=False):
    """Encodeurs H.265 matériels réellement utilisables."""
    return hardware_mod.detect(refresh=refresh)


def hardware_codec(format_key):
    """Codec matériel d'un format de sortie (``None`` si non éligible)."""
    if format_key == "h265":
        return "hevc"
    if format_key in ("mp4", "mov", "mkv"):
        return "h264"
    return None


#: Décalage QP empirique pour rapprocher le débit matériel du CRF logiciel.
#: Les encodeurs matériels compressent souvent un peu moins bien à QP égal.
QP_OFFSETS = {
    "vaapi": {"hevc": 4, "h264": 5},
    "nvenc": {"hevc": 2, "h264": 2},
    "qsv": {"hevc": 2, "h264": 2},
    "amf": {"hevc": 2, "h264": 2},
}


def hardware_codec_label(codec):
    return {"hevc": "H.265", "h264": "H.264"}.get(codec, codec.upper())


def hardware_quality(crf, encoder_key, codec):
    """QP/CQ matériel correspondant au curseur de qualité logiciel."""
    offset = QP_OFFSETS.get(encoder_key, {}).get(codec, 0)
    return max(1, min(51, int(crf) + offset))


def resolve_hardware(format_key, settings):
    """Choisit le backend matériel demandé.

    Retourne ``(backend, avertissement)``.  Un backend absent ne bloque pas la
    conversion : l'encodage processeur prend le relais avec un avertissement.
    """
    wanted = (settings.gpu or "off").lower()
    if settings.copy or wanted in ("", "off", "cpu"):
        return None, None
    codec = hardware_codec(format_key)
    if codec is None:
        return None, ("accélération matérielle disponible seulement pour "
                      "H.264 et H.265 : encodage processeur.")
    available = tuple(encoder for encoder in detect_hardware()
                      if encoder.supports(codec))
    if wanted == "auto":
        if available:
            return available[0], None
        return None, ("aucun encodeur %s matériel détecté : encodage "
                      "processeur." % hardware_codec_label(codec))
    for encoder in available:
        if encoder.key == wanted:
            return encoder, None
    return None, ("accélération %s indisponible pour %s : encodage "
                  "processeur." % (hardware_mod.label_for(wanted),
                                   hardware_codec_label(codec)))


def _hardware_video_args(encoder, settings, codec):
    """Réglages de qualité et de vitesse d'un encodeur matériel."""
    quality = hardware_quality(settings.crf, encoder.key, codec)
    name = encoder.encoder(codec)
    if encoder.key == "vaapi":
        return ["-c:v", name, "-rc_mode", "CQP", "-qp", str(quality)]
    if encoder.key == "nvenc":
        preset = {"fast": "p3", "balanced": "p5",
                  "quality": "p7"}.get(settings.speed, "p5")
        return ["-c:v", name, "-preset", preset, "-tune", "hq",
                "-rc", "constqp", "-qp", str(quality)]
    if encoder.key == "qsv":
        preset = {"fast": "fast", "balanced": "medium",
                  "quality": "slow"}.get(settings.speed, "medium")
        return ["-c:v", name, "-preset", preset,
                "-global_quality", str(quality)]
    if encoder.key == "amf":
        preset = {"fast": "speed", "balanced": "balanced",
                  "quality": "quality"}.get(settings.speed, "balanced")
        return ["-c:v", name, "-rc", "cqp", "-quality", preset,
                "-qp_i", str(quality), "-qp_p", str(quality)]
    raise VideoError("encodeur matériel inconnu : %s" % encoder.key)


def audio_copy_supported(info, fmt):
    """Vrai si la piste audio source peut être copiée dans ce conteneur."""
    if not info.has_audio or not info.audio_codec:
        return False
    allowed = fmt.audio_copy_codecs
    return allowed is None or not allowed or info.audio_codec in allowed


def selected_audio_tracks(info, settings):
    """Pistes audio retenues (piste « défaut » de la source par défaut)."""
    if not info.has_audio or settings.audio_mode == "none":
        return []
    if settings.audio_tracks is None:
        if not info.audio_tracks:
            return []
        default = next((track for track in info.audio_tracks
                        if track.default), info.audio_tracks[0])
        return [default]
    return [info.audio_tracks[index] for index in settings.audio_tracks
            if isinstance(index, int) and 0 <= index < len(info.audio_tracks)]


def _audio_dispositions(audio_tracks):
    """Préserve les drapeaux « défaut » et « forcé » des pistes audio."""
    options = []
    for index, track in enumerate(audio_tracks):
        if track.default:
            options += ["-disposition:a:%d" % index, "default"]
        if track.forced:
            options += ["-disposition:a:%d" % index, "forced"]
    return options


def selected_subtitle_tracks(info, settings):
    """Pistes de sous-titres retenues."""
    return [info.subtitle_tracks[index] for index in settings.subtitle_tracks
            if isinstance(index, int) and 0 <= index < len(info.subtitle_tracks)]


def subtitle_plan(info, format_key, settings):
    """Pistes de sous-titres à écrire et codec cible.

    Matroska copie tout. MP4/MOV convertissent le texte en mov_text et WebM en
    WebVTT ; les sous-titres image sont ignorés dans ces deux conteneurs.
    """
    tracks = selected_subtitle_tracks(info, settings)
    if not tracks:
        return [], None, []
    container = formats.get_format(format_key).container
    if container == "matroska":
        return tracks, "copy", []
    if container in ("mp4", "mov"):
        codec = "mov_text"
    elif container == "webm":
        codec = "webvtt"
    else:
        return [], None, ["sous-titres non gérés pour ce conteneur"]
    kept = [track for track in tracks if not track.bitmap]
    dropped = [track for track in tracks if track.bitmap]
    warnings = []
    if dropped:
        warnings.append(
            "%d piste%s de sous-titres image ignorée%s par %s"
            % (len(dropped), "s" if len(dropped) > 1 else "",
               "s" if len(dropped) > 1 else "",
               formats.get_format(format_key).label))
    if not kept:
        return [], None, warnings
    return kept, codec, warnings


def audio_tracks_copy_supported(info, fmt, settings):
    """Vrai si toutes les pistes audio retenues peuvent être copiées."""
    tracks = selected_audio_tracks(info, settings)
    if not tracks:
        return True
    allowed = fmt.audio_copy_codecs
    return all(track.codec and (allowed is None or not allowed
                                or track.codec in allowed)
               for track in tracks)


def copy_available(info, format_key, settings):
    """Vrai si les flux peuvent être copiés sans réencodage."""
    fmt = formats.get_format(format_key)
    allowed = fmt.copy_video_codecs
    if allowed is not None and info.video_codec not in allowed:
        return False
    if settings.width or settings.height or settings.fps:
        return False
    if int(settings.rotation or 0) % 360:
        return False
    if abs(float(settings.speed_factor or 1.0) - 1.0) > 1e-6:
        return False
    return True


def copy_compatible(info, format_key, settings):
    """Vrai si la copie est possible avec l'audio demandé."""
    if not copy_available(info, format_key, settings):
        return False
    if info.has_audio and settings.audio_mode != "none":
        return audio_tracks_copy_supported(info, formats.get_format(format_key),
                                           settings)
    return True


def target_size(info, settings):
    """Dimensions exactes du cadre de sortie."""
    if settings.width or settings.height:
        width = int(settings.width) if settings.width else info.width
        height = int(settings.height) if settings.height else info.height
    else:
        width, height = info.width, info.height
        if int(settings.rotation or 0) % 180 == 90:
            width, height = height, width
    # ffmpeg préfère des dimensions paires pour les codecs 4:2:0
    return max(2, width - width % 2), max(2, height - height % 2)


def _video_filters(info, settings):
    chain = []
    rotation = int(settings.rotation or 0) % 360
    if rotation == 90:
        chain.append("transpose=clock")
    elif rotation == 180:
        chain.append("hflip,vflip")
    elif rotation == 270:
        chain.append("transpose=cclock")
    width, height = target_size(info, settings)
    if settings.width or settings.height:
        if settings.fill:
            chain.append(
                "scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d"
                % (width, height, width, height))
        else:
            chain.append(
                "scale=%d:%d:force_original_aspect_ratio=decrease,"
                "pad=%d:%d:(ow-iw)/2:(oh-ih)/2:color=black"
                % (width, height, width, height))
    if settings.fps:
        chain.append("fps=%d" % int(settings.fps))
    if abs(float(settings.speed_factor or 1.0) - 1.0) > 1e-6:
        chain.append("setpts=PTS/%.4f" % float(settings.speed_factor))
    return chain


def _tempo_chain(factor):
    """Chaîne atempo valide (0,5 à 2 par étage)."""
    factor = float(factor)
    parts = []
    while factor > 2.0:
        parts.append("atempo=2.0")
        factor /= 2.0
    while factor < 0.5:
        parts.append("atempo=0.5")
        factor /= 0.5
    parts.append("atempo=%.4f" % factor)
    return ",".join(parts)


_RESOLVE_HARDWARE = object()


def build_command(info, dest, format_key, settings,
                  hardware=_RESOLVE_HARDWARE):
    """Commande ffmpeg complète (utile aux tests et au journal).

    ``hardware`` peut être un :class:`hardware.HardwareEncoder` explicite, ou
    ``None`` pour forcer le processeur ; par défaut il est résolu depuis les
    réglages.
    """
    fmt = formats.get_format(format_key)
    if hardware is _RESOLVE_HARDWARE:
        hardware, _warning = resolve_hardware(format_key, settings)
    binary = (hardware.binary if hardware is not None and hardware.binary
              else ffmpeg_tools.require_ffmpeg())
    command = [binary, "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
    if hardware is not None and hardware.key == "vaapi":
        command += ["-vaapi_device", hardware.device]
    start = max(0.0, float(settings.start or 0.0))
    if start:
        command += ["-ss", "%.3f" % start]
    command += ["-i", info.path]
    produced = settings.duration(info.duration)
    # Sans durée source connue et sans fin imposée, on ne peut pas borner la
    # sortie avec -t : ffmpeg ira jusqu'à la fin du fichier.
    if settings.end is not None:
        command += ["-t", "%.3f" % max(0.05, produced)]

    command += ["-map", "0:v:0"]
    audio_tracks = selected_audio_tracks(info, settings)
    for track in audio_tracks:
        command += ["-map", "0:a:%d" % track.index]
    sub_tracks, sub_codec, _sub_warnings = subtitle_plan(
        info, format_key, settings)
    for track in sub_tracks:
        command += ["-map", "0:s:%d" % track.index]
    if settings.metadata:
        command += ["-map_metadata", "0", "-map_chapters", "0"]
    else:
        command += ["-map_metadata", "-1", "-map_chapters", "-1"]
    if settings.copy:
        command += ["-c:v", "copy"]
        if audio_tracks:
            command += ["-c:a", "copy"]
            command += _audio_dispositions(audio_tracks)
        else:
            command += ["-an"]
        if sub_tracks:
            command += ["-c:s", sub_codec]
            for index, track in enumerate(sub_tracks):
                if track.default:
                    command += ["-disposition:s:%d" % index, "default"]
                if track.forced:
                    command += ["-disposition:s:%d" % index, "forced"]
        else:
            command += ["-sn"]
        if fmt.container in ("mp4", "mov"):
            command += ["-movflags", "+faststart"]
        command += ["-f", fmt.container, "-progress", "pipe:1", "-nostats",
                    dest]
        return command
    filters = _video_filters(info, settings)
    if hardware is not None:
        filters.append("format=nv12")
        if hardware.key == "vaapi":
            filters.append("hwupload")
    if filters:
        command += ["-vf", ",".join(filters)]

    if hardware is not None:
        hardware_codec_key = hardware_codec(format_key)
        command += _hardware_video_args(hardware, settings,
                                        hardware_codec_key)
        if hardware_codec_key == "hevc" and fmt.container in ("mp4", "mov"):
            command += ["-tag:v", "hvc1"]
    else:
        command += ["-c:v", fmt.video_codec]
        if fmt.video_codec == "libvpx-vp9":
            _, _, cpu_used = SPEED_PRESETS.get(settings.speed,
                                              SPEED_PRESETS["balanced"])
            command += ["-b:v", "0", "-crf", str(settings.crf),
                        "-deadline", "good", "-cpu-used", str(cpu_used),
                        "-row-mt", "1"]
        else:
            _, preset, _ = SPEED_PRESETS.get(settings.speed,
                                             SPEED_PRESETS["balanced"])
            command += ["-preset", preset, "-crf", str(settings.crf),
                        "-pix_fmt", "yuv420p"]
            if fmt.video_codec == "libx265":
                command += ["-tag:v", "hvc1"]

    if not audio_tracks:
        command += ["-an"]
    elif settings.audio_mode == "copy" \
            and audio_tracks_copy_supported(info, fmt, settings) \
            and abs(float(settings.speed_factor or 1.0) - 1.0) < 1e-6:
        command += ["-c:a", "copy"]
    else:
        command += ["-c:a", fmt.audio_codec,
                    "-b:a", settings.audio_bitrate or fmt.default_audio_bitrate]
        if abs(float(settings.speed_factor or 1.0) - 1.0) > 1e-6:
            command += ["-filter:a", _tempo_chain(settings.speed_factor)]
        command += _audio_dispositions(audio_tracks)

    if sub_tracks:
        command += ["-c:s", sub_codec]
        for index, track in enumerate(sub_tracks):
            if track.default:
                command += ["-disposition:s:%d" % index, "default"]
            if track.forced:
                command += ["-disposition:s:%d" % index, "forced"]
    else:
        command += ["-sn"]

    if fmt.container in ("mp4", "mov"):
        command += ["-movflags", "+faststart"]
    command += ["-f", fmt.container, "-progress", "pipe:1", "-nostats", dest]
    return command


def estimate_size(info, format_key, settings):
    """Estimation du poids final (octets), exacte pour une copie de flux."""
    if settings.copy:
        duration = settings.duration(info.duration)
        if not duration and info.duration:
            duration = info.duration
        if info.bit_rate and duration:
            size = info.bit_rate * duration / 8.0
        elif info.duration and duration:
            size = info.size * duration / info.duration
        else:
            size = info.size
        if settings.audio_mode == "none":
            removed = sum(track.bitrate or 0 for track in info.audio_tracks)
            size -= removed * duration / 8.0
        else:
            selected = selected_audio_tracks(info, settings)
            kept = sum(track.bitrate or 0 for track in selected)
            total = sum(track.bitrate or 0 for track in info.audio_tracks)
            size -= (total - kept) * duration / 8.0
        return max(0, int(size))

    fmt = formats.get_format(format_key)
    width, height = target_size(info, settings)
    fps = settings.fps or info.fps or 25.0
    duration = settings.duration(info.duration) or 0.0
    bits_per_pixel = {"libx264": 0.075, "libx265": 0.05,
                      "libvpx-vp9": 0.055}.get(fmt.video_codec, 0.07)
    default = max(1, fmt.default_crf)
    factor = 2.0 ** ((default - settings.crf) / 6.0)
    video_bps = max(1.0, width * height * fps * bits_per_pixel * factor)
    audio_bps = 0.0
    tracks = selected_audio_tracks(info, settings)
    if tracks:
        if settings.audio_mode == "copy":
            audio_bps = float(sum(track.bitrate or 128000
                                  for track in tracks))
        else:
            bitrate = (settings.audio_bitrate
                       or fmt.default_audio_bitrate).rstrip("k")
            try:
                audio_bps = float(bitrate) * 1000.0 * len(tracks)
            except ValueError:
                audio_bps = 128000.0 * len(tracks)
    return int((video_bps + audio_bps) * duration / 8.0)


def _sample_settings(info, settings, seconds):
    """Extrait un court passage représentatif, ou ``None`` sans durée."""
    if not info.duration:
        return None
    start = max(0.0, float(settings.start or 0.0))
    end = float(settings.end) if settings.end is not None else float(
        info.duration)
    end = min(end, float(info.duration))
    full_range = max(0.0, end - start)
    if full_range <= 0.05:
        return None
    clip = min(max(1.0, float(seconds)), full_range)
    if full_range <= clip * 2.5:
        clip = full_range
        sample_start = start
    else:
        # Éviter le tout début (générique, fondu) qui fausse l'extrapolation.
        sample_start = start + min((full_range - clip) * 0.1,
                                   full_range - clip)
    return replace(settings, start=sample_start, end=sample_start + clip)


def estimate_sample(info, format_key, settings, seconds=1.5, cancel=None):
    """Estimation par encodage d'un court échantillon (octets).

    Plus lent que :func:`estimate_size`, mais nettement plus fidèle : la
    portion encodée subit exactement les mêmes réglages et le même codec, puis
    le poids est extrapolé à la durée produite.  La copie de flux et les
    vidéos sans durée connue retombent sur l'estimation heuristique.
    """
    if settings.copy or not info.duration:
        return estimate_size(info, format_key, settings)
    if is_cancelled(cancel):
        raise Cancelled()
    sample = _sample_settings(info, settings, seconds)
    if sample is None:
        return estimate_size(info, format_key, settings)
    sample_duration = sample.duration(info.duration)
    if not sample_duration:
        return estimate_size(info, format_key, settings)

    hardware, _warning = resolve_hardware(format_key, sample)
    fmt = formats.get_format(format_key)
    handle, temporary = tempfile.mkstemp(prefix=".convertia-estimation-",
                                         suffix=fmt.extension)
    os.close(handle)
    try:
        try:
            command = build_command(info, temporary, format_key, sample,
                                    hardware=hardware)
            ffmpeg_tools.run_ffmpeg(command, label="estimation",
                                    duration=None, cancel=cancel)
        except ffmpeg_tools.FFmpegError:
            if hardware is None:
                return estimate_size(info, format_key, settings)
            # Le backend peut échouer sur ce passage : on mesure le repli CPU.
            command = build_command(info, temporary, format_key, sample,
                                    hardware=None)
            ffmpeg_tools.run_ffmpeg(command, label="estimation",
                                    duration=None, cancel=cancel)
        sample_size = os.path.getsize(temporary)
    except ffmpeg_tools.FFmpegError:
        return estimate_size(info, format_key, settings)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    if sample_size <= 0:
        return estimate_size(info, format_key, settings)
    produced = settings.duration(info.duration)
    if not produced:
        return estimate_size(info, format_key, settings)
    return max(0, int(sample_size * produced / sample_duration))


@keep_awake
def benchmark(info, format_key, settings, seconds=3.0, cancel=None,
              include_hardware=True, on_step=None):
    """Compare le processeur et les encodeurs H.265 matériels.

    Chaque essai encode le même court passage et retourne le temps, le poids
    et une éventuelle erreur.  Le CPU sert toujours de référence.
    """
    base = replace(settings, copy=False, gpu="off")
    sample = _sample_settings(info, base, seconds)
    if sample is None:
        sample = replace(base, start=0.0, end=None)
    sample_duration = sample.duration(info.duration) or 0.0
    codec = hardware_codec(format_key)
    backends = [(None, "Processeur (CPU)")]
    if include_hardware and codec is not None:
        backends += [(encoder, encoder.label)
                     for encoder in detect_hardware()
                     if encoder.supports(codec)]
    fmt = formats.get_format(format_key)
    results = []
    for encoder, label in backends:
        if is_cancelled(cancel):
            raise Cancelled()
        if on_step is not None:
            on_step("Benchmark %s…" % label)
        key = encoder.key if encoder is not None else "cpu"
        handle, temporary = tempfile.mkstemp(
            prefix=".convertia-benchmark-", suffix=fmt.extension)
        os.close(handle)
        started = time.perf_counter()
        error = None
        size = 0
        try:
            trial = replace(sample, gpu=key if encoder is not None else "off")
            command = build_command(info, temporary, format_key, trial,
                                    hardware=encoder)
            ffmpeg_tools.run_ffmpeg(command, label="benchmark",
                                    duration=None, cancel=cancel)
            size = os.path.getsize(temporary)
        except Cancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - affiché dans le bilan
            error = str(exc)
        finally:
            elapsed = time.perf_counter() - started
            if os.path.exists(temporary):
                os.unlink(temporary)
        results.append({"key": key, "label": label, "elapsed": elapsed,
                        "size": size, "duration": sample_duration,
                        "format": fmt.label, "codec": codec,
                        "error": error})
    return results


def thumbnail(path, seconds=0.0, max_side=960):
    """Image PNG extraite à ``seconds`` (octets)."""
    binary = ffmpeg_tools.require_ffmpeg()
    for position in (max(0.0, float(seconds or 0.0)), 0.0):
        command = [binary, "-hide_banner", "-loglevel", "error", "-nostdin",
                   "-ss", "%.3f" % position, "-i", path, "-frames:v", "1",
                   "-vf", "scale='min(%d,iw)':-2" % int(max_side),
                   "-f", "image2pipe", "-vcodec", "png", "pipe:1"]
        try:
            completed = subprocess.run(command, capture_output=True, timeout=90,
                                       **ffmpeg_tools.hidden_window_kwargs())
        except (OSError, subprocess.SubprocessError):
            continue
        if completed.returncode == 0 and completed.stdout:
            return completed.stdout
        if position == 0.0:
            break
    raise VideoError("impossible d'extraire une image de cette vidéo")


def grab_frame(path, seconds, dest):
    """Enregistre une image pleine résolution à ``seconds``."""
    binary = ffmpeg_tools.require_ffmpeg()
    command = [binary, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
               "-ss", "%.3f" % max(0.0, float(seconds or 0.0)),
               "-i", path, "-frames:v", "1", dest]
    try:
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=120, **ffmpeg_tools.hidden_window_kwargs())
    except (OSError, subprocess.SubprocessError) as error:
        raise VideoError("extraction impossible : %s" % error) from error
    if completed.returncode != 0 or not os.path.isfile(dest):
        raise VideoError("extraction impossible : %s"
                         % ((completed.stderr or "").strip() or "échec ffmpeg"))
    return dest


@keep_awake
def convert(source, dest, format_key, settings, progress=None, cancel=None):
    """Encode la vidéo et retourne un compte rendu."""
    source = os.fspath(source)
    dest = os.fspath(dest)
    if not os.path.isfile(source):
        raise VideoError("fichier introuvable : %s" % source)
    if same_path(source, dest):
        raise VideoError("le fichier de sortie ne peut pas être la source")
    if is_cancelled(cancel):
        raise Cancelled()
    directory = os.path.dirname(os.path.abspath(dest))
    if directory and not os.path.isdir(directory):
        raise VideoError("dossier de sortie introuvable : %s" % directory)
    fmt = formats.get_format(format_key)

    _report(progress, 0.02, "analyse de la vidéo…")
    info = describe(source)
    if settings.copy and not copy_compatible(info, format_key, settings):
        raise VideoError(
            "copie sans réencodage impossible : le codec source (%s) ou "
            "l'audio demandé n'est pas compatible avec %s. Choisissez un "
            "autre format ou décochez « Copie rapide »."
            % (info.video_codec, formats.get_format(format_key).label))
    hardware, hardware_warning = resolve_hardware(format_key, settings)
    warnings = list(info.warnings)
    fallback = bool(hardware_warning)
    if hardware_warning:
        warnings.append(hardware_warning)
    audio_tracks = selected_audio_tracks(info, settings)
    if (settings.audio_mode != "none" and info.has_audio
            and not audio_tracks):
        warnings.append("aucune piste audio valide sélectionnée")
    _sub_tracks, _sub_codec, subtitle_warnings = subtitle_plan(
        info, format_key, settings)
    warnings.extend(subtitle_warnings)
    produced = settings.duration(info.duration)
    width, height = target_size(info, settings)
    if width * height > formats.MAX_VIDEO_PIXELS:
        raise VideoError("résolution de sortie trop grande : %d × %d px "
                         "(limite %d × %d)." % (
                             width, height, 7680, 4320))
    expected = estimate_size(info, format_key, settings)
    if not info.duration:
        expected = max(expected, info.size)
    factor = 1.8 if hardware is not None else 1.25
    try:
        ensure_space(directory or ".", int(expected * factor), "la vidéo")
    except SpaceError as error:
        raise VideoError(str(error)) from error
    cleanup_temporary(directory or ".")

    handle, temporary = tempfile.mkstemp(
        dir=directory or ".", prefix=".convertia-", suffix=fmt.extension)
    os.close(handle)
    started = time.time()

    def encode(current_hardware):
        label = ("encodage %s matériel" % fmt.label if current_hardware
                 else "encodage %s" % fmt.label)
        _report(progress, 0.05, "%s…" % label)
        command = build_command(info, temporary, format_key, settings,
                                hardware=current_hardware)
        ffmpeg_tools.run_ffmpeg(
            command, label=label, duration=produced,
            on_progress=lambda fraction, message: _report(
                progress, 0.05 + 0.92 * fraction, message),
            cancel=cancel)

    try:
        try:
            encode(hardware)
        except ffmpeg_tools.FFmpegError:
            if hardware is None:
                raise
            fallback = True
            warnings.append(
                "accélération %s indisponible pour cette vidéo : repli sur "
                "le processeur." % hardware.label)
            _report(progress, 0.05, "repli sur le processeur…")
            encode(None)
            hardware = None
        if is_cancelled(cancel):
            raise Cancelled()
        if not os.path.isfile(temporary) or os.path.getsize(temporary) == 0:
            raise VideoError("aucun fichier produit (ffmpeg n'a rien écrit)")
        mask = os.umask(0)
        os.umask(mask)
        os.chmod(temporary, 0o666 & ~mask)
        os.replace(temporary, dest)
        temporary = None
    except ffmpeg_tools.FFmpegError as error:
        raise VideoError(str(error)) from error
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)

    _report(progress, 1.0, "terminé")
    size = os.path.getsize(dest)
    source_size = info.size
    return {
        "path": dest,
        "format": fmt,
        "copy": bool(settings.copy),
        "hardware": hardware.key if hardware is not None else None,
        "hardware_label": hardware.label if hardware is not None else None,
        "hardware_fallback": fallback,
        "size": size,
        "source_size": source_size,
        "width": width,
        "height": height,
        "duration": produced,
        "elapsed": time.time() - started,
        "ratio": (size / source_size) if source_size else None,
        "warnings": warnings,
    }


def default_output_path(source, format_key, directory=None):
    fmt = formats.get_format(format_key)
    base, _extension = os.path.splitext(os.path.basename(source))
    directory = directory or os.path.dirname(os.path.abspath(source))
    candidate = os.path.join(directory, base + fmt.extension)
    if same_path(candidate, source):
        candidate = os.path.join(directory, base + "-converti" + fmt.extension)
    return candidate


def _report(progress, fraction, message):
    if progress:
        progress(max(0.0, min(1.0, fraction)), message)
