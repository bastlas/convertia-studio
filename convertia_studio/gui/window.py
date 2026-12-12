"""Fenêtre principale : navigation latérale, pages et pied de page."""

from __future__ import annotations

import os

from PySide6.QtCore import (QEasingCurve, QPropertyAnimation, QRectF,
                            QSettings, Qt, QUrl, Signal)
from PySide6.QtGui import (QBrush, QDesktopServices, QFont, QIcon,
                           QKeySequence, QPainter, QPixmap, QShortcut)
from PySide6.QtWidgets import (QButtonGroup, QFileDialog, QFrame,
                               QGraphicsOpacityEffect, QHBoxLayout, QLabel,
                               QMainWindow, QMessageBox, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import APP_NAME, APP_TAGLINE, __version__, ffmpeg_tools
from ..diagnostic import write_report
from ..image import engine as image_engine
from ..update import RELEASES_URL
from ..video import engine as video_engine
from . import theme, widgets
from .batch_dialog import BatchDialog
from .pages.audio_page import AudioPage
from .pages.image_page import ImagePage
from .pages.video_page import VideoPage
from .worker import UpdateWorker


class BrandMark(QWidget):
    """Pastille dégradée avec une forme d'onde."""

    def __init__(self, size=38, parent=None):
        super().__init__(parent)
        self._size = size
        self.setFixedSize(size, size)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0, 0, self._size, self._size)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(theme.accent_gradient(0, 0, self._size,
                                                      self._size)))
        painter.drawRoundedRect(rect, self._size * 0.29, self._size * 0.29)
        inset = self._size * 0.24
        widgets._paint_icon(painter, "waveform",
                            QRectF(inset, inset, self._size - 2 * inset,
                                   self._size - 2 * inset),
                            theme.color("bg"))
        painter.end()


def window_icon():
    """Icône de la fenêtre (et du raccourci sous Windows)."""
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(theme.accent_gradient(0, 0, size, size)))
    painter.drawRoundedRect(QRectF(2, 2, size - 4, size - 4), 16, 16)
    widgets._paint_icon(painter, "waveform", QRectF(16, 16, 32, 32),
                        theme.color("bg"))
    painter.end()
    return QIcon(pixmap)


class Sidebar(QFrame):
    """Colonne de navigation de gauche."""

    pageSelected = Signal(int)
    batchRequested = Signal()

    ENTRIES = (("Audio", "audio"), ("Image", "image"), ("Vidéo", "video"))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(228)
        self.setStyleSheet(
            "QFrame#Sidebar { background: rgba(8, 13, 24, 140);"
            " border-right: 1px solid %s; }" % theme.COLORS["line_soft"])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 18, 14, 16)
        layout.setSpacing(8)
        layout.addLayout(self._build_brand())
        layout.addSpacing(20)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self.buttons = []
        for index, (label, glyph) in enumerate(self.ENTRIES):
            button = widgets.NavButton(label, glyph)
            button.clicked.connect(lambda _checked=False, i=index: self.select(i))
            self._group.addButton(button)
            layout.addWidget(button)
            self.buttons.append(button)

        layout.addSpacing(8)
        self.batch_button = widgets.GhostButton("Traiter un dossier…",
                                                icon_kind="folder")
        self.batch_button.setToolTip(
            "Convertit toutes les images, vidéos et fichiers audio d'un dossier")
        self.batch_button.clicked.connect(
            lambda: self.batchRequested.emit())
        layout.addWidget(self.batch_button)

        layout.addStretch(1)
        layout.addWidget(self._build_engine_card())
        layout.addSpacing(8)
        footer = QLabel("%s v%s" % (APP_NAME, __version__))
        footer.setObjectName("Faint")
        footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(footer)
        self.select(0, emit=False)

    def _build_brand(self):
        brand = QHBoxLayout()
        brand.setSpacing(10)
        brand.addWidget(BrandMark())

        text = QVBoxLayout()
        text.setSpacing(0)
        for word, tint in (("CONVERTIA", theme.COLORS["text"]),
                           ("STUDIO", theme.COLORS["cyan"])):
            label = QLabel(word)
            label.setFont(theme.ui_font(13, QFont.Weight.Bold, letter_spacing=2.4))
            label.setStyleSheet("color: %s;" % tint)
            text.addWidget(label)
        brand.addLayout(text, 1)
        return brand

    def _build_engine_card(self):
        card = QFrame()
        card.setObjectName("CardFlat")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(3)
        caption = QLabel("MOTEUR")
        caption.setObjectName("SectionLabel")
        layout.addWidget(caption)
        version = ffmpeg_tools.version()
        label = QLabel("ffmpeg %s" % version if version else "ffmpeg introuvable")
        label.setObjectName("Mono" if version else "Faint")
        if not version:
            label.setStyleSheet("color: %s;" % theme.COLORS["amber"])
        layout.addWidget(label)
        return card

    def select(self, index, emit=True):
        for position, button in enumerate(self.buttons):
            button.setChecked(position == index)
        if emit:
            self.pageSelected.emit(index)


