"""Vérification manuelle des mises à jour via l'API GitHub Releases."""

from __future__ import annotations

import json
import re
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass

from . import __version__

REPOSITORY = "bastlas/convertia-studio"
API_URL = "https://api.github.com/repos/%s/releases/latest" % REPOSITORY
RELEASES_URL = "https://github.com/%s/releases" % REPOSITORY


class UpdateError(Exception):
    """La vérification des mises à jour a échoué."""


@dataclass
class Release:
    tag: str
    version: tuple
    url: str
    notes: str = ""


def _version(text):
    numbers = re.findall(r"\d+", str(text))
    return tuple(int(number) for number in numbers[:4])


def is_newer(remote, current=__version__):
    return _version(remote) > _version(current)


def _ssl_context():
    """Contexte TLS avec un bundle de CA fiable, y compris en PyInstaller."""
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001 - repli sur les CA du système
        return ssl.create_default_context()


def latest(timeout=8):
    """Retourne la dernière Release GitHub."""
    request = urllib.request.Request(
        API_URL, headers={"User-Agent": "Convertia-Studio/%s" % __version__,
                          "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout,
                                    context=_ssl_context()) as response:
            data = json.load(response)
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise UpdateError("impossible de contacter GitHub : %s" % error) from error
    tag = data.get("tag_name") or ""
    if not tag:
        raise UpdateError("réponse GitHub sans numéro de version")
    url = data.get("html_url") or RELEASES_URL
    return Release(tag=tag, version=_version(tag), url=url,
                   notes=data.get("body") or "")


def check(current=__version__, timeout=8):
    """Retourne ``(mise_à_jour_disponible, Release)``."""
    release = latest(timeout=timeout)
    return is_newer(release.tag, current), release
