"""Détection des encodeurs vidéo matériels (H.265).

La détection ne se contente pas de lire ``ffmpeg -encoders`` : chaque backend
subit un micro-encodage réel, car un encodeur peut être compilé sans pilote ni
périphérique utilisable.  Le résultat est mis en cache pour la session.

Priorité : NVENC, puis QSV, puis AMF, puis VAAPI.  Sur AMD, VAAPI est utilisé
sous Linux et AMF sous Windows.
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass

from .. import ffmpeg_tools

#: Résolution minuscule pour le test d'initialisation (aucun fichier écrit).
_PROBE_SOURCE = "color=c=black:s=256x144:r=25:d=0.4"
_PROBE_TIMEOUT = 12

_PRIORITIES = {
    "nvenc": 40,
    "qsv": 30,
    "amf": 20,
    "vaapi": 10,
}

_LABELS = {
    "nvenc": "NVIDIA NVENC",
    "qsv": "Intel QSV",
    "amf": "AMD AMF",
    "vaapi": "VAAPI",
}


@dataclass(frozen=True)
class HardwareEncoder:
    """Un backend matériel validé par un essai réel."""

    key: str                 # vaapi / nvenc / qsv / amf
    label: str
    device: str | None = None
    binary: str | None = None
    priority: int = 0
    codecs: tuple = ("hevc", "h264")

    def encoder(self, codec="hevc"):
        return "%s_%s" % (codec, self.key)

    def supports(self, codec):
        return codec in self.codecs


_lock = threading.Lock()
_cache = None
_encoder_cache = {}


def _binaries():
    """ffmpeg embarqué, puis celui du système s'il est différent.

    Le binaire statique Linux est privilégié pour les conversions, mais il
    peut être compilé sans VAAPI ; le ffmpeg de la distribution est alors
    utilisé pour l'accélération matérielle.
    """
    binaries = []
    for path in (ffmpeg_tools.ffmpeg(), shutil.which("ffmpeg")):
        if not path:
            continue
        path = os.path.realpath(path)
        if path not in binaries:
            binaries.append(path)
    return binaries


def _hardware_encoders(binary):
    """Encodeurs H.264/H.265 matériels annoncés par un binaire ffmpeg."""
    if binary in _encoder_cache:
        return _encoder_cache[binary]
    names = set()
    try:
        completed = subprocess.run(
            [binary, "-hide_banner", "-encoders"], capture_output=True,
            text=True, timeout=30, **ffmpeg_tools.hidden_window_kwargs())
        for line in (completed.stdout or "").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0].startswith("V"):
                if parts[1].startswith(("hevc_", "h264_")):
                    names.add(parts[1])
    except (OSError, subprocess.SubprocessError):
        names = set()
    _encoder_cache[binary] = names
    return names


def _vaapi_devices():
    override = os.environ.get("CONVERTIA_VAAPI_DEVICE")
    if override:
        return [override]
    if os.name == "nt":
        return []
    return sorted(glob.glob("/dev/dri/renderD*"))


def _vaapi_label(device):
    node = os.path.basename(device)
    vendor_file = os.path.join("/sys/class/drm", node, "device", "vendor")
    try:
        with open(vendor_file, "r", encoding="ascii") as handle:
            vendor = handle.read().strip().lower()
    except OSError:
        vendor = ""
    names = {"0x1002": "AMD", "0x8086": "Intel", "0x10de": "NVIDIA"}
    name = names.get(vendor)
    return "%s (VAAPI)" % name if name else "VAAPI"


def _probe(binary, key, codec="hevc", device=None):
    """Vérifie qu'un encodeur s'initialise réellement sur cette machine."""
    command = [binary, "-hide_banner", "-loglevel", "error", "-nostdin",
               "-y"]
    filters = "format=nv12"
    if key == "vaapi":
        if not device:
            return False
        command += ["-vaapi_device", device]
        filters += ",hwupload"
    command += ["-f", "lavfi", "-i", _PROBE_SOURCE, "-an",
                "-vf", filters, "-c:v", "%s_%s" % (codec, key),
                "-f", "null", "-"]
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=_PROBE_TIMEOUT,
            **ffmpeg_tools.hidden_window_kwargs())
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


def detect(refresh=False):
    """Encodeurs H.265 réellement utilisables (liste triée par priorité)."""
    global _cache
    with _lock:
        if _cache is not None and not refresh:
            return _cache
        found = []
        seen = set()
        for binary in _binaries():
            advertised = _hardware_encoders(binary)
            for key in ("nvenc", "qsv", "amf"):
                if key in seen:
                    continue
                codecs = tuple(codec for codec in ("hevc", "h264")
                               if "%s_%s" % (codec, key) in advertised
                               and _probe(binary, key, codec))
                if codecs:
                    seen.add(key)
                    found.append(HardwareEncoder(
                        key=key, label=_LABELS[key], binary=binary,
                        priority=_PRIORITIES[key], codecs=codecs))
            if "vaapi" not in seen:
                for device in _vaapi_devices():
                    codecs = tuple(codec for codec in ("hevc", "h264")
                                   if "%s_vaapi" % codec in advertised
                                   and _probe(binary, "vaapi", codec, device))
                    if codecs:
                        seen.add("vaapi")
                        found.append(HardwareEncoder(
                            key="vaapi", label=_vaapi_label(device),
                            device=device, binary=binary,
                            priority=_PRIORITIES["vaapi"], codecs=codecs))
                        break
        found.sort(key=lambda encoder: encoder.priority, reverse=True)
        _cache = tuple(found)
        return _cache


def clear_cache():
    """Oublie le résultat (tests, branchement d'un GPU à chaud)."""
    global _cache
    with _lock:
        _cache = None
        _encoder_cache.clear()


def label_for(key):
    """Libellé lisible d'un backend demandé (même s'il est absent)."""
    return _LABELS.get(key or "", key or "processeur")
