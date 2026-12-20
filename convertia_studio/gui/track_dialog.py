"""Choix des pistes audio et sous-titres d'une vidéo."""

from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel,
                               QScrollArea, QVBoxLayout, QWidget)

from ..video import engine, formats
from . import widgets


class TrackDialog(QDialog):
    """Sélectionne les pistes à conserver dans le fichier de sortie."""

    def __init__(self, info, audio_tracks, subtitle_tracks, format_key,
                 parent=None):
        super().__init__(parent)
        self.setWindowTitle("Pistes audio et sous-titres")
        self.setMinimumWidth(560)
        self._audio_checks = []
        self._subtitle_checks = []
        container = formats.get_format(format_key).container

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(10)
        title = QLabel("Pistes du fichier")
        title.setObjectName("H2")
        layout.addWidget(title)
        subtitle = QLabel(
            "Cochez les pistes à conserver. Les pistes image ne sont pas "
            "convertibles en MP4/MOV/WebM.")
        subtitle.setObjectName("Muted")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(8)

        body.addWidget(widgets.SectionLabel("Audio"))
        if info.audio_tracks:
            selected = tuple(track.index for track in engine.selected_audio_tracks(
                info, engine.VideoSettings(audio_tracks=audio_tracks)))
            for track in info.audio_tracks:
                check = QCheckBox("Piste %d · %s"
                                  % (track.index + 1, track.label))
                check.setChecked(track.index in selected)
                self._audio_checks.append((track, check))
                body.addWidget(check)
        else:
            body.addWidget(QLabel("Aucune piste audio"))

        body.addWidget(widgets.SectionLabel("Sous-titres"))
        if info.subtitle_tracks:
            selected = tuple(subtitle_tracks or ())
            for track in info.subtitle_tracks:
                check = QCheckBox("Sous-titre %d · %s"
                                  % (track.index + 1, track.label))
                check.setChecked(track.index in selected)
                if track.bitmap and container != "matroska":
                    check.setEnabled(False)
                    check.setToolTip(
                        "Sous-titre image : disponible uniquement en MKV.")
                self._subtitle_checks.append((track, check))
                body.addWidget(check)
        else:
            body.addWidget(QLabel("Aucun sous-titre"))
        body.addStretch(1)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        all_button = widgets.small_ghost("Tout")
        all_button.clicked.connect(lambda: self._set_all(True))
        none_button = widgets.small_ghost("Aucun")
        none_button.clicked.connect(lambda: self._set_all(False))
        buttons.addWidget(all_button)
        buttons.addWidget(none_button)
        buttons.addStretch(1)
        cancel = widgets.GhostButton("Annuler")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        validate = widgets.NeonButton("Appliquer", icon_kind="spark")
        validate.clicked.connect(self.accept)
        buttons.addWidget(validate)
        layout.addLayout(buttons)

    def _set_all(self, checked):
        for _track, check in self._audio_checks + self._subtitle_checks:
            if check.isEnabled():
                check.setChecked(checked)

    def selections(self):
        audio = tuple(track.index for track, check in self._audio_checks
                      if check.isChecked())
        subtitles = tuple(track.index
                          for track, check in self._subtitle_checks
                          if check.isChecked())
        return audio, subtitles
