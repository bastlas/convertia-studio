"""Utilitaires de chemins.

Sous Windows, deux chemins qui ne diffèrent que par la casse désignent le même
fichier : les comparaisons d'identité doivent en tenir compte pour ne jamais
écraser la source d'une conversion. Les liens symboliques et physiques sont
résolus pour la même raison.
"""

from __future__ import annotations

import os


def normalize_path(path):
    """Chemin absolu normalisé pour comparaison (liens et casse résolus)."""
    return os.path.normcase(os.path.realpath(os.fspath(path)))


def same_path(first, second):
    """Vrai si les deux chemins désignent le même fichier réel."""
    if first is None or second is None:
        return False
    try:
        if os.path.exists(first) and os.path.exists(second):
            return os.path.samefile(first, second)
    except (OSError, ValueError):
        pass
    return normalize_path(first) == normalize_path(second)
