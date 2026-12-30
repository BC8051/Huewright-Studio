"""Huewright 3.2, the three rooms in one window: what the deep test found there."""
import os
from pathlib import Path
import sys
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtCore import QEvent, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

import test_beside31 as beside31  # noqa: E402


class Window(beside31.Window):
    def in_menus(self, act):
        """`act(menu)` for each menu that opens from now on; then it is closed."""
        def look():
            menu = QApplication.activePopupWidget()
            if isinstance(menu, QMenu):
                act(menu)
                menu.close()
            self.looks.start(5)
        self.looks = QTimer()
        self.looks.setSingleShot(True)
        self.looks.timeout.connect(look)
        self.addCleanup(self.looks.stop)
        self.looks.start(5)

    def later(self):
        """What was put off until control is back in the event loop (`deleteLater`) happens now, as in the running program."""
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()


class TheMenuOfTheSimilarPhotos(Window):
    """相似照片 opened its menu once. The menu was deleted with it (`exec_localized` deletes what it has shown), and from then on every
    list, of a folder, of an album or after a filter, ended in an error."""

    def test_opens_again_and_the_list_goes_on(self):
        for seed, name in enumerate(('a.jpg', 'b.jpg')):
            self.photo(name, seed)
        w = self.window()
        seen = []
        self.in_menus(lambda menu: seen.append([action.text() for action in menu.actions() if action.text()]))

        def press():
            count = len(seen)
            w.groups.button.click()
            self.wait(lambda: len(seen) > count, 'the menu')
            self.later()
        for _ in range(2):
            press()
        self.assertEqual(seen, [['把相似的照片分組', '全部收合', '全部展開', '標示可能閉眼']] * 2)
        w._select_language('en')
        press()
        self.assertNotIn('把相似的照片分組', seen[-1])
        w.groups.set_on(True)
        self.assertTrue(w.groups.on_action.isChecked())
        w._show_imported()
        self.open(w)


if __name__ == '__main__':
    unittest.main()
