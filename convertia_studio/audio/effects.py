"""Traitements audio avancés : extrait, fondus, tempo, égaliseur, loudness.

Les réglages sont transportés dans le dictionnaire ``options`` partagé par
l'interface, la ligne de commande et le traitement par lot :

* ``start`` / ``end`` : bornes de l'extrait en secondes (``end`` absent = fin) ;
* ``fade_in`` / ``fade_out`` : durées des fondus, en secondes ;
* ``tempo`` : vitesse de lecture sans changer la hauteur (1.0 = original) ;
* ``bass_db`` / ``treble_db`` : gains des graves et des aigus, en dB ;
* ``normalize`` : cible de loudness EBU R128 en LUFS (ex. ``"-16"``).

Le module construit la chaîne de filtres ffmpeg correspondante et fournit
aussi un repli numpy (extrait et fondus) quand ffmpeg est absent.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

#: Choix de normalisation proposés dans l'interface (libellé, cible LUFS)
NORMALIZE_CHOICES = (
    ("Aucune", None),
    ("Loudness −16 LUFS (web / podcast)", "-16"),
    ("Loudness −14 LUFS (puissant)", "-14"),
    ("Loudness −23 LUFS (diffusion)", "-23"),
)

#: Choix de vitesse proposés dans l'interface (libellé, facteur)
TEMPO_CHOICES = (
    ("0,5×", 0.5),
    ("0,75×", 0.75),
    ("1× (original)", 1.0),
    ("1,25×", 1.25),
    ("1,5×", 1.5),
    ("2×", 2.0),
)

#: Bornes des réglages
MAX_GAIN_DB = 12.0
TEMPO_MIN = 0.25
TEMPO_MAX = 4.0
LUFS_MIN = -40.0
LUFS_MAX = -5.0

#: Filtre de normalisation EBU R128 (vrai pic limité à -1,5 dBTP)
LOUDNORM_TP = -1.5
LOUDNORM_LRA = 11.0


class TreatmentError(ValueError):
    """Réglage audio avancé invalide ou impossible à appliquer."""


def parse_time(text, default=None):
    """Lit « 83 », « 1:23 » ou « 1:02:03 » et retourne des secondes."""
    if text is None:
        return default
    if isinstance(text, (int, float)):
        return float(text)
    text = str(text).strip().replace(",", ".")
    if not text:
        return default
    parts = text.split(":")
    try:
        values = [float(part) for part in parts]
    except ValueError as error:
        raise TreatmentError("temps invalide : %r" % text) from error
    if len(values) == 1:
        return values[0]
    if len(values) == 2:
        return values[0] * 60 + values[1]
    if len(values) == 3:
        return values[0] * 3600 + values[1] * 60 + values[2]
    raise TreatmentError("temps invalide : %r" % text)


def format_db(value):
    """Gain signé à la française (« +3 dB », « −2 dB », « 0 dB »)."""
    if abs(value) < 1e-9:
        return "0 dB"
    if value > 0:
        return ("+%g dB" % value).replace(".", ",")
    return ("−%g dB" % abs(value)).replace(".", ",")


def format_seconds(value):
    """Formate des secondes à la française (« 1:05,5 », « 42,0 s »)."""
    value = max(0.0, float(value))
    if value < 60.0:
        text = ("%.1f" % value).replace(".", ",")
        return "%s s" % text
    tenths = int(round(value * 10))
    hours, tenths = divmod(tenths, 36000)
    minutes, tenths = divmod(tenths, 600)
    seconds = tenths / 10.0
    if hours:
        return ("%d:%02d:%04.1f" % (hours, minutes, seconds)).replace(".", ",")
    return ("%d:%04.1f" % (minutes, seconds)).replace(".", ",")


def _number(value, label, default=0.0):
    if value is None or value == "":
        return default
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise TreatmentError("%s invalide : %r" % (label, value)) from error
    if not math.isfinite(number):
        raise TreatmentError("%s doit être un nombre fini" % label)
    return number


@dataclass(frozen=True)
class Treatment:
    """Réglages audio avancés validés."""

    start: float = 0.0
    end: float | None = None
    fade_in: float = 0.0
    fade_out: float = 0.0
    normalize: float | None = None
    tempo: float = 1.0
    bass_db: float = 0.0
    treble_db: float = 0.0

    @property
    def trimmed(self):
        return self.start > 0.0 or self.end is not None

    @property
    def needs_ffmpeg(self):
        """Vrai si un filtre ffmpeg est indispensable (hors extrait/fondus)."""
        return (self.normalize is not None
                or abs(self.tempo - 1.0) > 1e-9
                or abs(self.bass_db) > 1e-9
                or abs(self.treble_db) > 1e-9)

    @property
    def active(self):
        return (self.trimmed or self.fade_in > 0.0 or self.fade_out > 0.0
                or self.needs_ffmpeg)

    def describe(self):
        """Résumé court en français, ou chaîne vide si aucun traitement."""
        parts = []
        if self.trimmed:
            end = ("fin" if self.end is None
                   else format_seconds(self.end))
            parts.append("extrait %s → %s" % (format_seconds(self.start), end))
        if self.fade_in > 0.0:
            parts.append("fondu entrée %s" % format_seconds(self.fade_in))
        if self.fade_out > 0.0:
            parts.append("fondu sortie %s" % format_seconds(self.fade_out))
        if abs(self.tempo - 1.0) > 1e-9:
            parts.append("vitesse %s×" % ("%g" % self.tempo).replace(".", ","))
        if self.normalize is not None:
            parts.append("normalisation %s LUFS"
                         % ("%g" % self.normalize).replace(".", ",")
                         .replace("-", "−"))
        if abs(self.bass_db) > 1e-9:
            parts.append("graves " + format_db(self.bass_db))
        if abs(self.treble_db) > 1e-9:
            parts.append("aigus " + format_db(self.treble_db))
        return " · ".join(parts)


def from_options(options):
    """Construit un :class:`Treatment` à partir du dictionnaire d'options."""
    options = options or {}
    start = _number(options.get("start"), "début de l'extrait", 0.0)
    raw_end = options.get("end")
    end = None if raw_end is None or raw_end == "" else _number(
        raw_end, "fin de l'extrait")
    fade_in = _number(options.get("fade_in"), "fondu d'entrée", 0.0)
    fade_out = _number(options.get("fade_out"), "fondu de sortie", 0.0)
    tempo = _number(options.get("tempo"), "vitesse", 1.0)
    bass_db = _number(options.get("bass_db"), "gain des graves", 0.0)
    treble_db = _number(options.get("treble_db"), "gain des aigus", 0.0)
    raw_normalize = options.get("normalize")
    normalize = None
    if raw_normalize not in (None, "", False):
        normalize = _number(raw_normalize, "cible de normalisation")

    if start < 0.0:
        raise TreatmentError("le début de l'extrait doit être positif")
    if end is not None and end <= start:
        raise TreatmentError(
            "la fin de l'extrait (%.1f s) doit être après le début (%.1f s)"
            % (end, start))
    if fade_in < 0.0 or fade_out < 0.0:
        raise TreatmentError("les durées de fondu doivent être positives")
    if not TEMPO_MIN <= tempo <= TEMPO_MAX:
        raise TreatmentError(
            "la vitesse doit être comprise entre %g× et %g×"
            % (TEMPO_MIN, TEMPO_MAX))
    if abs(bass_db) > MAX_GAIN_DB or abs(treble_db) > MAX_GAIN_DB:
        raise TreatmentError(
            "les gains des graves et des aigus doivent rester entre −%g et "
            "+%g dB" % (MAX_GAIN_DB, MAX_GAIN_DB))
    if normalize is not None and not LUFS_MIN <= normalize <= LUFS_MAX:
        raise TreatmentError(
            "la cible de loudness doit être comprise entre %g et %g LUFS"
            % (LUFS_MIN, LUFS_MAX))
    return Treatment(start=start, end=end, fade_in=fade_in, fade_out=fade_out,
                     normalize=normalize, tempo=tempo, bass_db=bass_db,
                     treble_db=treble_db)


