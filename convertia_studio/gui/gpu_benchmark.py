"""Fenêtre de résultats du benchmark CPU / GPU."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHeaderView, QLabel,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from . import theme, widgets


class BenchmarkDialog(QDialog):
    """Affiche les temps et poids obtenus pour chaque encodeur."""

    def __init__(self, results, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Benchmark CPU / GPU")
        self.setMinimumWidth(600)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(10)

        title = QLabel("Benchmark %s"
                       % (results[0].get("format", "vidéo")
                          if results else "vidéo"))
        title.setObjectName("H2")
        layout.addWidget(title)
        duration = results[0].get("duration") if results else 0
        subtitle = QLabel(
            "Même extrait de %.1f s, mêmes réglages de qualité. Le processeur "
            "sert de référence ; un fichier GPU plus gros est normal."
            % (duration or 0))
        subtitle.setObjectName("Muted")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        table = QTableWidget(len(results), 4, self)
        table.setHorizontalHeaderLabels(
            ["Encodeur", "Temps", "Poids", "Comparaison"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.setShowGrid(False)
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            header.setSectionResizeMode(column,
                                        QHeaderView.ResizeMode.ResizeToContents)

        cpu = next((item for item in results if item["key"] == "cpu"), None)
        for row, result in enumerate(results):
            name = QTableWidgetItem(result["label"])
            table.setItem(row, 0, name)
            if result["error"]:
                table.setItem(row, 1, QTableWidgetItem("échec"))
                table.setItem(row, 2, QTableWidgetItem("—"))
                error = result["error"].splitlines()[0]
                item = QTableWidgetItem(error[:48])
                item.setToolTip(result["error"])
                item.setForeground(QColor(theme.COLORS["red"]))
                table.setItem(row, 3, item)
                continue

            table.setItem(row, 1, QTableWidgetItem(
                "%.2f s" % result["elapsed"]))
            table.setItem(row, 2, QTableWidgetItem(
                _human(result["size"])))
            if result is cpu:
                comparison = "référence"
            elif cpu and cpu["elapsed"] and cpu["size"]:
                speed = cpu["elapsed"] / max(result["elapsed"], 0.001)
                ratio = 100.0 * result["size"] / max(cpu["size"], 1)
                comparison = "×%.1f · %+.0f %% poids" % (speed, ratio - 100)
            else:
                comparison = "—"
            table.setItem(row, 3, QTableWidgetItem(comparison))

        table.resizeRowsToContents()
        layout.addWidget(table)
        close = widgets.GhostButton("Fermer")
        close.clicked.connect(self.accept)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)


def _human(size):
    from ..image.engine import human_size

    return human_size(size)