class MainWindow(QMainWindow):
    """Fenêtre principale de Convertia Studio."""

    def __init__(self, initial_path=None):
        super().__init__()
        self.setWindowTitle("%s — %s" % (APP_NAME, APP_TAGLINE.split(" · ")[0]))
        self.setMinimumSize(1120, 760)
        self.resize(1264, 844)
        self.setWindowIcon(window_icon())
        self._settings = QSettings()

        background = widgets.AuroraBackground()
        self.setCentralWidget(background)
        root = QHBoxLayout(background)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar = Sidebar()
        root.addWidget(self.sidebar)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        self.pages = QStackedWidget()
        self.audio_page = AudioPage()
        self.image_page = ImagePage()
        self.video_page = VideoPage()
        self.pages.addWidget(self.audio_page)
        self.pages.addWidget(self.image_page)
        self.pages.addWidget(self.video_page)
        content_layout.addWidget(self.pages, 1)
        content_layout.addWidget(self._build_footer())
        root.addWidget(content, 1)

        self.sidebar.pageSelected.connect(self._switch_page)
        self.sidebar.batchRequested.connect(self.open_batch)
        for page in (self.audio_page, self.image_page, self.video_page):
            page.folderDropped.connect(self.open_batch)
        self.audio_page.statusMessage.connect(self.footer_status.setText)
        self.image_page.statusMessage.connect(self.footer_status.setText)
        self.video_page.statusMessage.connect(self.footer_status.setText)

        geometry = self._settings.value("window/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        page = self._settings.value("window/page", 0)
        try:
            page = int(page)
        except (TypeError, ValueError):
            page = 0
        if 0 <= page < self.pages.count():
            self.sidebar.select(page)

        self._shutting_down = False
        self._batch_dialog = None
        self._update_worker = None
        self.setAcceptDrops(True)
        QShortcut(QKeySequence.StandardKey.Open, self, activated=self.open_file)
        QShortcut(QKeySequence("Ctrl+Return"), self,
                  activated=self.trigger_conversion)

        if initial_path and os.path.isfile(initial_path):
            self._route_file(initial_path)

    def shutdown(self):
        """Attend les workers des pages avant la destruction de Qt."""
        if self._shutting_down:
            return
        self._shutting_down = True
        if self._update_worker is not None and self._update_worker.isRunning():
            self._update_worker.wait()
        if self._batch_dialog is not None:
            self._batch_dialog.shutdown()
        for page in (self.audio_page, self.image_page, self.video_page):
            page.shutdown()
        image_engine.clear_cache()

    def closeEvent(self, event):
        self._settings.setValue("window/geometry", self.saveGeometry())
        self._settings.setValue("window/page", self.pages.currentIndex())
        self._settings.sync()
        self.shutdown()
        super().closeEvent(event)

    def _check_updates(self):
        if self._update_worker is not None and self._update_worker.isRunning():
            return
        self.update_button.setEnabled(False)
        self.footer_status.setText("Vérification des mises à jour…")
        worker = UpdateWorker(self)
        worker.done.connect(self._updates_ready)
        worker.failed.connect(self._updates_failed)
        worker.finished.connect(
            lambda worker=worker: self._updates_finished(worker))
        self._update_worker = worker
        worker.start()

    def _updates_ready(self, result):
        available, release = result
        self.footer_status.setText("Prêt")
        if not available:
            QMessageBox.information(
                self, "Mises à jour",
                "Vous utilisez la dernière version (%s)." % __version__)
            return
        answer = QMessageBox.question(
            self, "Mise à jour disponible",
            "La version %s est disponible (actuelle : %s).\n\n"
            "Ouvrir la page de téléchargement ?" % (release.tag, __version__),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(QUrl(release.url or RELEASES_URL))

    def _updates_failed(self, message):
        self.footer_status.setText("Prêt")
        QMessageBox.warning(self, "Mises à jour",
                            "Vérification impossible : %s" % message)

    def _updates_finished(self, worker):
        if worker is self._update_worker:
            self._update_worker = None
        self.update_button.setEnabled(True)

    def _show_diagnostic(self):
        try:
            path = write_report()
        except OSError as error:
            QMessageBox.warning(self, "Diagnostic impossible", str(error))
            return
        QMessageBox.information(
            self, "Diagnostic",
            "Rapport de diagnostic enregistré :\n%s" % path)

    def _build_footer(self):
        footer = QFrame()
        footer.setFixedHeight(30)
        footer.setStyleSheet("border-top: 1px solid %s;" % theme.COLORS["line_soft"])
        layout = QHBoxLayout(footer)
        layout.setContentsMargins(26, 0, 22, 0)
        self.footer_status = QLabel("Prêt")
        self.footer_status.setObjectName("Faint")
        layout.addWidget(self.footer_status, 1)
        self.update_button = widgets.small_ghost("Mises à jour")
        self.update_button.setToolTip(
            "Vérifier la dernière version publiée sur GitHub")
        self.update_button.clicked.connect(self._check_updates)
        layout.addWidget(self.update_button)
        self.diagnostic_button = widgets.small_ghost("Diagnostic")
        self.diagnostic_button.setToolTip(
            "Enregistrer un rapport de diagnostic pour le support")
        self.diagnostic_button.clicked.connect(self._show_diagnostic)
        layout.addWidget(self.diagnostic_button)
        hint = QLabel("Glissez un fichier ou un dossier dans la fenêtre")
        hint.setObjectName("Faint")
        layout.addWidget(hint)
        return footer

    # -- glisser-déposer sur toute la fenêtre ---------------------------
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path:
                self._route_file(path)
                break
        event.acceptProposedAction()

    # -- routage des fichiers -------------------------------------------
    def _route_file(self, path):
        """Ouvre le fichier sur la page correspondant à son type."""
        if os.path.isdir(path):
            self.open_batch(path)
            return
        if image_engine.is_image(path):
            self.sidebar.select(1)
            self.image_page.load_source(path)
        elif video_engine.is_video(path):
            self.sidebar.select(2)
            self.video_page.load_source(path)
        else:
            self.sidebar.select(0)
            self.audio_page.load_source(path)

    def open_batch(self, folder=None):
        """Ouvre le dialogue de traitement d'un dossier entier."""
        if folder is None:
            folder = QFileDialog.getExistingDirectory(
                self, "Choisir un dossier à traiter")
        if not folder:
            return
        folder = os.fspath(folder)
        templates = {
            "image": self.image_page.batch_template(),
            "video": self.video_page.batch_template(),
            "audio": self.audio_page.batch_template(),
        }
        dialog = BatchDialog(folder, templates, self)
        self._batch_dialog = dialog
        try:
            dialog.exec()
        finally:
            self._batch_dialog = None

    def open_file(self):
        widget = self.pages.currentWidget()
        if widget is self.image_page:
            self.image_page.browse()
        elif widget is self.video_page:
            self.video_page.browse()
        else:
            self.audio_page._browse()

    def trigger_conversion(self):
        widget = self.pages.currentWidget()
        if widget is self.image_page:
            self.image_page.start_conversion()
        elif widget is self.video_page:
            self.video_page.start_conversion()
        else:
            self.audio_page.start_conversion()

    def _switch_page(self, index):
        widget = self.pages.widget(index)
        if widget is None or widget is self.pages.currentWidget():
            return
        self.pages.setCurrentIndex(index)
        effect = QGraphicsOpacityEffect(widget)
        widget.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(180)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(lambda: widget.setGraphicsEffect(None))
        animation.start()
        self._fade_animation = animation
