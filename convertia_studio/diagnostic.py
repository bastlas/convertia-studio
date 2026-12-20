"""Rapport de diagnostic pour le support et les rapports de bug."""

from __future__ import annotations

import importlib.util
import locale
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


def _package_version(package, module=None, attr="__version__"):
    try:
        from importlib import metadata

        value = metadata.version(package)
        if value:
            return value
    except Exception:  # noqa: BLE001 - métadonnées absentes en compilé
        pass
    try:
        loaded = __import__(module or package)
    except Exception:  # noqa: BLE001 - dépendance facultative
        return None
    value = getattr(loaded, attr, None)
    return str(value) if value else None


def _qt_version():
    try:
        from PySide6 import QtCore

        return QtCore.qVersion()
    except Exception:  # noqa: BLE001 - PySide6 absent
        return None


def _rawpy_version():
    try:
        from importlib import metadata

        value = metadata.version("rawpy")
        if value:
            return value
    except Exception:  # noqa: BLE001 - métadonnées absentes
        pass
    try:
        return "présent" if importlib.util.find_spec("rawpy") else None
    except (ImportError, ValueError):
        return None


def _module_present(name):
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _locale_label():
    try:
        language, encoding = locale.getlocale()
    except Exception:  # noqa: BLE001 - locale exotique
        language = encoding = None
    if not language:
        language = (os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES")
                    or os.environ.get("LANG") or "?")
    if encoding:
        return "%s (%s)" % (language, encoding)
    return str(language)


def _display_label():
    try:
        if "PySide6.QtWidgets" in sys.modules:
            from PySide6.QtWidgets import QApplication

            app = QApplication.instance()
            screen = app.primaryScreen() if app is not None else None
            if screen is not None:
                size = screen.size()
                return ("%.0f ppp · facteur %.2g · %d×%d px"
                        % (screen.logicalDotsPerInch(),
                           screen.devicePixelRatio(),
                           size.width(), size.height()))
    except Exception:  # noqa: BLE001 - sans interface graphique
        pass
    scale = (os.environ.get("QT_SCALE_FACTOR")
             or os.environ.get("QT_SCREEN_SCALE_FACTORS")
             or os.environ.get("GDK_SCALE"))
    if scale:
        return "échelle %s (hors interface)" % scale
    return "interface non démarrée"


def _free(path):
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return None


def report():
    """Construit un rapport texte lisible (sans donnée personnelle inutile)."""
    heic = _module_present("pillow_heif")
    raw = _module_present("rawpy")
    lines = [
        "%s %s" % (APP_NAME, __version__),
        "Date : %s" % time.strftime("%Y-%m-%d %H:%M:%S"),
        "Système : %s" % platform.platform(),
        "Python : %s" % sys.version.split()[0],
        "Qt : %s" % (_qt_version() or "absent"),
        "numpy : %s" % (_package_version("numpy") or "absent"),
        "Pillow : %s" % (_package_version("Pillow", "PIL") or "absent"),
        "pillow-heif : %s" % (_package_version("pillow-heif", "pillow_heif")
                               or "absent"),
        "rawpy : %s" % (_rawpy_version() or "absent"),
        "Modules optionnels : HEIC %s · RAW %s"
        % ("oui" if heic else "non", "oui" if raw else "non"),
        "Locale : %s" % _locale_label(),
        "Écran : %s" % _display_label(),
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
    available = ffmpeg_tools.filters_available()
    if available:
        wanted = ("loudnorm", "atempo", "afade", "bass", "treble",
                  "rubberband", "subtitles")
        lines.append("Filtres ffmpeg : " + " · ".join(
            "%s %s" % (name, "oui" if name in available else "non")
            for name in wanted))
    else:
        lines.append("Filtres ffmpeg : indisponibles")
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
