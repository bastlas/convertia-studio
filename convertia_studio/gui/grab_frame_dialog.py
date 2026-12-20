"""Petite fenêtre de choix du format pour extraire une image vidéo."""

from __future__ import annotations

import os

from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QGridLayout,
                               QLabel, QLineEdit, QMessageBox, QVBoxLayout)

from . import widgets

FORMATS = (("PNG (sans perte)", "png"), ("JPEG", "jpg"), ("WebP", "webp"))


class GrabFrameDialog(QDialog):
    """Choisit le format et le fichier de l'image extraite."""

    def __init__(self, suggested, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Extraire une image")
        self.setMinimumWidth(480)
        self._base = os.path.splitext(os.fspath(suggested))[0]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(10)

        title = QLabel("Image de la position courante")
        title.setObjectName("H2")
        layout.addWidget(title)
        hint = QLabel("Choisissez le format puis le fichier à enregistrer.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        grid.addWidget(QLabel("Format"), 0, 0)
        self.format_combo = QComboBox()
        for label, extension in FORMATS:
            self.format_combo.addItem(label, extension)
        self.format_combo.currentIndexChanged.connect(self._format_changed)
        grid.addWidget(self.format_combo, 0, 1)
        grid.addWidget(QLabel("Fichier"), 1, 0)
        self.path_edit = QLineEdit(self._path_for("png"))
        grid.addWidget(self.path_edit, 1, 1)
        browse = widgets.small_ghost("Choisir…", "folder")
        browse.clicked.connect(self._browse)
        grid.addWidget(browse, 1, 2)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)

        buttons = QGridLayout()
        buttons.setContentsMargins(0, 8, 0, 0)
        cancel = widgets.GhostButton("Annuler")
        cancel.clicked.connect(self.reject)
        extract = widgets.NeonButton("Extraire", icon_kind="spark")
        extract.setMinimumWidth(132)
        extract.clicked.connect(self._accept)
        buttons.addWidget(cancel, 0, 0)
        buttons.addWidget(extract, 0, 1)
        buttons.setColumnStretch(0, 1)
        layout.addLayout(buttons)

    def _path_for(self, extension):
        return "%s.%s" % (self._base, extension)

    def _format_changed(self, _index):
        extension = self.format_combo.currentData()
        current = self.path_edit.text().strip()
        if current:
            base, _old = os.path.splitext(current)
            self.path_edit.setText(base + "." + extension)

    def _browse(self):
        extension = self.format_combo.currentData()
        filters = {"png": "PNG (*.png)", "jpg": "JPEG (*.jpg *.jpeg)",
                   "webp": "WebP (*.webp)"}
        path, _selected = QFileDialog.getSaveFileName(
            self, "Enregistrer l'image", self.path_edit.text().strip(),
            filters.get(extension, "Tous les fichiers (*)"))
        if path:
            self.path_edit.setText(path)

    def _accept(self):
        path = self.path_edit.text().strip()
        if not path:
            QMessageBox.warning(self, "Image impossible",
                                "Choisissez un fichier de sortie.")
            return
        extension = self.format_combo.currentData()
        accepted = {extension}
        if extension == "jpg":
            accepted.add("jpeg")
        if os.path.splitext(path)[1].lower().lstrip(".") not in accepted:
            path = os.path.splitext(path)[0] + "." + extension
            self.path_edit.setText(path)
        directory = os.path.dirname(os.path.abspath(path))
        if not os.path.isdir(directory):
            QMessageBox.warning(self, "Image impossible",
                                "Le dossier de destination n'existe pas.")
            return
        if os.path.exists(path):
            answer = QMessageBox.question(
                self, "Remplacer l'image",
                "%s existe déjà. Le remplacer ?" % os.path.basename(path),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.accept()

    def destination(self):
        return self.path_edit.text().strip()
