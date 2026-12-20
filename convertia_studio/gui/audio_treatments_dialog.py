"""Fenêtre de configuration des traitements audio avancés."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QHBoxLayout,
                               QLabel, QMessageBox, QVBoxLayout)

from ..audio import effects
from . import widgets


class AudioTreatmentsDialog(QDialog):
    """Extrait, fondus, normalisation, tempo et égaliseur audio."""

    def __init__(self, state=None, duration=None, parent=None):
        super().__init__(parent)
        self._duration = duration if duration and duration > 0 else None
        self._state = dict(state or {})
        self.setWindowTitle("Traitements audio")
        self.setMinimumWidth(580)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(12)

        title = QLabel("Traitements audio")
        title.setObjectName("H2")
        layout.addWidget(title)
        hint = QLabel("Extrait, fondus, normalisation EBU R128, vitesse sans "
                      "changement de hauteur et égaliseur.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.start_spin = self._time_spin()
        self.end_spin = self._time_spin()
        self.fade_in_spin = self._time_spin()
        self.fade_out_spin = self._time_spin()
        self.bass_spin = self._db_spin()
        self.treble_spin = self._db_spin()
        self.normalize_combo = QComboBox()
        for label, value in effects.NORMALIZE_CHOICES:
            self.normalize_combo.addItem(label, value)
        self.normalize_combo.setToolTip(
            "Normalise le volume perçu (EBU R128) : utile pour égaliser "
            "plusieurs pistes ou fichiers.")
        self.tempo_combo = QComboBox()
        for label, value in effects.TEMPO_CHOICES:
            self.tempo_combo.addItem(label, value)
        self.tempo_combo.setToolTip(
            "Modifie la vitesse de lecture sans changer la hauteur (tempo). "
            "La durée et le poids estimé suivent.")

        extract = QHBoxLayout()
        extract.setSpacing(6)
        extract.addWidget(self.start_spin, 1)
        arrow = QLabel("→")
        arrow.setObjectName("Faint")
        extract.addWidget(arrow, 0)
        extract.addWidget(self.end_spin, 1)
        layout.addLayout(self._row("Extrait", extract))

        fades = QHBoxLayout()
        fades.setSpacing(6)
        enter = QLabel("Entrée")
        enter.setObjectName("Faint")
        fades.addWidget(enter)
        fades.addWidget(self.fade_in_spin, 1)
        leave = QLabel("Sortie")
        leave.setObjectName("Faint")
        fades.addWidget(leave)
        fades.addWidget(self.fade_out_spin, 1)
        layout.addLayout(self._row("Fondu", fades))

        normalize_row = QHBoxLayout()
        normalize_row.addWidget(self.normalize_combo, 1)
        layout.addLayout(self._row("Normalisation", normalize_row))

        tempo_row = QHBoxLayout()
        tempo_row.addWidget(self.tempo_combo, 1)
        layout.addLayout(self._row("Vitesse (tempo)", tempo_row))

        equalizer = QHBoxLayout()
        equalizer.setSpacing(6)
        bass_label = QLabel("Graves")
        bass_label.setObjectName("Faint")
        equalizer.addWidget(bass_label)
        equalizer.addWidget(self.bass_spin, 1)
        treble_label = QLabel("Aigus")
        treble_label.setObjectName("Faint")
        equalizer.addWidget(treble_label)
        equalizer.addWidget(self.treble_spin, 1)
        layout.addLayout(self._row("Égaliseur", equalizer))

        self.summary = QLabel("")
        self.summary.setObjectName("Faint")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.warning = QLabel("")
        self.warning.setWordWrap(True)
        self.warning.setStyleSheet("color: #e8b55a;")
        self.warning.setVisible(False)
        layout.addWidget(self.warning)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.reset_button = widgets.small_ghost("Réinitialiser")
        self.reset_button.setToolTip(
            "Remet extrait, fondus, normalisation, vitesse et égaliseur à zéro.")
        self.reset_button.clicked.connect(self._reset)
        buttons.addWidget(self.reset_button)
        buttons.addStretch(1)
        cancel = widgets.GhostButton("Annuler")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.apply_button = widgets.NeonButton("Appliquer", icon_kind="spark")
        self.apply_button.setMinimumWidth(136)
        self.apply_button.clicked.connect(self._accept)
        buttons.addWidget(self.apply_button)
        layout.addLayout(buttons)

        self._load_state()
        for spin in (self.start_spin, self.end_spin, self.fade_in_spin,
                     self.fade_out_spin, self.bass_spin, self.treble_spin):
            spin.valueChanged.connect(self._update_summary)
        self.normalize_combo.currentIndexChanged.connect(self._update_summary)
        self.tempo_combo.currentIndexChanged.connect(self._update_summary)
        self._update_summary()

    @staticmethod
    def _row(caption_text, content):
        row = QHBoxLayout()
        row.setSpacing(10)
        caption = QLabel(caption_text.upper())
        caption.setObjectName("SectionLabel")
        caption.setFixedWidth(112)
        caption.setAlignment(Qt.AlignmentFlag.AlignLeft |
                             Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(caption, 0)
        row.addLayout(content, 1)
        return row

    @staticmethod
    def _time_spin():
        spin = QDoubleSpinBox()
        spin.setDecimals(1)
        spin.setSingleStep(0.5)
        spin.setRange(0.0, 359999.0)
        spin.setSuffix(" s")
        spin.setKeyboardTracking(False)
        spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        spin.setMinimumWidth(96)
        return spin

    @staticmethod
    def _db_spin():
        spin = QDoubleSpinBox()
        spin.setDecimals(1)
        spin.setSingleStep(1.0)
        spin.setRange(-effects.MAX_GAIN_DB, effects.MAX_GAIN_DB)
        spin.setSuffix(" dB")
        spin.setKeyboardTracking(False)
        spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        spin.setMinimumWidth(90)
        spin.setToolTip("Gain en décibels (0 = neutre, positif = renforcé, "
                        "négatif = atténué).")
        return spin

    def _load_state(self):
        state = self._state
        duration = self._duration
        for spin in (self.start_spin, self.end_spin):
            spin.blockSignals(True)
            spin.setRange(0.0, duration if duration else 359999.0)
        start = state.get("start") or 0.0
        end = state.get("end")
        if duration is not None:
            start = max(0.0, min(duration, float(start)))
            end_value = duration if end is None else max(0.0, min(
                duration, float(end)))
        else:
            start = 0.0
            end_value = 0.0
        self.start_spin.setValue(start)
        self.end_spin.setValue(end_value)
        self.fade_in_spin.setValue(max(0.0, float(
            state.get("fade_in") or 0.0)))
        self.fade_out_spin.setValue(max(0.0, float(
            state.get("fade_out") or 0.0)))
        normalize = state.get("normalize")
        index = self.normalize_combo.findData(normalize)
        if index < 0 and normalize not in (None, ""):
            try:
                target = float(normalize)
            except (TypeError, ValueError):
                target = None
            if target is not None:
                label = ("Loudness %s LUFS"
                         % ("%g" % target).replace("-", "−").replace(".", ","))
                self.normalize_combo.addItem(label, str(normalize))
                index = self.normalize_combo.count() - 1
        self.normalize_combo.setCurrentIndex(index if index >= 0 else 0)
        tempo = state.get("tempo")
        if not isinstance(tempo, (int, float)):
            tempo = 1.0
        tempo_index = self.tempo_combo.findData(float(tempo))
        if tempo_index < 0 and effects.TEMPO_MIN <= float(tempo) <= effects.TEMPO_MAX:
            label = "%s×" % ("%g" % float(tempo)).replace(".", ",")
            self.tempo_combo.addItem(label, float(tempo))
            tempo_index = self.tempo_combo.count() - 1
        if tempo_index < 0:
            tempo_index = max(0, self.tempo_combo.findData(1.0))
        self.tempo_combo.setCurrentIndex(tempo_index)
        self.bass_spin.setValue(max(-effects.MAX_GAIN_DB, min(
            effects.MAX_GAIN_DB, float(state.get("bass_db") or 0.0))))
        self.treble_spin.setValue(max(-effects.MAX_GAIN_DB, min(
            effects.MAX_GAIN_DB, float(state.get("treble_db") or 0.0))))
        if self._duration is None:
            for spin in (self.start_spin, self.end_spin):
                spin.setEnabled(False)
        for spin in (self.start_spin, self.end_spin):
            spin.blockSignals(False)

    def _reset(self):
        controls = (self.start_spin, self.end_spin, self.fade_in_spin,
                    self.fade_out_spin, self.bass_spin, self.treble_spin,
                    self.normalize_combo, self.tempo_combo)
        for control in controls:
            control.blockSignals(True)
        self.start_spin.setValue(0.0)
        self.end_spin.setValue(self._duration or 0.0)
        self.fade_in_spin.setValue(0.0)
        self.fade_out_spin.setValue(0.0)
        self.bass_spin.setValue(0.0)
        self.treble_spin.setValue(0.0)
        self.normalize_combo.setCurrentIndex(0)
        self.tempo_combo.setCurrentIndex(
            max(0, self.tempo_combo.findData(1.0)))
        for control in controls:
            control.blockSignals(False)
        self._update_summary()

    def values(self):
        """Réglages saisis, au format du dictionnaire d'options."""
        start = float(self.start_spin.value()) if self._duration else 0.0
        end = None
        if self._duration:
            value = float(self.end_spin.value())
            if value < self._duration - 0.05:
                end = value
        return {
            "start": start,
            "end": end,
            "fade_in": float(self.fade_in_spin.value()),
            "fade_out": float(self.fade_out_spin.value()),
            "normalize": self.normalize_combo.currentData(),
            "tempo": float(self.tempo_combo.currentData() or 1.0),
            "bass_db": float(self.bass_spin.value()),
            "treble_db": float(self.treble_spin.value()),
        }

    def _update_summary(self, *_args):
        values = self.values()
        try:
            treatment = effects.from_options(values)
            if self._duration is not None:
                effects.validate(treatment, self._duration)
        except effects.TreatmentError as error:
            self.summary.setText("")
            self.warning.setText(str(error))
            self.warning.setVisible(True)
            self.apply_button.setEnabled(False)
            return
        self.warning.setVisible(False)
        self.apply_button.setEnabled(True)
        if treatment.active:
            text = treatment.describe()
            text = text[:1].upper() + text[1:]
        else:
            text = "Aucun traitement — le son est conservé tel quel."
        if self._duration and treatment.active:
            output = effects.effective_duration(self._duration, treatment)
            text += "\nDurée de sortie : %s (source : %s)" % (
                effects.format_seconds(output),
                effects.format_seconds(self._duration))
        self.summary.setText(text)

    def _accept(self):
        values = self.values()
        try:
            treatment = effects.from_options(values)
            if self._duration is not None:
                effects.validate(treatment, self._duration)
        except effects.TreatmentError as error:
            QMessageBox.warning(self, "Traitements audio", str(error))
            return
        self.accept()

    def treatment(self):
        """Retourne les options validées de la fenêtre."""
        return self.values()
