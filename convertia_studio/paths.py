"""Utilitaires de chemins.

Sous Windows, deux chemins qui ne diffèrent que par la casse désignent le même
fichier : les comparaisons d'identité doivent en tenir compte pour ne jamais
écraser la source d'une conversion.
"""

from __future__ import annotations

import os


def normalize_path(path):
    """Chemin absolu normalisé pour comparaison (casse comprise sous Windows)."""
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def same_path(first, second):
    """Vrai si les deux chemins désignent le même fichier."""
    if first is None or second is None:
        return False
    return normalize_path(first) == normalize_path(second)
