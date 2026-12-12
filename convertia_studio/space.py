"""Contrôle de l'espace disque avant l'écriture d'un fichier.

Un encodage peut être long : mieux vaut refuser immédiatement quand la
destination n'a manifestement pas la place nécessaire.  La marge couvre les
métadonnées, le conteneur et les arrondis des estimations.
"""

from __future__ import annotations

import shutil

MARGIN_BYTES = 32 * 1024 * 1024


class SpaceError(Exception):
    """Espace insuffisant sur le disque de destination."""


def human_size(size):
    size = float(size)
    if size < 1024:
        return "%d o" % round(size)
    for unit in ("Kio", "Mio", "Gio", "Tio"):
        size /= 1024.0
        if size < 1024 or unit == "Tio":
            text = "%.1f" % size if size < 100 else "%.0f" % size
            return "%s %s" % (text.replace(".", ","), unit)
    return "%.1f Tio" % size


def ensure_space(directory, needed, label="conversion"):
    """Lève :class:`SpaceError` si ``directory`` n'a pas ``needed`` + marge.

    Les systèmes de fichiers qui ne savent pas répondre (certains montages
    réseau) sont ignorés : on ne bloque pas une conversion pour un contrôle
    indisponible.
    """
    try:
        usage = shutil.disk_usage(directory or ".")
    except OSError:
        return
    required = max(0, int(needed)) + MARGIN_BYTES
    if usage.free >= required:
        return
    raise SpaceError(
        "espace disque insuffisant dans %s : %s libres, environ %s "
        "nécessaires pour %s. Libérez de la place puis réessayez."
        % (directory or ".", human_size(usage.free), human_size(required),
           label))
