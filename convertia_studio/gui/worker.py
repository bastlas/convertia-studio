"""Tâches exécutées hors du fil graphique (analyse et conversion)."""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from .. import jobs
from ..cancellation import Cancelled, CancelToken


class DescribeWorker(QThread):
    """Analyse une source (projet Audacity ou fichier audio)."""

    done = Signal(object)
    failed = Signal(str)

    def __init__(self, path, parent=None):
        super().__init__(parent)
        self._path = path

    def run(self):
        try:
            self.done.emit(jobs.describe(self._path))
        except Exception as error:  # noqa: BLE001 - message destiné à l'utilisateur
            self.failed.emit(str(error))


class ConvertWorker(QThread):
    """Convertit une source vers un format donné."""

    progress = Signal(float, str)
    done = Signal(dict)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, source, dest, format_key, options, parent=None):
        super().__init__(parent)
        self._source = source
        self._dest = dest
        self._format_key = format_key
        self._options = options
        self._cancel = CancelToken()

    def cancel(self):
        self._cancel.cancel()

    def run(self):
        try:
            result = jobs.convert(
                self._source, self._dest, self._format_key, self._options,
                progress=lambda fraction, message: self.progress.emit(fraction, message),
                cancel=self._cancel)
            self.done.emit(result)
        except Cancelled:
            self.cancelled.emit()
        except Exception as error:  # noqa: BLE001 - message destiné à l'utilisateur
            self.failed.emit(str(error))


class ImageDescribeWorker(QThread):
    """Analyse une image (dimensions, format, poids)."""

    done = Signal(object)
    failed = Signal(str)

    def __init__(self, path, parent=None):
        super().__init__(parent)
        self._path = path

    def run(self):
        try:
            from ..image import engine

            self.done.emit(engine.describe(self._path))
        except Exception as error:  # noqa: BLE001 - message destiné à l'utilisateur
            self.failed.emit(str(error))


class ImageSourcePreviewWorker(QThread):
    """Prépare l'aperçu de l'image d'origine (RAW/HEIC compris)."""

    done = Signal(int, bytes, int, int)
    failed = Signal(int, str)

    def __init__(self, path, token, max_side=1600, parent=None):
        super().__init__(parent)
        self._path = path
        self._token = token
        self._max_side = max_side

    def run(self):
        try:
            from ..image import engine

            data, width, height, _warnings = engine.source_preview(
                self._path, max_side=self._max_side)
            self.done.emit(self._token, data, width, height)
        except Exception as error:  # noqa: BLE001 - message destiné à l'utilisateur
            self.failed.emit(self._token, str(error))


class ImagePreviewWorker(QThread):
    """Prépare l'aperçu graphique d'une transformation."""

    done = Signal(int, bytes, int, int)
    failed = Signal(int, str)

    def __init__(self, path, settings, format_key, token, max_side=1600,
                 parent=None):
        super().__init__(parent)
        self._path = path
        self._settings = settings
        self._format_key = format_key
        self._token = token
        self._max_side = max_side

    def run(self):
        try:
            from ..image import engine

            data, width, height, _warnings = engine.preview(
                self._path, self._settings, max_side=self._max_side,
                format_key=self._format_key)
            self.done.emit(self._token, data, width, height)
        except Exception as error:  # noqa: BLE001 - message destiné à l'utilisateur
            self.failed.emit(self._token, str(error))


class ImageEstimateWorker(QThread):
    """Calcule le poids final sans écrire le fichier."""

    done = Signal(int, int)
    failed = Signal(int, str)

    def __init__(self, path, settings, format_key, token, parent=None):
        super().__init__(parent)
        self._path = path
        self._settings = settings
        self._format_key = format_key
        self._token = token

    def run(self):
        try:
            from ..image import engine

            size, _width, _height = engine.estimate(
                self._path, self._settings, self._format_key)
            self.done.emit(self._token, size)
        except Exception as error:  # noqa: BLE001 - message destiné à l'utilisateur
            self.failed.emit(self._token, str(error))


