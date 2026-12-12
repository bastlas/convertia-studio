"""Point d'entrée de l'interface graphique."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from .. import APP_NAME, __version__
from ..diagnostic import write_crash
from . import theme
from .window import MainWindow, window_icon


def run(argv=None):
    """Ouvre la fenêtre et bloque jusqu'à sa fermeture."""
    argv = list(sys.argv if argv is None else argv)
    app = QApplication(argv)
    _install_crash_handler()
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("ConvertiaStudio")
    app.setWindowIcon(window_icon())
    theme.apply_palette(app)

    initial = None
    candidates = [arg for arg in argv[1:] if not arg.startswith("-")]
    if candidates:
        initial = candidates[0]

    window = MainWindow(initial_path=initial)
    app.aboutToQuit.connect(window.shutdown)
    window.show()
    return app.exec()


def _install_crash_handler():
    def handler(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        try:
            path = write_crash(exc_type, exc, tb)
        except Exception:  # noqa: BLE001 - le gestionnaire ne doit pas planter
            path = None
        message = str(exc) or exc_type.__name__
        note = ("Un rapport a été enregistré :\n%s" % path if path else
                "Le rapport n'a pas pu être enregistré.")
        try:
            QMessageBox.critical(None, "Erreur inattendue",
                                 "%s\n\n%s" % (message, note))
        except Exception:  # noqa: BLE001 - application déjà en fermeture
            pass

    sys.excepthook = handler
