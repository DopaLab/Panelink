import os
import sys
from pathlib import Path

from PySide6.QtCore import QLockFile, QStandardPaths, Qt
from PySide6.QtGui import QIcon, QFontDatabase
from PySide6.QtWidgets import QApplication

from panelink.store import Library
from panelink.studio import Studio
from panelink.widgets import ASSETS, message


def main():
    app = QApplication(sys.argv)
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    QFontDatabase.addApplicationFont(str(ASSETS / "ComicNeue-Regular.ttf"))
    app.setApplicationName("Panelink")
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(str(ASSETS / "logo.png")))
    app.setStyleSheet((ASSETS / "studio.qss").read_text(encoding="utf-8"))
    root = Path(os.environ.get("PANELINK_LIBRARY") or
                QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    library = Library(root)
    lock = QLockFile(str(root / "studio.lock"))
    if not lock.tryLock(0):
        message(None, "Panelink is already open for this library.")
        return 1
    try:
        studio = Studio(library)
        studio.show()
        return app.exec()
    finally:
        lock.unlock()


if __name__ == "__main__":
    raise SystemExit(main())
