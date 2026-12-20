"""Fenêtre récapitulative affichée juste avant une conversion."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QGridLayout, QLabel, QVBoxLayout)

from . import widgets


class ConfirmDialog(QDialog):
    """Récapitule les réglages et demande confirmation."""

    def __init__(self, title, rows, note=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Confirmer la conversion")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(10)
        heading = QLabel(title)
        heading.setObjectName("H2")
        layout.addWidget(heading)

        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(7)
        for row, (label, value) in enumerate(rows):
            caption = QLabel(str(label).upper())
            caption.setObjectName("SectionLabel")
            caption.setMinimumWidth(120)
            caption.setAlignment(Qt.AlignmentFlag.AlignTop |
                                 Qt.AlignmentFlag.AlignLeft)
            text = QLabel(str(value))
            text.setWordWrap(True)
            text.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(caption, row, 0)
            grid.addWidget(text, row, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        if note:
            warning = QLabel(note)
            warning.setWordWrap(True)
            warning.setStyleSheet("color: #e8b55a;")
            layout.addWidget(warning)

        row = QGridLayout()
        row.setContentsMargins(0, 8, 0, 0)
        cancel = widgets.GhostButton("Annuler")
        cancel.clicked.connect(self.reject)
        confirm = widgets.NeonButton("Convertir", icon_kind="spark")
        confirm.setMinimumWidth(136)
        confirm.clicked.connect(self.accept)
        row.addWidget(cancel, 0, 0)
        row.addWidget(confirm, 0, 1)
        row.setColumnStretch(0, 1)
        layout.addLayout(row)
