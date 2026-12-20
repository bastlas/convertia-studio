"""Dialogue « Traiter un dossier » : images, vidéos et audio en une fois."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
                               QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QVBoxLayout)

from .. import batch
from ..audio import formats as audio_formats
from ..image import engine as image_engine
from ..image import formats as image_formats
from ..paths import normalize_path
from ..space import SpaceError, cleanup_temporary, ensure_space
from ..video import engine as video_engine
from ..video import formats as video_formats
from . import theme, widgets
from .confirm_dialog import ConfirmDialog
from .worker import BatchWorker

KIND_ORDER = ("image", "video", "audio")
KIND_COLORS = {
    "image": theme.COLORS["violet"],
    "video": theme.COLORS["magenta"],
    "audio": theme.COLORS["cyan"],
}

KIND_NAMES = {
    "image": ("image", "images"),
    "video": ("vidéo", "vidéos"),
    "audio": ("fichier audio", "fichiers audio"),
}


def format_choices(kind):
    if kind == "image":
        return [(fmt.key, "%s (%s)" % (fmt.label, fmt.extension))
                for fmt in image_formats.FORMATS
                if image_engine.output_supported(fmt.key)]
    if kind == "video":
        return [(fmt.key, fmt.label) for fmt in video_formats.FORMATS
                if video_engine.format_supported(fmt.key)]
    return [(fmt.key, fmt.label) for fmt in audio_formats.FORMATS]


class BatchDialog(QDialog):
    """Analyse un dossier et convertit les fichiers sélectionnés."""

    def __init__(self, folder, templates, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Traiter un dossier")
        self.setModal(True)
        self.resize(940, 760)
        self._folder = os.path.abspath(folder)
        self._templates = templates
        self._scan = None
        self._cards = {}
        self._entries = []
        self._worker = None
        self._busy = False
        self._auto_checked = set()
        self._fractions = []
        self._running = set()
        self._build()
        self._output_edit.setText(batch.destination_directory(self._folder))
        self._rescan()

    # -- construction ---------------------------------------------------
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 16)
        root.setSpacing(10)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(3)
        title = QLabel("Traiter un dossier")
        title.setObjectName("H1")
        subtitle = QLabel("Convertit toutes les images, vidéos et fichiers "
                          "audio du dossier avec les réglages des pages "
                          "correspondantes.")
        subtitle.setObjectName("Muted")
        subtitle.setWordWrap(True)
        path = QLabel(self._folder)
        path.setObjectName("Mono")
        path.setToolTip(self._folder)
        titles.addWidget(title)
        titles.addWidget(subtitle)
        titles.addWidget(path)
        header.addLayout(titles, 1)
        header.addWidget(widgets.Pill("LOT", theme.COLORS["green"]), 0,
                         Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        options = widgets.Card(padding=12, spacing=6)
        self._recursive = QCheckBox("Inclure les sous-dossiers")
        self._recursive.setToolTip(
            "Parcourt aussi les sous-dossiers du dossier choisi.")
        self._recursive.toggled.connect(lambda _checked: self._rescan())
        options.add(self._recursive)
        parallel_row = QHBoxLayout()
        parallel_row.setSpacing(8)
        parallel_caption = QLabel("Fichiers en parallèle")
        parallel_caption.setObjectName("SectionLabel")
        parallel_row.addWidget(parallel_caption)
        self._parallel = QComboBox()
        for number in range(1, 9):
            self._parallel.addItem(str(number), number)
        self._parallel.setCurrentIndex(1)
        self._parallel.setFixedWidth(64)
        self._parallel.setToolTip(
            "Nombre de conversions simultanées. 1 = fichier par fichier. "
            "Augmentez pour les images et l'audio ; restez modeste pour de "
            "grosses vidéos (chaque encodage utilise déjà tous les cœurs).")
        parallel_row.addWidget(self._parallel)
        parallel_row.addWidget(QLabel("fichiers à la fois"))
        parallel_row.addStretch(1)
        options.add_layout(parallel_row)
        output_row = QHBoxLayout()
        output_row.setSpacing(8)
        caption = QLabel("Dossier de sortie")
        caption.setObjectName("SectionLabel")
        output_row.addWidget(caption)
        self._output_edit = QLineEdit()
        self._output_edit.setPlaceholderText("dossier où écrire les fichiers")
        self._output_edit.editingFinished.connect(self._rescan)
        output_row.addWidget(self._output_edit, 1)
        self._choose_output = widgets.small_ghost("Choisir…", "folder")
        self._choose_output.clicked.connect(self._choose_output_folder)
        output_row.addWidget(self._choose_output)
        self._open_output = widgets.small_ghost("Ouvrir", "folder")
        self._open_output.setToolTip("Ouvrir le dossier de sortie")
        self._open_output.clicked.connect(self._open_output_folder)
        output_row.addWidget(self._open_output)
        options.add_layout(output_row)
        root.addWidget(options)

        categories = QVBoxLayout()
        categories.setSpacing(8)
        for kind in KIND_ORDER:
            template = self._templates.get(kind)
            if template is None:
                continue
            categories.addWidget(self._build_category(kind, template))
        root.addLayout(categories)

        self._plan_label = QLabel("Analyse du dossier…")
        self._plan_label.setObjectName("Faint")
        self._plan_label.setWordWrap(True)
        root.addWidget(self._plan_label)

        self.console = widgets.Console()
        self.console.setFixedHeight(112)
        self.console.info("Sélectionnez les familles à traiter puis lancez la "
                          "conversion.")
        root.addWidget(self.console)

        progress_row = QHBoxLayout()
        progress_row.setSpacing(10)
        self.progress = widgets.GradientProgress()
        progress_row.addWidget(self.progress, 1)
        self.status = QLabel("Prêt")
        self.status.setObjectName("Faint")
        progress_row.addWidget(self.status, 0)
        root.addLayout(progress_row)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self._cancel = widgets.GhostButton("Annuler")
        self._cancel.clicked.connect(self._cancel_requested)
        self._cancel.setVisible(False)
        buttons.addWidget(self._cancel)
        self._export_log = widgets.small_ghost("Journal…")
        self._export_log.setToolTip("Enregistrer le journal du lot")
        self._export_log.clicked.connect(self._save_log)
        buttons.addWidget(self._export_log)
        buttons.addStretch(1)
        close = widgets.GhostButton("Fermer")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        self._convert = widgets.NeonButton("Convertir", icon_kind="spark")
        self._convert.clicked.connect(self._start)
        self._convert.setMinimumWidth(240)
        buttons.addWidget(self._convert)
        root.addLayout(buttons)

    def _build_category(self, kind, template):
        card = widgets.Card(padding=10, spacing=2)
        row = QHBoxLayout()
        row.setSpacing(10)
        check = QCheckBox()
        check.setToolTip("Traiter cette famille de fichiers")
        check.setChecked(True)
        check.stateChanged.connect(lambda _state: self._update_action())
        row.addWidget(check)
        row.addWidget(widgets.GlyphWidget(batch.KIND_GLYPHS[kind],
                                          KIND_COLORS[kind], 22))
        texts = QVBoxLayout()
        texts.setSpacing(0)
        title = QLabel(batch.KIND_LABELS[kind])
        title.setFont(theme.ui_font(13, QFont.Weight.DemiBold))
        details = QLabel("…")
        details.setObjectName("Faint")
        details.setWordWrap(True)
        summary = QLabel(template.summary)
        summary.setObjectName("Faint")
        summary.setWordWrap(True)
        summary.setToolTip("Réglages repris de la page %s"
                           % batch.KIND_LABELS[kind])
        texts.addWidget(title)
        texts.addWidget(details)
        texts.addWidget(summary)
        row.addLayout(texts, 1)

        combo = QComboBox()
        choices = format_choices(kind)
        for key, label in choices:
            combo.addItem(label, key)
        index = combo.findData(template.format_key)
        if index >= 0:
            combo.setCurrentIndex(index)
        combo.setMinimumContentsLength(8)
        combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumWidth(168)
        combo.currentIndexChanged.connect(lambda _index: self._update_action())
        if not choices:
            check.setChecked(False)
            check.setEnabled(False)
            combo.setEnabled(False)
            details.setText("Encodeur indisponible dans ffmpeg")
        row.addWidget(combo, 0)
        card.add_layout(row)
        self._cards[kind] = {"check": check, "details": details,
                             "summary": summary, "combo": combo,
                             "title": title}
        return card

    # -- analyse ---------------------------------------------------------
    def _rescan(self, *_args):
        if self._busy:
            return
        output = self._output_edit.text().strip()
        root = normalize_path(self._folder)
        absolute_output = normalize_path(output) if output else ""
        # On exclut le dossier de sortie seulement s'il est un sous-dossier du
        # dossier analysé ; l'exclure quand il EST la racine supprimerait tout.
        excluded = ([output] if absolute_output
                    and absolute_output != root
                    and absolute_output.startswith(root + os.sep) else [])
        self._scan = batch.scan(self._folder, self._recursive.isChecked(),
                                exclude=excluded)
        for kind in KIND_ORDER:
            card = self._cards.get(kind)
            if not card:
                continue
            count = self._scan.count(kind)
            size = batch.category_size(self._scan, kind) if count else 0
            if count:
                card["details"].setText("%d fichier%s · %s"
                                        % (count, "s" if count > 1 else "",
                                           batch.size_label(size)))
            else:
                card["details"].setText("Aucun fichier")
            available = count > 0 and card["combo"].count() > 0
            card["check"].setEnabled(available)
            card["combo"].setEnabled(available)
            if not available:
                card["check"].setChecked(False)
                self._auto_checked.discard(kind)
            elif kind not in self._auto_checked:
                card["check"].setChecked(True)
                self._auto_checked.add(kind)
        self._update_action()

    def _open_output_folder(self):
        if not widgets.open_folder(self._output_edit.text().strip()):
            self.console.warn("Dossier de sortie introuvable ou pas encore "
                              "créé.")

    def _choose_output_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Dossier de sortie", self._output_edit.text().strip()
            or self._folder)
        if folder:
            self._output_edit.setText(folder)
            self._rescan()

    def _selected_kinds(self):
        return [kind for kind in KIND_ORDER
                if kind in self._cards
                and self._cards[kind]["check"].isChecked()
                and self._scan is not None
                and self._scan.count(kind) > 0]

    def _total_selected(self):
        if self._scan is None:
            return 0
        return sum(self._scan.count(kind) for kind in self._selected_kinds())

    def _update_action(self):
        if self._busy:
            return
        total = self._total_selected()
        self._convert.setEnabled(total > 0)
        self._convert.setText("Convertir %d fichier%s"
                              % (total, "s" if total > 1 else "")
                              if total else "Aucun fichier sélectionné")
        if self._scan is None:
            return
        parts = []
        for kind in self._selected_kinds():
            count = self._scan.count(kind)
            singular, plural = KIND_NAMES[kind]
            parts.append("%d %s" % (count, singular if count == 1 else plural))
        size = sum(batch.category_size(self._scan, kind)
                   for kind in self._selected_kinds())
        if parts:
            text = "%s · %s à traiter · sortie : %s" % (
                " + ".join(parts), batch.size_label(size),
                os.path.basename(self._output_edit.text().strip())
                or "dossier de sortie")
            if self._scan.ignored:
                text += " · %d fichier%s ignoré%s" % (
                    self._scan.ignored,
                    "s" if self._scan.ignored > 1 else "",
                    "s" if self._scan.ignored > 1 else "")
            self._plan_label.setText(text)
        else:
            self._plan_label.setText("Aucune famille sélectionnée.")

    # -- conversion ------------------------------------------------------
    def _formats_by_kind(self):
        return {kind: self._cards[kind]["combo"].currentData()
                for kind in self._selected_kinds()}

    def _start(self):
        if self._busy:
            return
        self._rescan()
        output = self._output_edit.text().strip()
        if not output:
            self.console.warn("Choisissez un dossier de sortie.")
            return
        selected = self._selected_kinds()
        if not selected:
            self.console.warn("Aucun fichier à convertir.")
            return
        formats_by_kind = self._formats_by_kind()
        all_entries = batch.build_entries(
            self._scan, selected, formats_by_kind, self._folder,
            output, recursive=self._recursive.isChecked())
        skip_entries = batch.build_entries(
            self._scan, selected, formats_by_kind, self._folder,
            output, recursive=self._recursive.isChecked(), skip_existing=True)
        replace_entries = batch.build_entries(
            self._scan, selected, formats_by_kind, self._folder,
            output, recursive=self._recursive.isChecked(),
            replace_existing=True)
        entries = all_entries
        already = sum(
            1 for entry in replace_entries
            if os.path.exists(entry.destination)
            and os.path.normcase(os.path.abspath(entry.destination))
            != os.path.normcase(os.path.abspath(entry.source)))
        choice = None
        if already:
            choice = self._ask_already_converted(already)
            if choice is None:
                return
            if choice == "skip":
                entries = skip_entries
            elif choice == "replace":
                entries = replace_entries
        if not entries:
            self.console.warn("Aucun fichier à convertir : tout est déjà "
                              "converti dans ce dossier de sortie.")
            return
        try:
            os.makedirs(output, exist_ok=True)
        except OSError as error:
            self.console.error("Dossier de sortie impossible : %s" % error)
            return
        estimated = sum(batch.category_size(self._scan, kind)
                        for kind in selected)
        try:
            ensure_space(output, estimated, "le lot")
        except SpaceError as error:
            self.console.error(str(error))
            return
        counts = {}
        for entry in entries:
            counts[entry.kind] = counts.get(entry.kind, 0) + 1
        detail_parts = []
        for kind in KIND_ORDER:
            count = counts.get(kind, 0)
            if count:
                detail_parts.append("%d %s" % (
                    count, KIND_NAMES[kind][0 if count == 1 else 1]))
        rows = [
            ("Source", self._folder),
            ("Sortie", output),
            ("Fichiers", "%d (%s)" % (len(entries),
                                      " · ".join(detail_parts))),
        ]
        for kind in KIND_ORDER:
            count = counts.get(kind, 0)
            if not count:
                continue
            template = self._templates.get(kind)
            format_label = self._cards[kind]["combo"].currentText()
            value = "%d × %s" % (count, format_label)
            if template is not None:
                value += " — " + template.summary
            rows.append((batch.KIND_LABELS[kind], value))
        note = None
        if choice == "replace" and already:
            note = ("%d fichier%s existant%s sera%s remplacé%s dans le dossier "
                    "de sortie." % (
                        already, "s" if already > 1 else "",
                        "s" if already > 1 else "",
                        "ont" if already > 1 else "a",
                        "s" if already > 1 else ""))
        elif choice == "skip":
            skipped = len(all_entries) - len(entries)
            if skipped > 0:
                note = ("%d fichier%s déjà converti%s sera%s ignoré%s." % (
                    skipped, "s" if skipped > 1 else "",
                    "s" if skipped > 1 else "",
                    "ont" if skipped > 1 else "a",
                    "s" if skipped > 1 else ""))
        if not ConfirmDialog("Traitement par lot", rows, note, self).exec():
            return
        cleanup_temporary(output)
        settings = {kind: self._templates[kind].settings for kind in selected}
        self._entries = entries
        self._fractions = [0.0] * len(entries)
        self._running.clear()
        self._busy = True
        self.progress.set_value(0)
        self.status.setText("Conversion…")
        self.console.divider()
        self.console.accent("Lot · %d fichier%s → %s"
                            % (len(entries), "s" if len(entries) > 1 else "",
                               widgets.elide(output, 48)))
        self._set_controls(False)
        self._cancel.setVisible(True)
        self._cancel.setEnabled(True)
        self._worker = BatchWorker(
            entries, settings,
            concurrency=int(self._parallel.currentData() or 1), parent=self)
        self._worker.itemStarted.connect(self._on_item_started)
        self._worker.itemProgress.connect(self._on_item_progress)
        self._worker.itemDone.connect(self._on_item_done)
        self._worker.itemFailed.connect(self._on_item_failed)
        self._worker.allDone.connect(self._on_all_done)
        self._worker.start()

    def _aggregate_progress(self):
        if not self._fractions:
            return 0.0
        return sum(self._fractions) / len(self._fractions)

    def _running_prefix(self):
        count = len(self._running)
        return "%d fichiers en cours · " % count if count > 1 else ""

    def _ask_already_converted(self, count):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Fichiers déjà convertis")
        box.setText("%d fichier%s %s déjà présent%s dans le dossier de "
                    "sortie."
                    % (count, "s" if count > 1 else "",
                       "semblent" if count > 1 else "semble",
                       "s" if count > 1 else ""))
        box.setInformativeText(
            "Ignorer garde les sorties existantes et ne traite que les "
            "nouveaux fichiers. Remplacer écrase les sorties portant le même "
            "nom. Renommer crée des fichiers -2, -3…")
        ignore = box.addButton("Ignorer", QMessageBox.ButtonRole.AcceptRole)
        replace = box.addButton("Remplacer",
                                QMessageBox.ButtonRole.DestructiveRole)
        rename = box.addButton("Renommer",
                               QMessageBox.ButtonRole.ActionRole)
        box.addButton("Annuler", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(ignore)
        box.exec()
        if box.clickedButton() is ignore:
            return "skip"
        if box.clickedButton() is replace:
            return "replace"
        if box.clickedButton() is rename:
            return "rename"
        return None

    def _on_item_started(self, index, source):
        if 0 <= index < len(self._entries):
            self._running.add(index)
        self.status.setText("%s%s…" % (self._running_prefix(),
                                       os.path.basename(source)))
        self.progress.set_value(self._aggregate_progress())

    def _on_item_progress(self, index, fraction, message):
        if 0 <= index < len(self._fractions):
            self._fractions[index] = max(0.0, min(1.0, fraction))
        if 0 <= index < len(self._entries):
            self.status.setText("%s%s · %s"
                                % (self._running_prefix(),
                                   os.path.basename(
                                       self._entries[index].source), message))
        self.progress.set_value(self._aggregate_progress())

    def _finish_item(self, index):
        if 0 <= index < len(self._fractions):
            self._fractions[index] = 1.0
        self._running.discard(index)
        self.progress.set_value(self._aggregate_progress())

    def _on_item_done(self, index, result):
        self._finish_item(index)
        entry = self._entries[index]
        size = result.get("size") or 0
        detail = ""
        if result.get("hardware"):
            detail = " · " + (result.get("hardware_label")
                              or result["hardware"])
        elif result.get("hardware_fallback"):
            detail = " · repli CPU"
        self.console.ok("%s · %s%s"
                        % (os.path.basename(entry.source),
                           batch.size_label(size) if size else "converti",
                           detail))
        for warning in result.get("warnings") or []:
            self.console.warn("%s : %s"
                              % (os.path.basename(entry.source), warning))

    def _on_item_failed(self, index, message):
        self._finish_item(index)
        entry = self._entries[index]
        self.console.error("%s : %s" % (os.path.basename(entry.source),
                                        message))

    def _save_log(self):
        text = self.console.toPlainText().strip()
        if not text:
            self.console.warn("Le journal est vide.")
            return
        suggested = os.path.join(self._output_edit.text().strip()
                                 or self._folder, "journal-lot.txt")
        path, _selected = QFileDialog.getSaveFileName(
            self, "Enregistrer le journal", suggested, "Texte (*.txt)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text + "\n")
        except OSError as error:
            self.console.error("Journal impossible : %s" % error)
            return
        self.console.ok("Journal enregistré : %s" % widgets.elide(path, 48))

    def _on_all_done(self, converted, failed, remaining, cancelled):
        self._busy = False
        self._running.clear()
        self.progress.set_value(1.0 if not remaining
                                else self._aggregate_progress())
        parts = ["%d converti%s" % (converted, "s" if converted > 1 else "")]
        if failed:
            parts.append("%d échec%s" % (failed, "s" if failed > 1 else ""))
        if remaining:
            parts.append("%d non traité%s" % (remaining,
                                              "s" if remaining > 1 else ""))
        state = "Annulé" if cancelled else "Terminé"
        self.status.setText("%s — %s" % (state, " · ".join(parts)))
        if cancelled:
            self.console.warn("Lot annulé — " + " · ".join(parts))
        else:
            self.console.accent("Lot terminé — " + " · ".join(parts))
        self._cancel.setVisible(False)
        self._set_controls(True)
        self._convert.setText("Convertir à nouveau")
        self._convert.setEnabled(self._total_selected() > 0)
        if not cancelled:
            QApplication.alert(self.window(), 2500)

    def shutdown(self):
        """Annule le fichier en cours et attend la fin du worker."""
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait()
        self._busy = False

    def _set_controls(self, enabled):
        for widget in (self._recursive, self._output_edit,
                       self._choose_output, self._open_output,
                       self._parallel):
            widget.setEnabled(enabled)
        for kind, card in self._cards.items():
            available = (enabled and self._scan is not None
                         and self._scan.count(kind) > 0
                         and card["combo"].count() > 0)
            card["check"].setEnabled(available)
            card["combo"].setEnabled(available)
        self._convert.setEnabled(enabled)

    def _cancel_requested(self):
        if self._worker is not None and self._busy:
            self._worker.cancel()
            self._cancel.setEnabled(False)
            self.status.setText("Annulation…")

    def reject(self):
        if self._busy:
            self.status.setText("Conversion en cours : utilisez « Annuler » "
                                "avant de fermer.")
            return
        super().reject()
