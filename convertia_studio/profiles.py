"""Profils de conversion nommés, stockés dans un fichier JSON.

Un profil contient le format de sortie et les réglages non liés à la source
(qualité, débit, métadonnées…).  Le fichier est séparé des préférences de
fenêtre pour rester lisible et facile à sauvegarder.
"""

from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
from pathlib import Path

KINDS = ("audio", "image", "video")


def config_directory():
    """Dossier de configuration de l'application."""
    override = os.environ.get("CONVERTIA_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "convertia-studio"


class ProfileStore:
    """Lecture/écriture atomique des profils nommés."""

    def __init__(self, path=None):
        self.path = Path(path) if path else config_directory() / "profiles.json"
        self._data = self._load()

    def _load(self):
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, json.JSONDecodeError):
            return {"version": 1, "profiles": {kind: {} for kind in KINDS}}
        if not isinstance(data, dict):
            return {"version": 1, "profiles": {kind: {} for kind in KINDS}}
        profiles = data.get("profiles")
        if not isinstance(profiles, dict):
            profiles = {}
        clean = {"version": 1, "profiles": {}}
        for kind in KINDS:
            entries = profiles.get(kind)
            clean["profiles"][kind] = entries if isinstance(entries, dict) else {}
        return clean

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(
            dir=self.path.parent, prefix=".profiles-", suffix=".json")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(self._data, stream, ensure_ascii=False, indent=2)
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def names(self, kind):
        if kind not in KINDS:
            return []
        return sorted(self._data["profiles"].get(kind, {}))

    def get(self, kind, name):
        if kind not in KINDS:
            return None
        profile = self._data["profiles"].get(kind, {}).get(name)
        return copy.deepcopy(profile) if profile is not None else None

    def save(self, kind, name, profile):
        name = str(name).strip()
        if kind not in KINDS:
            raise ValueError("famille de profil inconnue : %r" % kind)
        if not name:
            raise ValueError("le nom du profil ne peut pas être vide")
        if len(name) > 80:
            raise ValueError("le nom du profil est trop long")
        if not isinstance(profile, dict):
            raise ValueError("profil invalide")
        self._data["profiles"].setdefault(kind, {})[name] = copy.deepcopy(
            profile)
        self._save()
        return name

    def delete(self, kind, name):
        if kind not in KINDS:
            return False
        profiles = self._data["profiles"].get(kind, {})
        if name not in profiles:
            return False
        del profiles[name]
        self._save()
        return True
