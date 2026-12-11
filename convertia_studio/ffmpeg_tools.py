"""Localisation de ffmpeg / ffprobe et interrogation des fichiers médias.

Les binaires embarqués (``bin/`` à côté de l'exécutable) sont essayés en
premier, puis ceux du ``PATH``.  Chaque candidat est réellement exécuté
(``-version``, résultat mis en cache) : un binaire cassé — par exemple lié à
des bibliothèques absentes de la distribution — est ignoré au profit du
suivant.  Sous Windows, l'extension ``.exe`` est ajoutée automatiquement.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from collections import deque

from .cancellation import Cancelled, is_cancelled


class FFmpegMissingError(Exception):
    """ffmpeg est introuvable."""


class FFmpegError(Exception):
    """ffmpeg a échoué (message avec les dernières lignes de journal)."""


def run_ffmpeg(command, *, label="encodage", duration=None, on_progress=None,
               cancel=None, input_writer=None):
    """Exécute ffmpeg en suivant la progression et sans bloquer sur stderr.

    ``input_writer(stream, is_cancelled)`` écrit sur stdin si nécessaire.
    ``on_progress(fraction, message)`` est appelé pour les lignes de progression.
    Lève :class:`cancellation.Cancelled` si ``cancel`` est demandé, ou
    :class:`FFmpegError` en cas d'échec.
    """
    if is_cancelled(cancel):
        raise Cancelled()

    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE if input_writer else subprocess.DEVNULL,
        stdout=subprocess.DEVNULL if input_writer else subprocess.PIPE,
        stderr=subprocess.PIPE,
        **hidden_window_kwargs())

    errors = deque(maxlen=30)

    def _read_errors():
        try:
            for raw in process.stderr:
                errors.append(raw.decode("utf-8", "replace").rstrip())
        except (OSError, ValueError):
            pass

    reader = threading.Thread(target=_read_errors, daemon=True)
    reader.start()

    stop = threading.Event()
    cancelled = [False]

    def _watch_cancel():
        while not stop.is_set() and process.poll() is None:
            if is_cancelled(cancel) and not cancelled[0]:
                cancelled[0] = True
                try:
                    process.terminate()
                except OSError:
                    pass
                return
            stop.wait(0.2)

    watcher = None
    if cancel is not None:
        watcher = threading.Thread(target=_watch_cancel, daemon=True)
        watcher.start()

    speed = ""
    try:
        if input_writer is not None:
            try:
                input_writer(process.stdin, lambda: is_cancelled(cancel))
            except BrokenPipeError:
                pass
            except Cancelled:
                cancelled[0] = True
                try:
                    process.terminate()
                except OSError:
                    pass
            finally:
                try:
                    process.stdin.close()
                except (BrokenPipeError, OSError):
                    pass
        else:
            total_us = (duration or 0) * 1_000_000
            for raw in process.stdout:
                if is_cancelled(cancel):
                    cancelled[0] = True
                    try:
                        process.terminate()
                    except OSError:
                        pass
                    break
                if not on_progress or not total_us:
                    continue
                line = raw.decode("utf-8", "replace").strip()
                if line.startswith("speed="):
                    value = line.split("=", 1)[1].strip()
                    if value and value != "N/A":
                        speed = " · ×%s" % value.rstrip("x")
                elif line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                    try:
                        done = int(line.split("=", 1)[1])
                    except ValueError:
                        continue
                    if done >= 0:
                        on_progress(min(0.99, done / total_us),
                                    "%s%s" % (label, speed))
    except KeyboardInterrupt:
        cancelled[0] = True
        try:
            process.terminate()
        except OSError:
            pass
        raise
    finally:
        stop.set()
        if process.stdout is not None:
            try:
                process.stdout.close()
            except OSError:
                pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except OSError:
                pass
            process.wait()
        reader.join(timeout=2)
        if process.stderr is not None:
            try:
                process.stderr.close()
            except OSError:
                pass
        if watcher is not None:
            watcher.join(timeout=1)

    if cancelled[0] or is_cancelled(cancel):
        raise Cancelled()
    if process.returncode != 0:
        message = "\n".join(list(errors)[-8:]) or "(sans message)"
        raise FFmpegError("ffmpeg a échoué (code %d) :\n%s"
                          % (process.returncode, message))


def _child_environment():
    """Environnement des ffmpeg enfants, sans les bibliothèques PyInstaller.

    PyInstaller ajoute son dossier ``_MEIPASS`` à ``LD_LIBRARY_PATH``.  Un
    ffmpeg système ou un pilote VAAPI chargerait alors le libstdc++ embarqué,
    souvent trop ancien pour les bibliothèques graphiques du système
    (GLIBCXX manquant), ce qui casse notamment l'initialisation VAAPI.
    """
    meipass = getattr(sys, "_MEIPASS", None)
    if not meipass or os.name == "nt":
        return None
    env = os.environ.copy()
    for name in ("LD_LIBRARY_PATH", "LD_PRELOAD"):
        value = env.get(name)
        if not value:
            continue
        entries = [entry for entry in value.split(os.pathsep)
                   if entry and os.path.realpath(entry)
                   != os.path.realpath(meipass)]
        if entries:
            env[name] = os.pathsep.join(entries)
        else:
            env.pop(name, None)
    return env


def hidden_window_kwargs():
    """Options subprocess : console masquée et environnement ffmpeg propre.

    Une application compilée sans console qui lance ffmpeg.exe ferait sinon
    apparaître une fenêtre noire à chaque probe, vignette ou conversion.
    """
    options = {}
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if flags:
            options["creationflags"] = flags
    environment = _child_environment()
    if environment is not None:
        options["env"] = environment
    return options


def _candidate_dirs():
    here = os.path.dirname(os.path.abspath(__file__))
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    roots = [os.path.join(here, "bin"), os.path.join(here, os.pardir, "bin"),
             os.path.join(exe_dir, "bin")]
    if getattr(sys, "frozen", False):
        roots.append(os.path.dirname(os.path.abspath(sys.executable)))
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            roots.append(os.path.join(meipass, "bin"))
            roots.append(meipass)
    return [os.path.normpath(root) for root in roots]


_working_cache = {}
_version_cache = {}


def _works(binary):
    """Vrai si le binaire s'exécute réellement (bibliothèques présentes)."""
    if binary in _working_cache:
        return _working_cache[binary]
    try:
        completed = subprocess.run(
            [binary, "-version"], capture_output=True, text=True, timeout=8,
            **hidden_window_kwargs())
        result = completed.returncode == 0
        # Le test de disponibilité fournit déjà la version : inutile de
        # relancer ffmpeg pour l'afficher dans l'interface.
        if result and os.path.basename(binary).lower().startswith("ffmpeg"):
            first = (completed.stdout or "").splitlines()
            pretty = (first[0].replace("ffmpeg version", "").strip().split(" ")[0]
                      if first else "")
            if pretty:
                _version_cache[binary] = pretty
    except (OSError, subprocess.SubprocessError):
        result = False
    _working_cache[binary] = result
    return result


