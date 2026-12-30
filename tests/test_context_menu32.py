"""The menu of a photo (right click) can be opened again and again (found on the way in 3.2, as old as 3.0.1).

It is deleted once control is back in the event loop, and took the menu 照片評分 along, which belongs to the menu bar: from then on
every change of the selection ended in "Internal C++ object already deleted", halfway through."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image  # noqa: E402
from PySide6.QtCore import QEventLoop, QSettings, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from shiboken6 import isValid  # noqa: E402



class Again(unittest.TestCase):
    def test_after_the_menu_the_selection_goes_on(self):
        from tone_relay import desktop
        app = QApplication.instance() or QApplication([])
        app.setQuitOnLastWindowClosed(False)
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        top = Path(folder.name).resolve()
        (top / 'photos').mkdir()
        for index in range(2):
            Image.new('RGB', (160, 120), (90 + 60 * index, 110, 130)).save(top / 'photos' / f'{index}.jpg')
        w = desktop.MainWindow(settings=QSettings(str(top / 'p.ini'), QSettings.Format.IniFormat), data_dir=str(top / 'data'))

        def wait(predicate):
            end = monotonic() + 60
            while not predicate():
                self.assertLess(monotonic(), end)
                app.processEvents()
                sleep(.004)
        w.show()
        w.browse_folder(top / 'photos')
        wait(lambda: len(w.photos) == 2 and not w.jobs)
        for row in (0, 1, 0):
            w.list.setCurrentRow(row)
            QTimer.singleShot(150, lambda: app.activePopupWidget().close())
            w._photo_context_menu(w.list.visualItemRect(w.current.entry).center())
            loop = QEventLoop()             # (what is to be deleted is deleted by a loop, not by processEvents)
            QTimer.singleShot(60, loop.quit)
            loop.exec()
            self.assertTrue(isValid(w.rating_menu))
            w._sync_photo_menu()
            self.assertTrue(w.rating_menu.isEnabled())
        w.close()
        wait(lambda: not w.isVisible())


if __name__ == '__main__':
    unittest.main()