def effective_duration(source_duration, treatment):
    """Durée de sortie après extrait et changement de vitesse."""
    if source_duration is None:
        if treatment.end is None:
            return None
        length = treatment.end - treatment.start
    else:
        end = source_duration
        if treatment.end is not None:
            end = min(end, treatment.end)
        length = end - treatment.start
    return max(0.0, length) / treatment.tempo


def validate(treatment, source_duration=None):
    """Vérifie que les traitements sont applicables à la source."""
    if source_duration is not None:
        if source_duration <= 0.0:
            raise TreatmentError("la source ne contient aucun son exploitable")
        if treatment.start >= source_duration - 1e-6:
            raise TreatmentError(
                "le début de l'extrait (%.1f s) dépasse la durée de la source "
                "(%.1f s)" % (treatment.start, source_duration))
        if (treatment.end is not None
                and treatment.end > source_duration + 0.05):
            raise TreatmentError(
                "la fin de l'extrait (%.1f s) dépasse la durée de la source "
                "(%.1f s)" % (treatment.end, source_duration))
    duration = effective_duration(source_duration, treatment)
    if duration is not None and duration <= 1e-6:
        raise TreatmentError("l'extrait sélectionné est vide")
    if treatment.fade_in > 0.0:
        if duration is None:
            raise TreatmentError(
                "durée de la source inconnue : impossible de placer le fondu "
                "d'entrée")
        if treatment.fade_in > duration + 1e-6:
            raise TreatmentError(
                "le fondu d'entrée (%.1f s) dépasse la durée de la sortie "
                "(%.1f s)" % (treatment.fade_in, duration))
    if treatment.fade_out > 0.0:
        if duration is None:
            raise TreatmentError(
                "durée de la source inconnue : impossible de placer le fondu "
                "de sortie")
        if treatment.fade_out > duration + 1e-6:
            raise TreatmentError(
                "le fondu de sortie (%.1f s) dépasse la durée de la sortie "
                "(%.1f s)" % (treatment.fade_out, duration))
    if (treatment.fade_in > 0.0 and treatment.fade_out > 0.0
            and treatment.fade_in + treatment.fade_out > duration + 1e-6):
        raise TreatmentError(
            "la somme des fondus (%.1f s) dépasse la durée de la sortie "
            "(%.1f s)" % (treatment.fade_in + treatment.fade_out, duration))