def _find(name):
    suffix = ".exe" if os.name == "nt" else ""
    candidates = [os.path.join(directory, name + suffix)
                  for directory in _candidate_dirs()]
    in_path = shutil.which(name)
    if in_path:
        candidates.append(in_path)

    seen = set()
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK) \
                and _works(candidate):
            return candidate
    return None


def ffmpeg():
    """Chemin de ffmpeg, ou ``None`` s'il est absent."""
    return _find("ffmpeg")


def ffprobe():
    """Chemin de ffprobe, ou ``None`` s'il est absent."""
    return _find("ffprobe")


def require_ffmpeg():
    binary = ffmpeg()
    if binary is None:
        raise FFmpegMissingError(
            "ffmpeg est introuvable ou inutilisable : il est nécessaire pour "
            "encoder dans ce format. Installe-le (paquet ffmpeg) ou place un "
            "binaire valide à côté du programme.")
    return binary


def version(binary=None):
    """Version de ffmpeg (« 7.1 » par exemple), ou ``None``."""
    binary = binary or ffmpeg()
    if binary is None:
        return None
    if binary in _version_cache:
        return _version_cache[binary]
    try:
        out = subprocess.run(
            [binary, "-hide_banner", "-version"], capture_output=True,
            text=True, timeout=20, **hidden_window_kwargs()).stdout
        first = out.splitlines()[0] if out else ""
        pretty = first.replace("ffmpeg version", "").strip().split(" ")[0]
        _version_cache[binary] = pretty or None
    except (OSError, subprocess.SubprocessError):
        _version_cache[binary] = None
    return _version_cache[binary]