class ImageConvertWorker(QThread):
    """Applique les transformations et écrit le fichier final."""

    progress = Signal(float, str)
    done = Signal(dict)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, source, dest, format_key, settings, parent=None):
        super().__init__(parent)
        self._source = source
        self._dest = dest
        self._format_key = format_key
        self._settings = settings
        self._cancel = CancelToken()

    def cancel(self):
        self._cancel.cancel()

    def run(self):
        try:
            from ..image import engine

            result = engine.convert(
                self._source, self._dest, self._format_key, self._settings,
                progress=lambda fraction, message: self.progress.emit(
                    fraction, message), cancel=self._cancel)
            self.done.emit(result)
        except Cancelled:
            self.cancelled.emit()
        except Exception as error:  # noqa: BLE001 - message destiné à l'utilisateur
            self.failed.emit(str(error))


class VideoDescribeWorker(QThread):
    """Analyse une vidéo (pistes, dimensions, durée)."""

    done = Signal(object)
    failed = Signal(str)

    def __init__(self, path, parent=None):
        super().__init__(parent)
        self._path = path

    def run(self):
        try:
            from ..video import engine

            self.done.emit(engine.describe(self._path))
        except Exception as error:  # noqa: BLE001 - message destiné à l'utilisateur
            self.failed.emit(str(error))


class VideoThumbWorker(QThread):
    """Extrait une image de la vidéo pour l'aperçu."""

    done = Signal(int, bytes, float)
    failed = Signal(int, str)

    def __init__(self, path, seconds, token, max_side=960, parent=None):
        super().__init__(parent)
        self._path = path
        self._seconds = seconds
        self._token = token
        self._max_side = max_side

    def run(self):
        try:
            from ..video import engine

            data = engine.thumbnail(self._path, self._seconds,
                                    max_side=self._max_side)
            self.done.emit(self._token, data, self._seconds)
        except Exception as error:  # noqa: BLE001 - message destiné à l'utilisateur
            self.failed.emit(self._token, str(error))


class VideoConvertWorker(QThread):
    """Encode la vidéo vers le format choisi."""

    progress = Signal(float, str)
    done = Signal(dict)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, source, dest, format_key, settings, parent=None):
        super().__init__(parent)
        self._source = source
        self._dest = dest
        self._format_key = format_key
        self._settings = settings
        self._cancel = CancelToken()

    def cancel(self):
        self._cancel.cancel()

    def run(self):
        try:
            from ..video import engine

            result = engine.convert(
                self._source, self._dest, self._format_key, self._settings,
                progress=lambda fraction, message: self.progress.emit(
                    fraction, message), cancel=self._cancel)
            self.done.emit(result)
        except Cancelled:
            self.cancelled.emit()
        except Exception as error:  # noqa: BLE001 - message destiné à l'utilisateur
            self.failed.emit(str(error))


class BatchWorker(QThread):
    """Traite une liste de conversions, fichier après fichier."""

    itemStarted = Signal(int, str)
    itemProgress = Signal(int, float, str)
    itemDone = Signal(int, dict)
    itemFailed = Signal(int, str)
    allDone = Signal(int, int, int, bool)   # convertis, échecs, restants, annulé

    def __init__(self, entries, settings_by_kind, parent=None):
        super().__init__(parent)
        self._entries = entries
        self._settings = settings_by_kind
        self._cancel = CancelToken()

    def cancel(self):
        self._cancel.cancel()

    def run(self):
        from .. import batch

        converted = 0
        failed = 0
        processed = 0
        cancelled = False
        for index, entry in enumerate(self._entries):
            if self._cancel.is_set():
                cancelled = True
                break
            self.itemStarted.emit(index, entry.source)
            try:
                result = batch.convert_entry(
                    entry, self._settings.get(entry.kind),
                    progress=lambda fraction, message, index=index:
                    self.itemProgress.emit(index, fraction, message),
                    cancel=self._cancel)
                converted += 1
                self.itemDone.emit(index, result)
            except Cancelled:
                cancelled = True
                break
            except Exception as error:  # noqa: BLE001 - message utilisateur
                failed += 1
                self.itemFailed.emit(index, str(error))
            processed += 1
        self.allDone.emit(converted, failed,
                          len(self._entries) - processed, cancelled)