def _atempo_chain(tempo):
    """Découpe un facteur de tempo en maillons acceptés par atempo."""
    if abs(tempo - 1.0) <= 1e-9:
        return []
    factors = []
    remaining = tempo
    while remaining > 2.0 + 1e-9:
        factors.append(2.0)
        remaining /= 2.0
    while remaining < 0.5 - 1e-9:
        factors.append(0.5)
        remaining /= 0.5
    if abs(remaining - 1.0) > 1e-9 or not factors:
        factors.append(remaining)
    return ["atempo=%.6f" % factor for factor in factors]


def filter_chain(treatment, source_duration=None, source_rate=None,
                 target_rate=None):
    """Chaîne ``-af`` ffmpeg correspondant aux traitements (ou chaîne vide)."""
    filters = []
    if treatment.trimmed:
        pieces = []
        if treatment.start > 0.0:
            pieces.append("start=%.6f" % treatment.start)
        if treatment.end is not None:
            pieces.append("end=%.6f" % treatment.end)
        filters.append("atrim=" + ":".join(pieces))
        filters.append("asetpts=PTS-STARTPTS")

    filters.extend(_atempo_chain(treatment.tempo))

    if abs(treatment.bass_db) > 1e-9:
        filters.append("bass=g=%.3f:f=100" % treatment.bass_db)
    if abs(treatment.treble_db) > 1e-9:
        filters.append("treble=g=%.3f:f=8000" % treatment.treble_db)

    duration = effective_duration(source_duration, treatment)
    if treatment.fade_in > 0.0:
        filters.append("afade=t=in:st=0:d=%.6f" % treatment.fade_in)
    if treatment.fade_out > 0.0:
        # validate() garantit que la durée est connue et assez longue.
        start = max(0.0, (duration or 0.0) - treatment.fade_out)
        filters.append("afade=t=out:st=%.6f:d=%.6f"
                       % (start, treatment.fade_out))

    if treatment.normalize is not None:
        filters.append("loudnorm=I=%.2f:TP=%.2f:LRA=%.2f"
                       % (treatment.normalize, LOUDNORM_TP, LOUDNORM_LRA))
        # loudnorm rééchantillonne à 192 kHz : on revient à la fréquence
        # demandée (ou à celle de la source).
        rate = target_rate or source_rate
        if not rate:
            rate = 48000
        try:
            rate = int(round(float(rate)))
        except (TypeError, ValueError):
            rate = 48000
        if rate > 0:
            filters.append("aresample=%d" % rate)
    return ",".join(filters)


def apply_to_samples(samples, rate, treatment):
    """Applique extrait et fondus à un tableau numpy (repli sans ffmpeg)."""
    if treatment.needs_ffmpeg:
        raise TreatmentError(
            "ffmpeg est nécessaire pour la vitesse, l'égaliseur ou la "
            "normalisation audio")
    data = np.asarray(samples)
    original = len(data)
    start = int(round(treatment.start * rate))
    end = original
    if treatment.end is not None:
        end = min(end, int(round(treatment.end * rate)))
    data = data[max(0, start):max(0, end)]
    if data.size == 0:
        raise TreatmentError("l'extrait sélectionné est vide")
    if (treatment.fade_in > 0.0 or treatment.fade_out > 0.0) and rate:
        data = data.astype(np.float32, copy=True)
        length = len(data)
        if treatment.fade_in > 0.0:
            count = min(length, int(round(treatment.fade_in * rate)))
            if count > 0:
                ramp = (np.arange(count, dtype=np.float32) / count)
                data[:count] *= ramp[:, None]
        if treatment.fade_out > 0.0:
            count = min(length, int(round(treatment.fade_out * rate)))
            if count > 0:
                ramp = (np.arange(count, dtype=np.float32)[::-1] / count)
                data[length - count:] *= ramp[:, None]
    return np.ascontiguousarray(data, dtype=np.float32)
