"""Annulation coopérative des conversions.

Un :class:`CancelToken` est créé par un worker et passé aux moteurs.  Les
moteurs vérifient le jeton entre les étapes et, pour ffmpeg, le processus est
terminé dès que l'annulation est demandée.
"""

from __future__ import annotations

import threading


class Cancelled(Exception):
    """La conversion a été annulée par l'utilisateur."""


class CancelToken:
    """Jeton d'annulation partagé entre le fil graphique et un worker."""

    def __init__(self):
        self._event = threading.Event()

    def cancel(self):
        self._event.set()

    def is_set(self):
        return self._event.is_set()


def is_cancelled(token):
    """Vrai si ``token`` demande l'annulation (jeton ou fonction)."""
    if token is None:
        return False
    if callable(token):
        return bool(token())
    return bool(token.is_set())
