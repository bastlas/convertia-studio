"""Rapport de diagnostic pour le support et les rapports de bug."""

from __future__ import annotations

import os
import platform
import shutil
import sys
import tempfile
import time
import traceback

from . import APP_NAME, __version__
from . import ffmpeg_tools
from .profiles import config_directory


def _free(path):
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return None


def report():
    """Construit un rapport texte lisible (sans donnée personnelle inutile)."""
    lines = [
        "%s %s" % (APP_NAME, __version__),
        "Date : %s" % time.strftime("%Y-%m-%d %H:%M:%S"),
        "Système : %s" % platform.platform(),
        "Python : %s" % sys.version.split()[0],
        "Exécutable : %s" % sys.executable,
        "Application compilée : %s" % bool(getattr(sys, "frozen", False)),
        "Configuration : %s" % config_directory(),
    ]
    for label, value in (("ffmpeg", ffmpeg_tools.ffmpeg()),
                         ("ffprobe", ffmpeg_tools.ffprobe())):
        lines.append("%s : %s" % (label, value or "introuvable"))
    version = ffmpeg_tools.version()
    if version:
        lines.append("Version ffmpeg : %s" % version)
    for label, path in (("Dossier personnel", os.path.expanduser("~")),
                        ("Temporaire", tempfile.gettempdir())):
        free = _free(path)
        if free is not None:
            lines.append("%s : %s libres (%s)"
                         % (label, _human(free), path))
    try:
        from .video import engine as video_engine

        encoders = video_engine.detect_hardware()
        if encoders:
            lines.append("Encodeurs matériels :")
            for encoder in encoders:
                lines.append("  - %s (%s)%s"
                             % (encoder.label, " / ".join(encoder.codecs),
                                " · " + encoder.device
                                if encoder.device else ""))
        else:
            lines.append("Encodeurs matériels : aucun détecté")
    except Exception as error:  # noqa: BLE001 - diagnostic best-effort
        lines.append("Encodeurs matériels : erreur (%s)" % error)
    return "\n".join(lines)


def write_crash(exc_type, exc, tb, path=None):
    """Écrit un rapport de crash avec la trace complète."""
    if path is None:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        directory = config_directory() / "diagnostics"
        path = directory / ("crash-%s.txt" % stamp)
    path = os.fspath(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(report())
        handle.write("\n\n=== Exception ===\n")
        handle.writelines(traceback.format_exception(exc_type, exc, tb))
    return path


def write_report(path=None):
    """Écrit le rapport et retourne son chemin."""
    if path is None:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        directory = config_directory() / "diagnostics"
        path = directory / ("diagnostic-%s.txt" % stamp)
    path = os.fspath(path)
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(report())
        handle.write("\n")
    return path


def _human(size):
    size = float(size)
    for unit in ("o", "Kio", "Mio", "Gio", "Tio"):
        if size < 1024 or unit == "Tio":
            return ("%.1f %s" % (size, unit)).replace(".", ",")
        size /= 1024.0
    return "%.1f Tio" % size
