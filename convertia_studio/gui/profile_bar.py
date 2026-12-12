"""Sélecteur de profils nommés commun aux pages de conversion."""

from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QInputDialog,
                               QMessageBox, QVBoxLayout, QWidget)

from . import widgets


class ProfileBar(QWidget):
    """Liste les profils enregistrés et permet de les gérer."""

    def __init__(self, kind, store, export_callback, apply_callback,
                 parent=None):
        super().__init__(parent)
        self._kind = kind
        self._store = store
        self._export = export_callback
        self._apply = apply_callback
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.combo = QComboBox()
        self.combo.setToolTip("Profil de conversion")
        self.combo.currentIndexChanged.connect(self._selected)
        head.addWidget(self.combo, 1)
        self.save_button = widgets.small_ghost("Enregistrer…", "spark")
        self.save_button.setToolTip("Enregistrer les réglages actuels")
        self.save_button.clicked.connect(self._save)
        head.addWidget(self.save_button)
        self.delete_button = widgets.small_ghost("Supprimer")
        self.delete_button.setToolTip("Supprimer le profil sélectionné")
        self.delete_button.clicked.connect(self._delete)
        head.addWidget(self.delete_button)
        layout.addLayout(head)
        self.reload()

    def reload(self, select=None):
        current = select if select is not None else self.combo.currentData()
        self.combo.blockSignals(True)
        self.combo.clear()
        self.combo.addItem("Personnalisé", "")
        for name in self._store.names(self._kind):
            self.combo.addItem(name, name)
        index = self.combo.findData(current or "")
        self.combo.setCurrentIndex(max(0, index))
        self.combo.blockSignals(False)
        self.delete_button.setEnabled(bool(self.combo.currentData()))

    def _selected(self, _index):
        name = self.combo.currentData()
        self.delete_button.setEnabled(bool(name))
        if not name:
            self._apply(None)
            return
        profile = self._store.get(self._kind, name)
        if profile is not None:
            self._apply(profile)

    def _save(self):
        profile = self._export()
        if not profile:
            return
        name, accepted = QInputDialog.getText(
            self, "Enregistrer un profil", "Nom du profil :")
        name = (name or "").strip()
        if not accepted or not name:
            return
        if name in self._store.names(self._kind):
            answer = QMessageBox.question(
                self, "Remplacer le profil",
                "Un profil « %s » existe déjà. Le remplacer ?" % name,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            self._store.save(self._kind, name, profile)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Profil impossible", str(error))
            return
        self.reload(select=name)

    def _delete(self):
        name = self.combo.currentData()
        if not name:
            return
        answer = QMessageBox.question(
            self, "Supprimer le profil",
            "Supprimer le profil « %s » ?" % name,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._store.delete(self._kind, name)
        self._apply(None)
        self.reload(select="")