def filters_available(binary=None):
    """Ensemble des filtres audio connus de ffmpeg (pour l'étirement de clips)."""
    binary = binary or ffmpeg()
    if binary is None:
        return set()
    try:
        out = subprocess.run([binary, "-hide_banner", "-filters"],
                             capture_output=True, text=True, timeout=20,
                             **hidden_window_kwargs()).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    names = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3 and not line.startswith("Filters:"):
            names.add(parts[1])
    return names


_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)")
_CHANNELS = {"mono": 1, "stereo": 2, "2.1": 3, "quad": 4, "5.1": 6, "7.1": 8}
_RATE_RE = re.compile(r"(\d+)\s*Hz")
_AUDIO_RE = re.compile(r"Stream #\d+:\d+.*: Audio: ([a-z0-9_]+).*?")


def _probe_with_ffmpeg(path, info):
    """Analyse de secours quand ffprobe n'est pas disponible.

    ``ffmpeg -i fichier`` écrit les informations dans stderr puis se termine en
    erreur : on récupère la durée, le codec, la fréquence et le nombre de canaux.
    """
    binary = ffmpeg()
    if binary is None:
        return info
    try:
        completed = subprocess.run([binary, "-hide_banner", "-i", path],
                                   capture_output=True, text=True, timeout=60,
                                   **hidden_window_kwargs())
    except (OSError, subprocess.SubprocessError):
        return info
    text = completed.stderr or ""

    match = _DURATION_RE.search(text)
    if match:
        hours, minutes, seconds = match.groups()
        info["duration"] = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    match = _RATE_RE.search(text)
    if match:
        info["sample_rate"] = int(match.group(1))
    match = _AUDIO_RE.search(text)
    if match:
        info["codec"] = match.group(1)
        info["audio_streams"] = 1
        for name, count in _CHANNELS.items():
            if name in text:
                info["channels"] = count
                break
    return info


def attached_picture(path):
    """Index de la pochette intégrée (attached_pic), ou ``None``.

    Sert à distinguer une vraie piste vidéo d'une jaquette audio quand un
    fichier MP4/MKV est converti comme de l'audio.
    """
    binary = ffprobe()
    if binary is None:
        return None
    command = [binary, "-v", "error", "-print_format", "json",
               "-show_streams", path]
    try:
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=30, **hidden_window_kwargs())
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0 or not completed.stdout:
        return None
    try:
        streams = json.loads(completed.stdout).get("streams", [])
    except json.JSONDecodeError:
        return None
    for stream in streams:
        if (stream.get("codec_type") == "video"
                and (stream.get("disposition") or {}).get("attached_pic")):
            try:
                return int(stream.get("index"))
            except (TypeError, ValueError):
                return None
    return None


def probe(path):
    """Informations générales sur un fichier média (via ffprobe).

    Retourne un dictionnaire ``{duration, sample_rate, channels, codec,
    format, audio_streams}`` ; les valeurs inconnues sont ``None``.
    """
    info = {"duration": None, "sample_rate": None, "channels": None,
            "codec": None, "format": None, "audio_streams": 0}
    binary = ffprobe()
    if binary is None:
        return _probe_with_ffmpeg(path, info)
    command = [binary, "-v", "error", "-print_format", "json",
               "-show_format", "-show_streams", path]
    try:
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=60, **hidden_window_kwargs())
    except (OSError, subprocess.SubprocessError):
        return info
    if completed.returncode != 0 or not completed.stdout:
        return info
    try:
        data = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return info

    audio = [stream for stream in data.get("streams", [])
             if stream.get("codec_type") == "audio"]
    info["audio_streams"] = len(audio)
    if audio:
        first = audio[0]
        info["codec"] = first.get("codec_name")
        info["channels"] = first.get("channels")
        try:
            info["sample_rate"] = int(first.get("sample_rate"))
        except (TypeError, ValueError):
            info["sample_rate"] = None
    try:
        info["duration"] = float(data.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        info["duration"] = None
    info["format"] = data.get("format", {}).get("format_name")
    return info
