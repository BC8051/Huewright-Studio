"""3.1, culling part A: the window's side of looking at the eyes (`eye_view`, docs/studio/CULLING-3.1.md).

The engine (`eyes`) is a stand-in here: it knows where the eyes are from a table, can be slow, fail or be held, and its
"camera JPEG" has the position written into every pixel, so that what is on the screen says which part of which photo it
is. The window is the real one, offscreen.
"""
from dataclasses import replace
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Lock
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QKeySequence, QMouseEvent, QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QMenu, QWidget  # noqa: E402

from tone_relay import eye_view, eyes, geometry as geo, i18n, photo_grid, shortcuts  # noqa: E402
from tone_relay.eyes import Eye, Face, Found  # noqa: E402
from tone_relay.geometry import Geometry  # noqa: E402

HAN = re.compile('[\u3400-\u9fff]')
TURNS = [Geometry(turns=turns, flip=flip) for flip in (False, True) for turns in range(4)]
SIZE = 1200, 800
LEFT, RIGHT = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton
NONE, ALT = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.AltModifier


def frame(size, number=0):
    """A picture that says at every pixel where it is: red and green are the position in steps of 8, blue the photo."""
    out = np.empty((size[1], size[0], 3), np.uint8)
    out[..., 0] = (np.arange(size[0]) // 8 % 256)[None]
    out[..., 1] = (np.arange(size[1]) // 8 % 256)[:, None]
    out[..., 2] = 40 + number % 200
    return out


def one_face(x, y, radius=.02, wide=.1):
    return Face((x - wide, y - wide, x + wide, y + wide), (Eye(x, y, radius), Eye(x + .03, y, radius * .8)), .9)


def at(x, y, source='faces', faces=None, size=SIZE):
    faces = (one_face(x, y),) if faces is None and source in ('faces', 'camera') else faces or ()
    return Found(source, (x, y), .2, tuple(faces), None, size)


class Engine:
    """In place of `tone_relay.eyes`: `table` is name -> Found, None or an exception."""

    def __init__(self):
        self.table, self.calls, self.lock = {}, [], Lock()
        self.delay, self.gate = 0., Event()
        self.gate.set()
        self.kept, self.stores = {}, 0
        self.there = {}                     # name -> what `find_in` finds
        self.pictures = {}

    def note(self, *call):
        with self.lock:
            self.calls.append(call)

    def names(self, kind):
        with self.lock:
            return [call[1] for call in self.calls if call[0] == kind]

    def wait(self, cancelled):
        end = monotonic() + self.delay
        while monotonic() < end or not self.gate.is_set():
            if cancelled is not None and cancelled():
                return False
            sleep(.002)
        return True

    def find(self, path, cancelled=None):
        self.note('find', path.name)
        if not self.wait(cancelled):
            self.note('stopped', path.name)
            return None
        found = self.table.get(path.name, at(.5, .5, 'none'))
        if isinstance(found, Exception):
            raise found
        return found

    def find_in(self, image, hint=None):
        self.note('find_in', image.shape)
        return self.there.get('*', hint)

    def crop(self, path, point, width, height, scale=1.):
        self.note('crop', path.name, width, height, scale)
        found = self.table.get(path.name)
        size = found.size if isinstance(found, Found) else SIZE
        if size not in self.pictures:
            self.pictures[size] = frame(size)
        picture = self.pictures[size]
        left, top = point[0] * size[0] - width / (2 * scale), point[1] * size[1] - height / (2 * scale)
        xs = np.floor(left + (np.arange(width) + (.5 if scale != 1 else 0)) / scale + (1e-6 if scale == 1 else 0)).astype(int)
        ys = np.floor(top + (np.arange(height) + (.5 if scale != 1 else 0)) / scale + (1e-6 if scale == 1 else 0)).astype(int)
        out = picture[np.clip(ys, 0, size[1] - 1)][:, np.clip(xs, 0, size[0] - 1)].copy()
        out[(ys < 0) | (ys >= size[1])] = 0
        out[:, (xs < 0) | (xs >= size[0])] = 0
        out[..., 2] = 40 + int(re.sub(r'\D', '', path.stem) or 0) % 200
        return out

    def store(self, folder):
        engine, engine.stores = self, self.stores + 1

        class Store:
            def get(self, path, signature):
                return engine.kept.get(path)

            def put(self, path, signature, found):
                if path not in engine.kept or engine.kept[path].source != 'user':
                    engine.kept[path] = found

            def choose(self, path, signature, point, found=None):
                engine.note('choose', path.name, point)
                engine.kept[path] = (replace(found, source='user', point=point) if found is not None
                                     else Found('user', point, .25))
                return engine.kept[path]

            def forget(self, path):
                engine.note('forget', path.name)
                engine.kept.pop(path, None)
        return Store()


class Positions(unittest.TestCase):
    def test_a_turned_position_is_where_the_window_draws_it(self):
        for turn in TURNS:
            for point in ((.2, .7), (.5, .5), (0., 1.)):
                m = geo.unit_matrix(turn, 300, 200)
                x, y, w = m @ np.array([*point, 1.])
                np.testing.assert_allclose(eye_view.seen(point, turn), (x / w, y / w), atol=1e-9)
                np.testing.assert_allclose(eye_view.camera(eye_view.seen(point, turn), turn), point, atol=1e-12)

    def test_the_other_faces_come_after_the_place_that_was_found(self):
        first, second = one_face(.3, .4), Face((.6, .2, .8, .6))
        self.assertEqual(eye_view.places(at(.31, .41, faces=(first, second))), [(.31, .41), (.7, .2 + .4 * .42)])
        by_hand = eye_view.places(at(.9, .9, 'user', (first, second)))
        self.assertEqual(by_hand[:2], [(.9, .9), (.3, .4)])
        self.assertEqual(eye_view.places(at(.35, .35, 'user', (first, second))), [(.35, .35), (.7, .2 + .4 * .42)])
        self.assertEqual(eye_view.places(at(.5, .5, 'none')), [(.5, .5)])

    def test_a_part_stays_in_the_picture(self):
        self.assertEqual(eye_view.within((-5, 790, 100, 40), SIZE), (0, 760, 100, 40))
        self.assertEqual(eye_view.within((0, 0, 5000, 40), SIZE), (0, 0, 1200, 40))
        for centre in ((600.3, 400.7), (3., 2.), (1199., 799.)):
            for step in (1, 2):
                left, top, width, height = eye_view.around(centre, 301, 199, SIZE, step)
                self.assertTrue(0 <= left and 0 <= top and left + width <= 1200 and top + height <= 800)
                self.assertEqual((left % step, top % step, width % step, height % step), (0, 0, 0, 0))
                self.assertGreaterEqual(min(width - 300, height - 198), 0)

    def test_the_place_in_the_developed_frame(self):
        known = at(.4, .4)
        moved = Found('faces', (.41, .39), .2, (one_face(.41, .39),), None, (300, 200))
        np.testing.assert_allclose(eye_view.developed_place(None, known, moved), (.41, .39))
        np.testing.assert_allclose(eye_view.developed_place((.6, .5), known, moved), (.61, .49))       # moved in the view
        self.assertEqual(eye_view.developed_place(None, known, None), (.4, .4))
        self.assertEqual(eye_view.developed_place(None, known, at(.8, .8)), (.4, .4))                  # another face
        self.assertEqual(eye_view.developed_place(None, None, None), (.5, .5))
        by_hand = replace(known, source='user', point=(.2, .2))
        np.testing.assert_allclose(eye_view.developed_place(None, by_hand, moved), (.21, .19))


class Cutting(unittest.TestCase):
    def test_a_part_of_a_turned_photo_is_that_part_of_the_turned_picture(self):
        engine, path = Engine(), Path('p7.jpg')
        engine.table['p7.jpg'] = at(.5, .5)
        whole = engine.crop(path, (.5, .5), *SIZE, 1.)
        with patch.object(eyes, 'crop', engine.crop):
            for turn in TURNS:
                turned, size = geo.apply_pixels(whole, turn), eye_view.seen_size(SIZE, turn)
                for rect in ((0, 0, *size), (11, 23, 301, 200), (size[0] - 90, size[1] - 41, 90, 41)):
                    piece = eye_view.cut(path, size, turn, rect)
                    left, top, width, height = rect
                    image = piece.image
                    self.assertEqual((image.width(), image.height()), (width, height))
                    for x, y in ((0, 0), (width - 1, 0), (width // 2, height - 1)):
                        color = image.pixelColor(x, y)
                        self.assertEqual((color.red(), color.green(), color.blue()), tuple(turned[top + y, left + x]), (turn, rect))

    def test_no_picture(self):
        with patch.object(eyes, 'crop', lambda *_: None):
            self.assertIsNone(eye_view.cut(Path('a.jpg'), SIZE, Geometry(), (0, 0, 10, 10)))

    def test_pictures_are_kept_up_to_a_limit(self):
        engine = Engine()
        with patch.object(eyes, 'crop', engine.crop):
            pieces = [eye_view.cut(Path(f'p{n}.jpg'), SIZE, Geometry(), (0, 0, 100, 100)) for n in range(6)]
        held = eye_view.Held(3 * pieces[0].bytes)
        for n, piece in enumerate(pieces[:3]):
            held.put(n, piece)
        held.get(0)                                             # looked at: the others go first
        held.put(3, pieces[3])
        self.assertEqual(sorted(held.items), [0, 2, 3])
        held.put(3, pieces[4])
        self.assertEqual(held.bytes, 3 * pieces[0].bytes)
        held.drop(0)
        held.drop(0)
        self.assertEqual(held.bytes, 2 * pieces[0].bytes)


class Words(unittest.TestCase):
    def test_every_text_is_there_in_all_languages_and_none_judges(self):
        catalog = json.loads(Path(i18n.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        source = Path(eye_view.__file__).read_text(encoding='utf-8')
        texts = {text for text in re.findall(r"'([^'\n]*[\u3400-\u9fff][^'\n]*)'", source)}
        texts |= {title for name, _, title, _, _ in shortcuts.COMMANDS if name in ('eyes', 'next_face', 'eye_developed')}
        self.assertGreater(len(texts), 25)
        for language in ('en', 'zh-Hans'):
            self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
            i18n.set_language(language)
            for text in texts:
                filled = re.sub(r'\{[^}]*\}', '12', text)
                translated = i18n.tr(filled)
                if language == 'en':
                    self.assertNotRegex(translated, HAN, text)
                else:
                    self.assertTrue(text in catalog[language] or translated != filled or not re.search('[這會說寫檔顯點張臉尋應調]', text), text)
                self.assertNotRegex(translated.lower(), 'sharp|blur|soft|quality|清晰|銳利|锐利|模糊|失焦|合焦', text)

    def test_the_keys(self):
        keys = {name: keys for name, _, _, keys, _ in shortcuts.COMMANDS}
        self.assertEqual((keys['eyes'], keys['next_face'], keys['eye_developed']), (('Y',), ('N',), ('Shift+Y',)))


class Window(unittest.TestCase):
    """One window for all tests of a class (a closed one gives its memory back only at the end of the process), and a
    folder of photos of its own for each test."""
    count = 8

    @classmethod
    def setUpClass(cls):
        import tone_relay.desktop as desktop
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        cls.home = TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls.home.cleanup)
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = cls.home.name
        cls.settings = QSettings(str(Path(cls.home.name) / 'p.ini'), QSettings.Format.IniFormat)
        cls.w = w = desktop.MainWindow(settings=cls.settings, data_dir=cls.home.name)
        w.background_looks = False                  # (thumbnails are not this module's subject)
        w.resize(1380, 865)
        w.show()
        cls.usual = w.eyes.limit, w.eyes.pool.maxThreadCount(), w.eyes.cells.limit

    @classmethod
    def tearDownClass(cls):
        w = cls.w
        w._save_catalog()
        end = monotonic() + 60
        while (w.jobs or w.pending_saves) and monotonic() < end:
            cls.app.processEvents()
            sleep(.002)
        w.close()
        w.deleteLater()

    def spin(self, seconds=.1):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            sleep(.002)

    def wait(self, predicate, message, seconds=90):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.002)
        self.fail(message)

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.engine = engine = Engine()
        for name, stand_in in (('find', engine.find), ('find_in', engine.find_in), ('crop', engine.crop), ('EyeStore', engine.store)):
            self.instead(eyes, name, stand_in)
        self.instead(self.w, '_alert', lambda title, error: self.fail(f'{title}: {error}'))
        self.addCleanup(self.as_new)
        self.photos = self.root / 'photos'
        self.photos.mkdir()
        self.make(self.count)
        self.w.activateWindow()
        self.w.gallery.setFocus()
        self.open()
        engine.calls.clear()

    def instead(self, target, name, value):
        patched = patch.object(target, name, value)
        patched.start()
        self.addCleanup(patched.stop)

    def as_new(self):
        """The window as it was before the test: both modes off, nothing known of any photo."""
        w, own = self.w, self.w.eyes
        self.engine.gate.set()
        if w.closed:
            return
        w._finish_drag_edit()
        w._set_gallery(True)
        own.set_only(False)
        self.wait(lambda: not w.jobs and not w.loading, 'jobs')
        for known in (own.records, own.chosen, own.stamps, own.again, own.raw_sizes, own.shown_cell, own.cells, own.pieces,
                      w.unsupported, w.load_failed, w.undo_history, w.redo_history):
            known.clear()
        own._store = None
        own.limit, threads, own.cells.limit = self.usual
        own.pool.setMaxThreadCount(threads)
        own.rest.setInterval(eye_view.REST)
        own.size_choice.set_index(1)
        own.view.zoom_to(1.)
        w.rating_filter.setCurrentIndex(0)
        w.resize(1380, 865)

    def make(self, count, start=0):
        for number in range(start, start + count):
            name = f'p{number:04d}.jpg'
            Image.fromarray(frame(SIZE, number)).save(self.photos / name, quality=95, subsampling=0)
            self.engine.table[name] = at(.2 + .07 * (number % 9), .3 + .05 * (number % 7))

    def open(self, folder=None):
        w, folder = self.w, folder or self.photos
        w.browse_folder(folder)
        names = sorted(folder.glob('*.jpg'))
        self.wait(lambda: w.folder == folder and len(w.photos) == len(names), 'folder')
        self.wait(lambda: not w.jobs and all(not shot.entry.icon().isNull() for shot in w.photos), 'thumbnails')

    def key(self, keys):
        QTest.keySequence(self.w, QKeySequence(keys))
        self.app.processEvents()

    def idle(self):
        self.spin(.03)
        self.wait(lambda: not self.w.jobs and not self.w.eyes.timer.isActive(), 'work done')

    def single(self, row=0):
        """The normal single view of a photo, settled."""
        w = self.w
        w.list.setCurrentRow(row)
        w._set_gallery(False)
        self.settled()

    def settled(self):
        w = self.w
        self.wait(lambda: w.current is not None and w.current.photo is not None and w.preview_pixels is not None
                  and not w.preview_running and w.last_preview == w.preview_revision, 'settled')

    def mouse(self, widget, kind, pos, button=LEFT, modifiers=NONE):
        pos = QPointF(pos)
        held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else button
        self.app.sendEvent(widget, QMouseEvent(kind, pos, QPointF(widget.mapToGlobal(pos.toPoint())),
                                               Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else button, held, modifiers))

    def click(self, widget, pos, button=LEFT, modifiers=NONE):
        self.mouse(widget, QEvent.Type.MouseButtonPress, pos, button, modifiers)
        self.mouse(widget, QEvent.Type.MouseButtonRelease, pos, button, modifiers)
        self.app.processEvents()

    def drag(self, widget, start, end):
        start, end = QPointF(start), QPointF(end)
        self.mouse(widget, QEvent.Type.MouseButtonPress, start)
        for step in (.5, 1.):
            self.mouse(widget, QEvent.Type.MouseMove, start + (end - start) * step)
        self.mouse(widget, QEvent.Type.MouseButtonRelease, end)
        self.app.processEvents()

    # what is on the screen
    @staticmethod
    def pixel(widget, x, y):
        color = widget.grab().toImage().pixelColor(int(x), int(y))
        return color.red(), color.green(), color.blue()

    def shows(self, color, place, number, size=SIZE, by=1):
        """The pixel is of the photo `number` at `place` (fractions of the camera's picture)."""
        for value, wanted in zip(color, (place[0] * size[0] // 8, place[1] * size[1] // 8)):
            self.assertLessEqual(abs((value - wanted + 128) % 256 - 128), by, (color, place))
        if number is not None:
            self.assertAlmostEqual(color[2], 40 + number, delta=1)

    def cell_box(self, row):
        gallery = self.w.gallery
        return photo_grid.picture_box(gallery.visualRect(gallery.model().index(row, 0)))

    def cell_pixel(self, row):
        """The middle of a cell's picture, as painted."""
        box = self.cell_box(row)
        return self.pixel(self.w.gallery.viewport(), box.left() + box.width() // 2, box.top() + box.height() // 2)

    def middle(self, widget=None):
        """The pixel in the middle of the eye view (or of the photo's canvas)."""
        widget = widget or self.w.eyes.view
        return self.pixel(widget, widget.width() // 2, widget.height() // 2)

    def point(self, number):
        return self.engine.table[f'p{number:04d}.jpg'].point


class Off(Window):
    def test_nothing_is_searched_or_kept_while_both_modes_are_off(self):
        w = self.w
        w.gallery.verticalScrollBar().setValue(50)
        self.single(1)
        self.key('Right')
        self.settled()
        w._set_photo_mark(rating=2)
        self.key('G')
        self.key('N')                               # (the next face of nothing)
        self.idle()
        self.assertEqual((self.engine.calls, self.engine.stores), ([], 0))
        self.assertFalse(w.eyes.timer.isActive())
        self.assertFalse((Path(self.home.name) / 'eyes').exists())
        self.assertIs(w.gallery.itemDelegate(), w.gallery_cells)
        self.assertEqual((w.gallery.gridSize().width(), w.gallery.gridSize().height()), (176, 160))

    def test_the_controls_are_only_where_they_belong(self):
        w, own = self.w, self.w.eyes
        self.assertTrue(own.only_button.isVisible())
        self.assertFalse(own.size_choice.isVisible() or own.note.isVisible() or own.view_bar.isVisible())
        self.single()
        self.assertFalse(own.grid_bar.isVisible() or own.view_bar.isVisible())
        self.assertTrue(w.photo_controls.isVisible())
        height = w.canvas.height()

        def rows():
            """What lies above and below the picture, and how high it is: what moved it has another height afterwards."""
            found, widget = {}, w.stage_stack
            while widget is not None and widget is not w:
                parent = widget.parentWidget()
                for other in parent.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly) if parent is not None else ():
                    if other.isVisible():
                        found[f'{type(other).__name__} {other.objectName()} {other.accessibleName()} {other.x()},{other.y()}'] = other.height()
                widget = parent
            found.update({f'control {index} {getattr(one, "text", str)()!r}': one.height() for index, one in enumerate(
                w.photo_controls.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)) if one.isVisible()})
            return found
        before = rows()
        own.view_bar.setFixedHeight(5)              # (whatever it was when the window was built: a Mac's buttons grow after that)
        self.key('Y')
        self.assertTrue(own.view_bar.isVisible())
        self.assertFalse(w.photo_controls.isVisible() or own.grid_bar.isVisible())
        self.assertEqual(own.view.height(), height,                                 # (the picture's place stays; 581 of 584 on that host)
                         dict(moved=sorted(set(rows().items()) ^ set(before.items())), progress=w.progress.isVisible(), busy=len(w.busy_jobs), status=w.status.height(), bar=own.view_bar.height(),
                              jobs=[getattr(job[0].work, '__qualname__', repr(job[0].work)) for job in w.jobs.values()]))
        self.key('Y')
        self.assertEqual(w.canvas.height(), height)

    def test_the_photo_keeps_its_place_while_there_is_work(self):
        w = self.w
        self.single()
        self.idle()
        height, row = w.canvas.height(), w.progress.parentWidget().height()
        for shown in (True, False, True):
            w.progress.setVisible(shown)
            self.spin(.05)
            self.assertEqual((w.canvas.height(), w.progress.parentWidget().height()), (height, row))
            if shown:
                self.assertEqual(w.progress.width(), 74)
                self.assertGreaterEqual(w.progress.height(), 12)                    # (it is still to be seen)
        w.progress.hide()
        # Nor does it move with what the row says: Chinese text is 3 px higher than Latin, and on a Mac nothing else in the row was Chinese.
        was = {line: line.text() for line in (w.engine_status, w.file_status, w.status)}
        try:
            for line in was:
                line.setText('GPU')
            self.spin(.05)
            self.assertEqual((w.canvas.height(), w.progress.parentWidget().height()), (height, row))
            for text in ('預覽處理完成', 'p0001.jpg', ''):
                w.status.setText(text)
                self.spin(.05)
                self.assertEqual((w.canvas.height(), w.progress.parentWidget().height()), (height, row), text)
        finally:
            for line, text in was.items():
                line.setText(text)


class Grid(Window):
    def test_the_key_shows_the_eyes_and_takes_them_away(self):
        w = self.w
        former = w.gallery.itemDelegate(), w.gallery.gridSize()
        self.key('Y')
        self.assertTrue(w.eyes.only and w.eyes.only_button.isChecked() and w.eyes.note.isVisible())
        self.idle()
        for row in range(4):
            self.shows(self.cell_pixel(row), self.point(row), row)
        self.assertGreater(w.gallery.gridSize().width(), former[1].width())
        self.key('Y')
        self.assertFalse(w.eyes.only or w.eyes.only_button.isChecked() or w.eyes.note.isVisible())
        self.assertEqual((w.gallery.itemDelegate(), w.gallery.gridSize()), former)
        asked = len(self.engine.calls)
        w.eyes.only_button.click()                                                 # (kept: nothing is read again)
        self.idle()
        self.assertEqual(len(self.engine.calls), asked)
        self.shows(self.cell_pixel(1), self.point(1), 1)

    def test_the_whole_photo_is_in_the_corner_and_the_badge_and_the_name_stay(self):
        w = self.w
        self.key('Y')
        self.idle()
        box, viewport = self.cell_box(0), w.gallery.viewport()
        corner = w.eyes.delegate.corner_box(box)
        first = viewport.grab().toImage()
        # the thumbnail: from the top left of the photo to its bottom right within the corner
        low, high = first.pixelColor(corner.left() + 2, corner.bottom() - 40), first.pixelColor(corner.left() + 60, corner.bottom() - 2)
        self.assertLess(low.red(), 25)
        self.assertGreater(high.red(), 110)
        badge = photo_grid.badge_rect(box).center() + QPoint(0, -2)
        w.photos[0].entry.setData(photo_grid.EDITED_ROLE, True)
        self.spin(.05)
        self.assertNotEqual(viewport.grab().toImage().pixelColor(badge), first.pixelColor(badge))
        w.list.setCurrentRow(0)
        w._set_photo_mark(rating=4, flag=1)
        self.assertIn('★4', w.gallery.model().index(0, 0).data())

    def test_the_thumbnail_stays_while_the_eye_is_looked_for(self):
        w = self.w
        self.engine.gate.clear()
        w.gallery.clearSelection()
        self.key('Y')
        self.spin(.1)
        self.assertEqual(w.eyes.cell(w.photos[1]), (None, None))
        box = self.cell_box(1)
        thumb = w.eyes.delegate.picture_rect(self.w.gallery.visualRect(w.gallery.model().index(1, 0)), w.photos[1].entry.icon())
        self.assertGreater(thumb.width(), 100)
        color = self.pixel(w.gallery.viewport(), thumb.right() - 3, thumb.bottom() - 3)
        self.assertGreater(color[0], 140)                                           # (the photo's lower right corner)
        self.engine.gate.set()
        self.idle()
        self.shows(self.cell_pixel(1), self.point(1), 1)
        self.assertTrue(box.contains(thumb))

    def test_what_is_in_view_comes_first_then_the_rest_in_the_direction_of_scrolling(self):
        w = self.w
        self.make(60)
        self.open()
        w.eyes.pool.setMaxThreadCount(1)
        w.eyes.limit = 1
        w.list.setCurrentRow(30)
        self.key('Y')
        self.spin(.05)
        first, last = w.eyes.visible_rows()
        self.assertTrue(0 < first <= 30 <= last < 59)
        self.idle()
        rows = [int(name[1:5]) for name in self.engine.names('find')]
        shown = last - first + 1
        self.assertEqual(rows[:shown], list(range(first, last + 1)))
        self.assertEqual(rows[shown:], [*range(last + 1, 60), *range(first - 1, -1, -1)])
        self.assertEqual(len(rows), len(set(rows)))

    def test_scrolling_up_goes_on_upwards(self):
        w = self.w
        self.make(60)
        self.open()
        w.eyes.pool.setMaxThreadCount(1)
        w.eyes.limit = 1
        w.list.setCurrentRow(59)
        self.engine.gate.clear()
        self.key('Y')
        self.spin(.05)
        w.gallery.verticalScrollBar().setValue(w.gallery.verticalScrollBar().maximum() // 2)
        self.spin(.05)
        first, last = w.eyes.visible_rows()
        self.engine.calls.clear()
        self.engine.gate.set()
        self.idle()
        rows = [int(name[1:5]) for name in self.engine.names('find')]
        shown = last - first + 1
        self.assertEqual(rows[:shown], list(range(first, last + 1)))
        self.assertEqual(rows[shown:shown + first], list(range(first - 1, -1, -1)))

    def test_little_is_asked_for_in_advance_and_leaving_stops_it(self):
        w = self.w
        self.make(60)
        self.open()
        self.engine.gate.clear()
        self.key('Y')
        self.spin(.1)
        names = [getattr(job[0].work, '__qualname__', repr(job[0].work)) for job in w.jobs.values()]
        self.assertLessEqual(len(w.eyes.running), w.eyes.pool.maxThreadCount() + 1, names)     # (the window may have other work: 3 of 2 once)
        self.assertLessEqual(w.eyes.pool.maxThreadCount(), 3)
        self.key('Y')
        self.wait(lambda: not w.jobs, 'stopped, though the search never answers')
        self.assertLessEqual(len(self.engine.names('find')), w.eyes.limit)
        self.assertEqual((w.eyes.records, len(w.eyes.cells.items)), ({}, 0))
        self.engine.gate.set()
        self.key('Y')
        self.idle()
        self.assertEqual(len(w.eyes.records), 60)                                  # (those that were stopped too)

    def test_another_folder_or_a_removed_photo_stops_the_work_for_it(self):
        w = self.w
        other = self.root / 'other'
        other.mkdir()
        Image.fromarray(frame(SIZE, 77)).save(other / 'p0077.jpg', quality=95)
        self.engine.table['p0077.jpg'] = at(.6, .6)
        self.engine.gate.clear()
        self.key('Y')
        self.spin(.05)
        self.settings.setValue('delete/confirm', False)
        first = w.photos[0]
        w.list.setCurrentRow(0)
        self.key('Delete')
        self.assertNotIn(first, w.photos)
        self.wait(lambda: 'p0000.jpg' in self.engine.names('stopped'), 'stopped')
        self.assertNotIn(first.path, w.eyes.records)
        w.browse_folder(other)
        self.wait(lambda: len(w.photos) == 1, 'folder')
        self.assertTrue(w.eyes.only)
        self.engine.gate.set()
        self.idle()
        self.assertEqual([path.name for path in w.eyes.records], ['p0077.jpg'])
        self.shows(self.cell_pixel(0), (.6, .6), 77)

    def test_what_is_no_eye_is_said(self):
        w, table = self.w, self.engine.table
        table['p0000.jpg'] = at(.4, .4, 'focus')
        table['p0001.jpg'] = at(.5, .5, 'none')
        table['p0002.jpg'] = None
        table['p0003.jpg'] = ValueError('not a picture')
        table['p0005.jpg'] = at(.3, .3, faces=(one_face(.3, .3), one_face(.6, .3), one_face(.8, .3)))
        (self.photos / 'p0004.jpg').unlink()
        said = []
        with patch.object(eye_view, '_pill', lambda painter, text, **places: said.append(text) or eye_view.QRect(0, 0, 9, 9)):
            counted = []
            with patch.object(eye_view.EyeCells, '_paint_count', staticmethod(lambda _painter, _box, count: counted.append(count))):
                self.key('Y')
                self.idle()
                said.clear()
                counted.clear()
                viewport = w.gallery.viewport()
                viewport.grab()
                self.assertEqual(sorted(said), sorted(['對焦點', '沒有找到眼睛', '沒有相機 JPEG', '無法讀取', '找不到檔案']))
                self.assertEqual(counted, [3])
        self.shows(self.cell_pixel(0), (.4, .4), 0)
        self.assertEqual(self.engine.names('find').count('p0003.jpg'), 1)          # (not again and again)
        table['p0003.jpg'] = at(.7, .4)
        self.key('Y')
        self.key('Y')                                                              # opened again: tried again
        self.idle()
        self.shows(self.cell_pixel(3), (.7, .4), 3)
        self.assertEqual(self.engine.names('find').count('p0001.jpg'), 1)

    def test_three_sizes_are_remembered_and_the_normal_grid_keeps_its_own(self):
        import tone_relay.desktop as desktop
        w = self.w
        normal = w.gallery.gridSize()
        self.key('Y')
        self.idle()
        widths = []
        for index in range(3):
            w.eyes.size_choice.group.button(index).click()
            self.idle()
            widths.append(w.gallery.gridSize().width())
            box = self.cell_box(0)
            self.assertEqual((box.width(), box.height()), eye_view.SIZES[index][2].toTuple())
            self.shows(self.cell_pixel(0), self.point(0), 0)
            self.assertEqual(w.eyes.cell(w.photos[0])[0].image.width(), box.width())   # one pixel of the JPEG a pixel
        self.assertEqual(widths, sorted(set(widths)))
        self.key('Y')
        self.assertEqual(w.gallery.gridSize(), normal)
        other = desktop.MainWindow(settings=self.settings, data_dir=str(self.root / 'second'))
        self.addCleanup(other.deleteLater)
        self.addCleanup(other.close)
        self.assertEqual(other.eyes.size_choice.index(), 2)

    def test_the_former_picture_stays_until_the_other_size_is_there(self):
        w = self.w
        self.key('Y')
        self.idle()
        self.engine.gate.clear()
        crops = self.engine.crop
        with patch.object(eyes, 'crop', lambda *arguments: self.engine.gate.wait(20) and crops(*arguments)):
            w.eyes.size_choice.group.button(2).click()
            self.spin(.1)
            self.shows(self.cell_pixel(0), self.point(0), 0)
            self.engine.gate.set()
            self.idle()
        self.assertEqual(w.eyes.cell(w.photos[0])[0].image.width(), 400)

    def test_enter_opens_a_photo_from_the_normal_grid_without_the_lists_own_help(self):
        w = self.w
        self.assertFalse(w.eyes.only)
        w.gallery.activated.disconnect()                # (Qt does not send it for Return on a Mac)
        self.addCleanup(w.gallery.activated.connect, lambda _: w._set_gallery(False))
        for row, key in ((3, Qt.Key.Key_Return), (4, Qt.Key.Key_Enter)):
            w._set_gallery(True)
            w.list.setCurrentRow(row)
            QTest.keyClick(w.gallery, key)
            self.assertFalse(w.gallery_open)
            self.settled()
            self.assertEqual(w.current.path.name, f'p000{row}.jpg')

    def test_the_keys_of_the_grid_do_what_they_do(self):
        w = self.w
        self.key('Y')
        self.idle()
        w.list.setCurrentRow(1)
        self.key('Right')
        self.assertEqual(w.list.currentRow(), 2)
        self.key('4')
        self.key('Z')
        self.assertEqual((w.photos[2].catalog_mark.rating, w.photos[2].catalog_mark.flag), (4, 1))
        w.gallery.selectAll()
        self.key('X')
        self.assertTrue(all(shot.catalog_mark.flag == -1 for shot in w.photos))
        self.key('U')
        self.assertEqual(len(w._selected_photos()), self.count)
        w.rating_filter.setCurrentIndex(w.rating_filter.findData(4))
        self.spin(.05)
        self.assertEqual([shot.path.name for shot in w.photos], ['p0002.jpg'])
        self.idle()
        self.shows(self.cell_pixel(0), self.point(2), 2)
        w.rating_filter.setCurrentIndex(0)
        self.spin(.05)
        w.list.setCurrentRow(5)
        QTest.keyClick(w.gallery, Qt.Key.Key_Return)
        self.assertFalse(w.gallery_open or w.eyes.single)
        self.settled()
        self.assertEqual(w.current.path.name, 'p0005.jpg')
        self.key('G')
        self.assertTrue(w.gallery_open and w.eyes.only)
        self.assertIs(w.gallery.itemDelegate(), w.eyes.delegate)

    def test_a_double_click_opens_the_photo(self):
        w = self.w
        self.key('Y')
        self.idle()
        view, spot = w.gallery.viewport(), self.cell_box(2).center()
        self.click(view, spot)
        self.mouse(view, QEvent.Type.MouseButtonDblClick, spot)
        self.mouse(view, QEvent.Type.MouseButtonRelease, spot)
        self.assertFalse(w.gallery_open)
        self.assertEqual(w.current.path.name, 'p0002.jpg')
        self.settled()

    def test_a_photo_turned_by_the_user_has_its_eye_turned(self):
        w = self.w
        self.key('Y')
        self.idle()
        w.list.setCurrentRow(1)
        straight = self.w.gallery.viewport().grab(self.cell_box(1)).toImage()
        self.key('Ctrl+]')
        self.idle()
        self.assertEqual(w.photos[1].geometry.turns, 1)
        self.shows(self.cell_pixel(1), self.point(1), 1)
        turned = self.w.gallery.viewport().grab(self.cell_box(1)).toImage()
        x, y = straight.width() // 2, straight.height() // 2
        # what was above the eye is to its right now
        above, right = straight.pixelColor(x, y - 60), turned.pixelColor(x + 60, y)
        self.assertAlmostEqual(above.green(), right.green(), delta=1)
        self.assertAlmostEqual(above.red(), right.red(), delta=1)
        self.assertNotAlmostEqual(above.green(), straight.pixelColor(x, y).green(), delta=4)

    def test_the_pictures_stay_within_their_memory_and_those_in_view_are_there(self):
        w = self.w
        self.make(80)
        self.open()
        one = 260 * 195 * 4
        w.eyes.cells.limit = 20 * one
        self.key('Y')
        self.idle()
        self.assertLessEqual(w.eyes.cells.bytes, w.eyes.cells.limit)
        self.assertEqual(len(w.eyes.records), 80)                                  # the places are known for all of them
        self.assertLess(len(self.engine.names('crop')), 40)
        for row in (70, 35, 0):
            w.gallery.scrollTo(w.gallery.model().index(row, 0))
            self.idle()
            first, last = w.eyes.visible_rows()
            self.assertTrue(first <= row <= last)
            for shown in range(first, last + 1):
                self.assertIsNotNone(w.eyes.cell(w.photos[shown])[0], (row, shown))
            self.assertLessEqual(w.eyes.cells.bytes, w.eyes.cells.limit)

    def test_a_file_that_was_replaced_is_looked_at_again(self):
        w = self.w
        self.key('Y')
        self.idle()
        path = w.photos[0].path
        Image.fromarray(frame((900, 600), 0)).save(path, quality=90)
        self.engine.kept.pop(path)
        self.engine.table[path.name] = at(.8, .2)
        self.instead(w, '_ask_changed', lambda _text: False)
        w.browse_folder(self.photos)
        self.idle()
        self.assertEqual(self.engine.names('find').count(path.name), 2)
        self.shows(self.cell_pixel(0), (.8, .2), 0)

    def test_the_place_is_said_in_a_cell_and_taken_back(self):
        w = self.w
        self.key('Y')
        self.idle()
        index, box = w.gallery.model().index(1, 0), self.cell_box(1)
        menu = QMenu()
        self.addCleanup(menu.deleteLater)
        spot = box.center() + QPoint(40, -30)
        w.eyes.cell_actions(menu, index, spot)
        action = next(action for action in menu.actions() if action.text() == '眼睛在這裡')
        action.trigger()
        self.idle()
        x, y = self.point(1)
        place = x + 40 / SIZE[0], y - 30 / SIZE[1]
        self.shows(self.cell_pixel(1), place, 1)
        kept = self.engine.kept[w.photos[1].path]
        self.assertEqual(kept.source, 'user')
        np.testing.assert_allclose(kept.point, place, atol=2 / SIZE[1])
        self.assertFalse(w.photos[1].edited or w.pending_saves)                    # (nothing of the photo has changed)
        menu.clear()
        w.eyes.cell_actions(menu, index, box.center())
        next(action for action in menu.actions() if action.text() == '重新尋找').trigger()
        self.idle()
        self.shows(self.cell_pixel(1), self.point(1), 1)
        self.assertIn(('forget', 'p0001.jpg'), self.engine.calls)
        self.assertEqual(self.engine.kept[w.photos[1].path].source, 'faces')
        menu.clear()
        w.eyes.cell_actions(menu, w.gallery.model().index(-1, 0), QPoint(1, 1))
        self.assertEqual(menu.actions(), [])

    def test_the_grids_menu_can_be_opened_on_a_cell(self):
        w = self.w
        self.key('Y')
        self.idle()
        shown = []
        with patch('tone_relay.desktop.exec_localized', lambda menu, _where: shown.append([a.text() for a in menu.actions()])):
            w._photo_context_menu(self.cell_box(0).center(), w.gallery)
            self.key('Y')
            w._photo_context_menu(self.cell_box(0).center(), w.gallery)
        self.assertIn('眼睛在這裡', shown[0])
        self.assertNotIn('眼睛在這裡', shown[1])


class Single(Window):
    def look(self, row=0):
        self.w.list.setCurrentRow(row)
        self.w._set_gallery(False)
        self.key('Y')
        self.assertTrue(self.w.eyes.single)
        self.assertIs(self.w.stage_stack.currentWidget(), self.w.eyes.view)

    def test_the_eye_is_there_before_the_photo_is_developed(self):
        import tone_relay.desktop as desktop
        w, gate, load = self.w, Event(), desktop.load_photo
        self.addCleanup(gate.set)
        with patch.object(desktop, 'load_photo', lambda *a, **k: gate.wait(60) and load(*a, **k)):
            self.look(3)
            self.wait(lambda: w.eyes.view.found is not None, 'found')
            self.shows(self.middle(), self.point(3), 3)
            self.assertIsNone(w.current.photo)
            gate.set()
            self.settled()
        self.assertIs(w.stage_stack.currentWidget(), w.eyes.view)

    def test_to_the_eye_and_on_from_photo_to_photo(self):
        w = self.w
        self.look(2)
        self.idle()
        self.shows(self.middle(), self.point(2), 2)
        for number in (3, 4, 5):
            self.key('Right')
            self.assertIs(w.stage_stack.currentWidget(), w.eyes.view)
            self.wait(lambda: w.eyes.view.found is not None and w.eyes.pieces_of(w.current, Geometry()), 'its eye')
            self.shows(self.middle(), self.point(number), number)
        self.key('Left')
        self.shows(self.middle(), self.point(4), 4)                                # (it was kept: at once)
        self.assertEqual(w.current.path.name, 'p0004.jpg')

    def test_the_next_photos_are_ready_before_they_are_asked_for(self):
        w = self.w
        self.look(1)
        self.idle()
        self.key('Right')
        self.shows(self.middle(), self.point(2), 2)                                # without waiting for anything
        w.eyes.rest.stop()
        self.idle()
        ahead = {key[0].name for key in w.eyes.pieces.items}
        self.assertTrue({'p0001.jpg', 'p0002.jpg', 'p0003.jpg', 'p0004.jpg', 'p0005.jpg'} <= ahead)
        self.assertNotIn('p0007.jpg', ahead)

    def test_flipping_fast_opens_no_photo_and_resting_opens_one(self):
        w = self.w
        self.make(50)
        self.open()
        opened, load = [], w._load_source
        self.instead(w, '_load_source', lambda shot: (opened.append(shot.path.name), load(shot)))
        full = []
        with patch('tone_relay.desktop.FullFrame.get', lambda *_: full.append(1)):
            self.look(0)
            self.engine.delay = .2
            opened.clear()
            for _ in range(40):
                self.key('Right')
                self.spin(.01)
                self.assertLessEqual(len(w.loading), 1)
                self.assertLessEqual(len(w.eyes.running), w.eyes.limit + 3)
            self.assertEqual(w.current.path.name, 'p0040.jpg')
            self.assertEqual(opened, [])
            self.wait(lambda: w.current.photo is not None, 'the photo that is stayed on')
            self.idle()
        self.assertEqual(opened[0], 'p0040.jpg')
        self.assertLessEqual(set(opened), {'p0040.jpg', 'p0041.jpg', 'p0039.jpg'})  # (it and its neighbours, as ever)
        self.assertEqual(full, [])
        self.assertIs(w.stage_stack.currentWidget(), w.eyes.view)
        self.shows(self.middle(), self.point(40), 40)
        finished = len(self.engine.names('find')) - len(self.engine.names('stopped'))
        self.assertLess(finished, 25)                                              # (most were passed: the search was stopped)

    def test_no_queue_of_photos_that_were_looked_at_shortly(self):
        w = self.w
        w.eyes.rest.setInterval(5)
        gate = Event()
        self.addCleanup(gate.set)
        import tone_relay.desktop as desktop
        load = desktop.load_photo
        with patch.object(desktop, 'load_photo', lambda *a, **k: gate.wait(30) and load(*a, **k)):
            self.look(0)
            for _ in range(6):
                self.key('Right')
                self.spin(.05)
                self.assertLessEqual(len(w.loading), w.pool.maxThreadCount())
            gate.set()
            self.wait(lambda: w.current.photo is not None, 'the last one')
        self.assertEqual(w.current.path.name, 'p0006.jpg')
        self.idle()

    def test_every_way_out(self):
        w = self.w
        self.single(1)
        for leave in ('Y', 'D', 'Space', 'Esc'):
            self.key('Y')
            self.assertTrue(w.eyes.single, leave)
            self.idle()
            self.key(leave)
            self.assertFalse(w.eyes.single, leave)
            self.assertIs(w.stage_stack.currentWidget(), w.canvas, leave)
            self.assertEqual(w.canvas.zoom, 1., leave)
            self.assertTrue(w.photo_controls.isVisible(), leave)
        self.key('Y')
        w.eyes.back_button.click()
        self.assertFalse(w.eyes.single)
        self.key('Y')
        w.view_group.button(1).click()
        self.assertFalse(w.eyes.single)
        self.key('Y')
        self.key('G')
        self.assertTrue(w.gallery_open and not w.eyes.single)
        self.assertIs(w.stage_stack.currentWidget(), w.gallery)
        self.assertEqual(w.eyes.pieces.bytes, 0)

    def test_leaving_before_the_photo_was_opened_opens_it(self):
        w = self.w
        w.eyes.rest.setInterval(60000)
        self.look(0)
        self.key('Right')
        self.key('Right')
        self.assertIsNone(w.current.photo)
        self.key('Esc')
        self.settled()
        self.assertIs(w.stage_stack.currentWidget(), w.canvas)
        self.assertEqual(w.current.path.name, 'p0002.jpg')
        self.shows(self.middle(w.canvas), (.5, .5), 2, by=3)

    def test_the_photo_is_opened_behind_the_eye(self):
        w = self.w
        self.look(4)
        self.settled()
        self.idle()
        self.assertIs(w.stage_stack.currentWidget(), w.eyes.view)
        self.assertIs(w.eyes.opened, w.current)
        self.assertEqual(w.full_frames, {})

    def test_the_caption_names_the_jpeg_and_its_size(self):
        w, view = self.w, self.w.eyes.view
        self.look(0)
        self.idle()
        view.grab()
        self.assertEqual(view.lines, ('JPEG 100% · 1200 × 800', ''))
        shot = w.photos[1]
        self.key('Right')
        self.idle()
        shot.path = shot.path.with_suffix('.RAF')                                  # (as a RAW with a smaller JPEG)
        view._describe()
        self.assertEqual(view.lines[0], '相機 JPEG 100% · 1200 × 800')
        w.eyes.raw_sizes[shot.path] = 7728, 5152
        photo, shot.photo = shot.photo, None
        view._describe()
        self.assertEqual(view.lines[0], '相機 JPEG 100% · 1200 × 800（RAW 是 7728 × 5152）')
        view.zoom_to(2.)
        self.assertTrue(view.lines[0].startswith('相機 JPEG 200%'))
        w.eyes.raw_sizes[shot.path] = 1206, 804                                    # (a margin of some pixels is no other size)
        view._describe()
        self.assertNotIn('RAW', view.lines[0])
        shot.path, shot.photo = shot.path.with_suffix('.jpg'), photo

    def test_what_is_no_eye_is_said(self):
        w, table, view = self.w, self.engine.table, self.w.eyes.view
        table['p0000.jpg'] = at(.4, .4, 'focus')
        table['p0001.jpg'] = at(.5, .5, 'none')
        table['p0002.jpg'] = None
        table['p0003.jpg'] = ValueError('not a picture')
        self.look(0)
        for text in ('沒有找到眼睛，這裡是對焦點', '沒有找到眼睛，這裡是照片中央', '沒有相機 JPEG', '無法讀取'):
            self.idle()
            view.grab()
            self.assertEqual(view.lines[1], text)
            self.key('Right')
        self.idle()
        self.engine.gate.clear()
        self.engine.kept.clear()
        w.eyes.records.clear()
        w.list.setCurrentRow(7)
        self.spin(.03)
        view.grab()
        self.assertEqual(view.lines[1], '尋找眼睛…')
        self.engine.gate.set()
        self.idle()

    def test_a_file_that_is_gone(self):
        w = self.w
        self.instead(w, '_alert', lambda _title, _error: None)                     # (opening it fails as ever)
        self.look(0)
        self.idle()
        (self.photos / 'p0005.jpg').unlink()
        w.list.setCurrentRow(5)
        self.idle()
        w.eyes.view.grab()
        self.assertEqual(w.eyes.view.lines[1], '找不到檔案')
        self.assertIs(w.stage_stack.currentWidget(), w.eyes.view)
        self.key('Left')
        self.idle()
        self.shows(self.middle(), self.point(4), 4)

    def test_the_next_face(self):
        w, view = self.w, self.w.eyes.view
        faces = one_face(.3, .4), one_face(.6, .5), one_face(.75, .6)
        self.engine.table['p0000.jpg'] = at(.3, .4, faces=faces)
        self.look(0)
        self.idle()
        for x, y in ((.6, .5), (.75, .6), (.3, .4)):
            self.key('N')
            self.idle()
            self.shows(self.middle(), (x, y), 0)
        view.grab()
        self.assertFalse(view.face_box.isEmpty())
        self.click(view, view.face_box.center())
        self.idle()
        self.shows(self.middle(), (.6, .5), 0)
        self.key('Right')                                                          # one face: the key does nothing
        self.idle()
        self.key('N')
        self.shows(self.middle(), self.point(1), 1)
        view.grab()
        self.assertTrue(view.face_box.isEmpty())

    def test_dragging_and_the_small_picture_move_what_is_shown(self):
        view = self.w.eyes.view
        self.engine.table['p0000.jpg'] = at(.5, .5)
        self.look(0)
        self.idle()
        middle = QPoint(view.width() // 2, view.height() // 2)
        self.drag(view, middle, middle + QPoint(100, -60))
        self.idle()
        self.shows(self.middle(), (.5 - 100 / 1200, .5 + 60 / 800), 0)
        view.grab()
        self.click(view, view.map_box.topLeft() + QPoint(view.map_box.width() // 4, view.map_box.height() // 4))
        self.idle()
        view.grab()
        self.assertAlmostEqual(view.centre[0], 300, delta=12)
        self.assertAlmostEqual(view.centre[1], 200, delta=12)

    def test_moving_beyond_what_is_there_before_the_whole_picture_was_read(self):
        w, view = self.w, self.w.eyes.view
        big = 6000, 4000
        self.engine.table['p0000.jpg'] = at(.5, .5, size=big)
        w.eyes.rest.setInterval(60000)
        self.look(0)
        self.idle()
        self.assertIsNone(w.eyes.whole)
        view.move_to(1000, 900)
        coarse = self.middle()                                                     # (the small picture, enlarged)
        self.shows(coarse, (1000 / 6000, 900 / 4000), 0, by=4)                     # (made from the file itself)
        self.idle()
        self.shows(self.middle(), (1000 / 6000, 900 / 4000), 0, big)
        crops = [call for call in self.engine.calls if call[0] == 'crop']
        self.assertFalse(any(call[2:4] == big for call in crops))

    def test_the_whole_jpeg_is_read_when_the_user_stays(self):
        w = self.w
        w.eyes.rest.setInterval(20)
        self.look(0)
        self.wait(lambda: w.eyes.whole is not None, 'whole')
        self.assertEqual(w.eyes.whole[2].rect, (0, 0, *SIZE))
        self.idle()
        count = self.engine.names('crop').count('p0000.jpg')
        view = w.eyes.view
        for zoom in (2., 1., .5):
            view.zoom_to(zoom)
            view.move_to(500, 300)
            self.idle()
        self.assertEqual(self.engine.names('crop').count('p0000.jpg'), count)
        self.key('Right')
        self.assertIsNone(w.eyes.whole)
        self.idle()

    def test_a_jpeg_too_large_to_be_held_is_cut_piece_by_piece(self):
        w, view = self.w, self.w.eyes.view
        w.eyes.rest.setInterval(20)
        with patch.object(eye_view, 'WHOLE_MEMORY', 1000):
            self.look(0)
            self.spin(.1)
            self.idle()
            self.assertIsNone(w.eyes.whole)
            view.zoom_to(2.)
            for x in range(200, 1000, 100):
                view.move_to(x, 400)
                self.idle()
                self.shows(self.middle(), (x / 1200, .5), 0)

    def test_three_steps_of_zoom(self):
        w, view = self.w, self.w.eyes.view
        self.engine.table['p0000.jpg'] = at(.5, .5, size=(6000, 4000))
        self.look(0)
        self.idle()
        for keys, zoom in (('Ctrl+=', 2.), ('Ctrl+=', 2.), ('Ctrl+-', 1.), ('Ctrl+-', .5), ('Ctrl+-', .5)):
            self.key(keys)
            self.idle()
            self.assertEqual(view.zoom, zoom)
            self.shows(self.middle(), (.5, .5), 0, (6000, 4000))
            image = view.grab().toImage()
            y = view.height() // 2
            left, right = image.pixelColor(view.width() // 2 - 160, y), image.pixelColor(view.width() // 2 + 160, y)
            across = (right.red() - left.red()) % 256
            self.assertAlmostEqual(across, 320 / zoom / 8, delta=1)
        self.assertEqual(w.eyes.zoom_choice.index(), 0)
        self.key('Right')
        self.assertEqual(view.zoom, .5)                                            # (it stays from photo to photo)
        w.eyes.zoom_choice.group.button(1).click()
        self.assertEqual(view.zoom, 1.)

    def test_the_wheel_zooms_about_the_pointer(self):
        view = self.w.eyes.view
        self.engine.table['p0000.jpg'] = at(.5, .5, size=(6000, 4000))
        self.look(0)
        self.idle()
        spot = QPointF(view.width() / 2 + 200, view.height() / 2 - 100)
        before = view.jpeg_pos(spot)
        for delta in (60, 60):                                                     # (half steps of a fine wheel add up)
            self.app.sendEvent(view, QWheelEvent(spot, QPointF(view.mapToGlobal(spot.toPoint())), QPoint(), QPoint(0, delta),
                                                 Qt.MouseButton.NoButton, NONE, Qt.ScrollPhase.NoScrollPhase, False))
        self.assertEqual(view.zoom, 2.)
        np.testing.assert_allclose(view.jpeg_pos(spot), before, atol=1.5)
        self.idle()

    def test_rating_and_flags_work_and_are_shown(self):
        w, view = self.w, self.w.eyes.view
        self.look(0)
        self.idle()
        before = view.grab().toImage()
        self.key('5')
        self.key('X')
        self.assertEqual((w.current.catalog_mark.rating, w.current.catalog_mark.flag), (5, -1))
        self.assertTrue(w.eyes.single)
        after = view.grab().toImage()
        band = [y for y in range(view.height() - 34, view.height() - 12)]
        self.assertTrue(any(before.pixelColor(x, y) != after.pixelColor(x, y) for y in band for x in range(14, 60, 3)))
        self.settings.setValue('delete/confirm', False)
        self.key('Delete')
        self.assertEqual(w.current.path.name, 'p0001.jpg')
        self.assertTrue(w.eyes.single)
        self.idle()
        self.shows(self.middle(), self.point(1), 1)

    def test_the_place_is_said_with_a_click(self):
        w, view = self.w, self.w.eyes.view
        self.look(0)
        self.settled()
        self.idle()
        x, y = self.point(0)
        middle = QPoint(view.width() // 2, view.height() // 2)
        self.click(view, middle + QPoint(80, 40), modifiers=ALT)
        self.idle()
        place = x + 80 / 1200, y + 40 / 800
        self.shows(self.middle(), place, 0)
        self.assertEqual(self.engine.kept[w.current.path].source, 'user')
        view.grab()
        self.assertEqual(view.lines[1], '你指定的位置')
        self.assertTrue(w.eyes.again_button.isVisible())
        self.assertFalse(w.current.edited or w.pending_saves or w.undo_history)
        # with the button; Esc puts it down first
        w.eyes.place_button.click()
        self.assertTrue(view.setting and '點一下眼睛的位置' in view.lines[1])
        self.key('Esc')
        self.assertTrue(w.eyes.single and not view.setting and not w.eyes.place_button.isChecked())
        w.eyes.place_button.click()
        self.click(view, middle - QPoint(50, 0))
        self.assertFalse(view.setting)
        self.idle()
        self.shows(self.middle(), (place[0] - 50 / 1200, place[1]), 0)
        # another photo and back: it holds
        self.key('Right')
        self.key('Left')
        self.shows(self.middle(), (place[0] - 50 / 1200, place[1]), 0)
        w.eyes.again_button.click()
        self.idle()
        self.shows(self.middle(), (x, y), 0)
        self.assertFalse(w.eyes.again_button.isVisible())
        self.assertEqual(self.engine.kept[w.current.path].source, 'faces')

    def test_the_place_that_was_said_wins_over_a_search_under_way(self):
        w = self.w
        self.engine.gate.clear()
        self.look(0)
        self.spin(.05)
        w.eyes.choose(w.current, (.9, .1))
        self.engine.gate.set()
        self.idle()
        self.assertEqual(w.eyes.records[w.current.path].found.source, 'user')
        self.shows(self.middle(), (.9, .1), 0)
        w.eyes.records.clear()                                                     # (as in the next session)
        w.eyes.chosen.clear()
        w.eyes.leave()
        self.key('Y')
        self.idle()
        self.shows(self.middle(), (.9, .1), 0)

    def test_a_turned_and_mirrored_photo(self):
        w, view, big = self.w, self.w.eyes.view, (6000, 4000)
        self.engine.table['p0002.jpg'] = at(.34, .4, size=big)
        for turn in (Geometry(turns=1), Geometry(turns=3, flip=True), Geometry(flip=True)):
            w.photos[2].geometry = turn
            w.eyes.leave()
            self.look(2)
            self.settled()
            self.idle()
            self.shows(self.middle(), self.point(2), 2, big)
            self.assertEqual(view.size_seen, eye_view.seen_size(big, turn))
            image, (cx, cy) = view.grab().toImage(), (view.width() // 2, view.height() // 2)
            for dx, dy in ((90, 0), (0, 90)):                                      # what lies beside it is turned too
                width, height = view.size_seen
                x, y = eye_view.seen(self.point(2), turn)
                beside = eye_view.camera((x + dx / width, y + dy / height), turn)
                color = image.pixelColor(cx + dx, cy + dy)
                self.shows((color.red(), color.green()), beside, None, big)
            self.click(view, QPoint(cx + 60, cy + 30), modifiers=ALT)              # and the place said there is right
            self.idle()
            self.shows(self.middle(), beside_of(self.point(2), turn, view.size_seen, 60, 30), 2, big)
            w.eyes.search_again(w.current)
            self.idle()

    def test_turning_in_the_view_turns_it(self):
        w, view, big = self.w, self.w.eyes.view, (6000, 4000)
        self.engine.table['p0000.jpg'] = at(.3, .4, size=big)
        self.look(0)
        self.settled()
        self.idle()
        self.key('Ctrl+]')
        self.assertTrue(w.eyes.single)
        self.assertEqual(w.current.geometry.turns, 1)
        self.idle()
        self.assertEqual(view.size_seen, (4000, 6000))
        self.shows(self.middle(), self.point(0), 0, big)
        self.key('Ctrl+Z')
        self.idle()
        self.assertEqual(view.size_seen, big)
        self.shows(self.middle(), self.point(0), 0, big)

    def test_a_tool_leaves_the_view(self):
        w = self.w
        self.look(0)
        self.settled()
        for tool in ('C', 'W', 'E', 'Shift+A'):
            self.assertTrue(w.eyes.single, tool)
            self.key(tool)
            self.assertFalse(w.eyes.single, tool)
            self.assertIs(w.stage_stack.currentWidget(), w.canvas, tool)
            self.settled()
            self.key('Y')
        self.assertFalse(w.crop_page or w.canvas.pick_color)
        knob = w.grade_knobs['exposure']
        self.click(knob.slider, QPoint(5, 5))
        self.assertFalse(w.eyes.single)
        self.key('Y')
        self.assertTrue(w._change_photo('test', grade=replace(w.current.grade, contrast=.1)))
        self.key('J')                                                              # (what is no tool stays in the view)
        self.key('/')
        self.key('/')
        self.key('F')
        self.key('F')
        self.assertTrue(w.eyes.single)

    def test_the_photos_information_is_not_read_while_flipping(self):
        w = self.w
        self.single(0)
        self.key('I')
        self.addCleanup(lambda: w.info_label.isHidden() or w._toggle_info())
        read = []
        self.instead(shortcuts, 'info_text', lambda path, _size=None, _found=None: read.append(path.name) or path.name)
        self.key('Y')
        self.key('Right')
        self.key('I')                                                              # (nothing to show it on)
        self.key('Right')
        self.assertEqual(read, [])
        self.key('Y')
        self.assertEqual(read[-1], 'p0002.jpg')
        self.assertTrue(w.info_label.isVisibleTo(w.canvas))
        self.settled()

    def test_from_the_crop_tool(self):
        w = self.w
        self.single(0)
        self.key('C')
        self.assertIsNotNone(w.canvas.crop_edit)
        self.key('Y')
        self.assertTrue(w.eyes.single)
        self.assertIsNone(w.canvas.crop_edit)
        self.spin(.1)
        self.assertIsNone(w.canvas.crop_edit)
        self.idle()
        self.key('Esc')
        self.assertFalse(w.eyes.single)

    def test_the_menus(self):
        w = self.w
        shown = []

        def record(menu, _position):
            shown.append([action.text() for action in menu.actions() if action.text()])
            for action in menu.actions():
                if action.text() == '眼睛在這裡':
                    action.trigger()
        with patch.object(eye_view, 'exec_localized', record):
            self.single(0)
            canvas = w.canvas
            spot = canvas.photo_rect().topLeft() + QPointF(canvas.photo_rect().width() * .7, canvas.photo_rect().height() * .6)
            self.mouse(canvas, QEvent.Type.MouseButtonPress, spot, RIGHT)          # a drag with the right button is none
            self.mouse(canvas, QEvent.Type.MouseButtonRelease, spot + QPointF(60, 0), RIGHT)
            self.spin(.03)
            self.assertEqual(shown, [])
            self.click(canvas, spot, RIGHT)
            self.spin(.03)
            self.assertIn('眼睛在這裡', shown[0])
            self.idle()
            np.testing.assert_allclose(self.engine.kept[w.current.path].point, (.7, .6), atol=.01)
            self.assertEqual(self.engine.names('find'), [])                        # (said, not searched)
            self.key('Y')
            self.idle()
            self.shows(self.middle(), (.7, .6), 0)
            w.eyes.view_menu((.2, .3), QPoint(0, 0))
            self.idle()
            self.shows(self.middle(), (.2, .3), 0)
        self.assertIn('重新尋找', shown[1])

    def test_a_raw_that_cannot_be_opened_is_looked_at_all_the_same(self):
        w = self.w
        path = w.photos[0].path
        w.unsupported[path] = '這台相機的專用色彩還沒有用實拍檔驗證過。'
        self.look(0)
        self.assertFalse(w.eyes.developed_button.isEnabled())
        self.key('Shift+Y')
        self.assertTrue(w.eyes.single)
        w._show_unsupported(w.current)
        self.assertIs(w.stage_stack.currentWidget(), w.eyes.view)
        self.idle()
        self.shows(self.middle(), self.point(0), 0)

    def test_no_photo_and_the_last_photo(self):
        w = self.w
        self.settings.setValue('delete/confirm', False)
        w.gallery.selectAll()
        for item in w.list.selectedItems()[1:]:
            item.setSelected(True)
        w._delete_photos()
        self.assertEqual(w.photos, [])
        for keys in ('Y', 'N', 'Shift+Y'):
            self.key(keys)
        self.assertFalse(w.eyes.single)
        self.idle()

    def test_deleting_the_only_photo_in_the_view(self):
        w = self.w
        w.rating_filter.setCurrentIndex(0)
        w.list.setCurrentRow(2)
        w._set_photo_mark(rating=5)
        w.rating_filter.setCurrentIndex(w.rating_filter.findData(5))
        self.look(0)
        self.idle()
        self.key('Right')
        self.shows(self.middle(), self.point(2), 2)
        self.settings.setValue('delete/confirm', False)
        self.key('Delete')
        self.assertEqual((w.photos, w.eyes.single), ([], False))
        self.assertEqual(w.stage_stack.currentIndex(), 0)
        self.assertFalse(w.eyes.view_bar.isVisible())
        self.idle()


def beside_of(point, turn, size, dx, dy):
    x, y = eye_view.seen(point, turn)
    return eye_view.camera((x + dx / size[0], y + dy / size[1]), turn)


class Developed(Window):
    """From the eye to the developed photo at 100 %, at the same place."""
    count = 3

    def developed(self):
        w = self.w
        self.settled()
        self.wait(lambda: not w.jobs and not w.detail_timer.isActive() and w.detail_target is None, 'the full size')
        self.spin(.05)
        self.idle()

    def lies(self, place):
        """The canvas is at 100 % and has `place` (of the developed frame) in its middle."""
        canvas = self.w.canvas
        self.assertIs(self.w.stage_stack.currentWidget(), canvas)
        self.assertTrue(canvas.one_to_one)
        self.assertAlmostEqual(canvas.native_scale(), 1., places=3)
        point = canvas.image_point(QPointF(canvas.width() / 2, canvas.height() / 2))
        np.testing.assert_allclose(point, place, atol=1.6 / 800)
        self.shows(self.middle(canvas), place, None, by=2)

    def test_at_the_eye_from_both_views(self):
        w = self.w
        self.single(1)
        self.key('Shift+Y')                                                        # from the photo itself
        self.developed()
        self.lies(self.point(1))
        self.key('Y')
        self.idle()
        self.key('Shift+Y')
        self.assertFalse(w.eyes.single)
        self.lies(self.point(1))
        self.key('Y')
        self.idle()
        w.eyes.view.move_to(700, 500)                                              # the place that is looked at
        w.eyes.developed_button.click()
        self.developed()
        self.lies((700 / 1200, 500 / 800))

    def test_the_frame_that_was_corrected_for_its_lens(self):
        x, y = self.point(0)
        self.engine.there['*'] = at(x + .01, y - .008)
        self.single(0)
        self.key('Y')
        self.idle()
        self.key('Shift+Y')
        self.developed()
        self.lies((x + .01, y - .008))
        self.engine.there['*'] = at(.9, .9)                                        # another face: not followed
        self.key('Y')
        self.idle()
        self.key('Shift+Y')
        self.developed()
        self.lies((x, y))

    def test_before_the_photo_is_opened(self):
        w = self.w
        w.eyes.rest.setInterval(60000)
        w.list.setCurrentRow(2)
        w._set_gallery(False)
        self.key('Y')
        self.key('Left')
        self.idle()
        self.assertIsNone(w.eyes.opened)
        self.key('Shift+Y')
        self.developed()
        self.assertEqual(w.current.path.name, 'p0001.jpg')
        self.lies(self.point(1))
        self.key('Right')                                                          # (the next one is shown as ever)
        self.settled()
        self.assertEqual(w.canvas.zoom, 1.)

    def test_from_the_grid(self):
        self.w.list.setCurrentRow(1)
        self.key('Shift+Y')
        self.assertFalse(self.w.gallery_open)
        self.developed()
        self.lies(self.point(1))

    def test_through_the_crop(self):
        w = self.w
        x, y = self.point(1)
        w.photos[1].crop = x - .1, y - .15, x + .4, y + .3
        self.single(1)
        self.key('Y')
        self.idle()
        self.shows(self.middle(), (x, y), 1)                                       # (the JPEG is shown whole)
        self.key('Shift+Y')
        self.developed()
        self.lies((x, y))

    def test_an_eye_outside_the_crop(self):
        w = self.w
        w.photos[1].crop = .5, .5, .9, .95
        self.single(1)
        self.key('Y')
        self.idle()
        self.key('Shift+Y')
        self.developed()
        self.lies((.7, .725))
        self.assertIn('裁切範圍外', w.status.text())

    def test_turned_mirrored_and_straightened(self):
        w = self.w
        for turn in (Geometry(turns=1), Geometry(turns=2, flip=True), Geometry(angle=4.)):
            w.photos[1].geometry = turn
            w._set_gallery(True)
            self.single(1)
            self.key('Y')
            self.idle()
            self.key('Shift+Y')
            self.developed()
            self.lies(self.point(1))

    def test_a_photo_without_a_jpeg_is_found_in_the_developed_picture(self):
        self.engine.table['p0000.jpg'] = None
        self.engine.there['*'] = at(.6, .45)
        self.single(0)
        self.key('Y')
        self.idle()
        self.key('Shift+Y')
        self.developed()
        self.lies((.6, .45))


class Rest(Window):
    """Languages, closing, many photos, narrow windows."""

    def test_the_language_is_changed_while_the_modes_are_on(self):
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        w = self.w
        self.engine.table['p0000.jpg'] = at(.4, .4, 'focus')
        self.key('Y')
        self.idle()
        w._select_language('en')
        self.assertEqual((w.eyes.only_button.text(), w.eyes.note.text()), ('Eyes Only', 'Camera JPEG 100%'))
        w.list.setCurrentRow(0)
        self.key('D')
        self.key('Y')
        self.idle()
        view = w.eyes.view
        view.grab()
        self.assertEqual(view.lines[1], 'No eyes found. This is the focus point.')
        texts = [item.text() for bar in (w.eyes.view_bar, w.eyes.grid_bar)
                 for kind in (QAbstractButton, QLabel) for item in bar.findChildren(kind)]
        texts += [item.toolTip() for item in w.eyes.view_bar.findChildren(QAbstractButton)] + [view.accessibleName(), *view.lines]
        self.assertEqual([text for text in texts if HAN.search(text)], [])
        w._select_language('zh-Hans')
        self.assertEqual(view.lines[1], '没有找到眼睛，这里是对焦点')
        self.assertTrue(w.eyes.single)
        w._select_language('zh-Hant')
        self.assertEqual(w.eyes.back_button.text(), '回到照片')

    def test_a_photo_that_is_loaded_already_is_not_said_to_be_decoded(self):
        w = self.w
        self.single(0)
        for keys in ('Right', 'Right', 'Left', 'Left'):         # (the photos between are loaded while they are not shown)
            self.key(keys)
        self.idle()
        self.assertIsNotNone(w.current.photo)
        self.assertEqual(w.status.text(), '來源照片已載入')

    def test_nothing_is_cut_off_in_the_smallest_window(self):
        from tone_relay.workspace import WORKSPACE_MODE_STYLE
        from tone_relay.workspace_style import WORKSPACE_STYLE
        from tone_relay.widgets import STYLE
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        self.addCleanup(self.app.setStyleSheet, self.app.styleSheet())
        self.app.setStyleSheet(STYLE + WORKSPACE_STYLE + WORKSPACE_MODE_STYLE)
        w = self.w
        metrics = w.eyes.only_button.fontMetrics()
        if metrics.horizontalAdvance('iiii') == metrics.horizontalAdvance('WWWW'):
            return              # (Qt's offscreen platform on Windows has no fonts, a box for every letter: nothing to measure)
        w.resize(w.minimumSize())
        for language in ('zh-Hant', 'zh-Hans', 'en'):
            w._select_language(language)
            w._set_gallery(True)
            w.eyes.set_only(True)
            self.spin(.05)
            self.assertEqual(w.width(), w.minimumWidth(), language)
            self.assertGreaterEqual(w.eyes.visible_rows()[1], 0)
            bars = [w.eyes.grid_bar]
            self.fits(bars, language)
            w._show_single()
            self.key('Y')
            w.eyes.choose(w.current, (.5, .5))
            self.idle()
            self.assertTrue(w.eyes.single and w.eyes.again_button.isVisible())
            self.fits([w.eyes.view_bar], language)
            self.assertEqual(w.width(), w.minimumWidth(), language)
            w.eyes.search_again(w.current)
            w.eyes.leave()
            self.settled()

    def fits(self, bars, language):
        stage = self.w.stage_stack
        for bar in bars:
            for item in bar.findChildren(QAbstractButton) + bar.findChildren(QLabel):
                if item.isVisible():
                    self.assertGreaterEqual(item.width(), item.sizeHint().width() - 1, (language, item.text()))
                    right = item.mapTo(self.w, QPoint(item.width(), 0)).x()
                    self.assertLessEqual(right, stage.mapTo(self.w, QPoint(stage.width(), 0)).x() + 1, (language, item.text()))

    def test_two_thousand_photos(self):
        w = self.w
        small = (self.photos / 'p0000.jpg').read_bytes()
        many = self.root / 'many'
        many.mkdir()
        for number in range(2000):
            (many / f'q{number:04d}.jpg').write_bytes(small)
        w.browse_folder(many)
        self.wait(lambda: len(w.photos) == 2000, 'folder')
        self.engine.delay = .02
        began = monotonic()
        self.key('Y')
        self.assertLess(monotonic() - began, 1.)
        self.assertLessEqual(len(w.eyes.running), w.eyes.limit)
        for part in (.5, .9, .1):
            bar = w.gallery.verticalScrollBar()
            bar.setValue(int(bar.maximum() * part))
            self.wait(lambda: all(w.eyes.cell(w.photos[row])[0] is not None
                                  for row in range(w.eyes.visible_rows()[0], w.eyes.visible_rows()[1] + 1)), 'in view')
            self.assertLessEqual(len(w.eyes.running), w.eyes.limit)
        self.assertLess(len(w.eyes.records), 400)
        self.key('Y')

    def test_the_tool_search_and_the_menus_have_it(self):
        from tone_relay.tool_search import matching_tools
        w = self.w
        for query in ('眼睛', 'eye', 'cull'):
            self.assertIn('eyes', [tool.key for tool in matching_tools(query)], query)
        self.single(0)
        w._open_tool('eyes')
        self.assertTrue(w.gallery_open and w.eyes.only)
        self.assertEqual(shortcuts.clashes(w), [])
        titles = [title for _, title, _ in shortcuts.listed(w)]
        menus = [action.text() for menu in w.menuBar().findChildren(QMenu) for action in menu.actions()]
        for name in ('eyes', 'next_face', 'eye_developed'):
            self.assertIn(w.key_actions[name].text(), titles)
            self.assertIn(w.key_actions[name].text(), menus)
        self.idle()

    def test_a_store_that_does_not_answer_ends_nothing(self):
        def broken(_folder):
            raise OSError('disk full')
        with patch.object(eyes, 'EyeStore', broken):
            self.key('Y')
            self.idle()
        self.shows(self.cell_pixel(0), self.point(0), 0)


class Scaled(Window):
    """One pixel of the JPEG is one pixel of the screen, whatever the scale of the screen. (Run again in a process of its
    own for each scale.)"""
    count = 3
    big = 3000, 2000

    def setUp(self):
        super().setUp()
        for number, (x, y) in enumerate(((.4, .5), (.5, .4), (.51, .47))):
            self.engine.table[f'p{number:04d}.jpg'] = at(x, y, size=self.big)

    def exact(self, widget, box, zoom=1):
        """The middle of what is painted in `box` (logical) is the picture, pixel by pixel; where it begins."""
        image = widget.grab().toImage()
        dpr = image.devicePixelRatio()
        middle = round(box.center().x() * dpr), round(box.center().y() * dpr)
        row = [image.pixelColor(middle[0] + step, middle[1]).red() for step in range(-40, 40)]
        column = [image.pixelColor(middle[0], middle[1] + step).green() for step in range(-40, 40)]
        for values in (row, column):
            edges = [index for index in range(1, 80) if values[index] != values[index - 1]]
            self.assertGreaterEqual(len(edges), 80 // (8 * zoom) - 1)
            self.assertEqual({b - a for a, b in zip(edges, edges[1:])}, {8 * zoom}, (dpr, values))
        return dpr

    def test_every_pixel_is_one_pixel(self):
        w = self.w
        self.key('Y')
        for index in (0, 2, 1):
            w.eyes.size_choice.group.button(index).click()
            self.idle()
            dpr = self.exact(w.gallery.viewport(), self.cell_box(0))
            self.assertEqual(w.eyes.cell(w.photos[0])[0].image.width(), int(eye_view.SIZES[index][2].width() * dpr))
            self.exact(w.gallery.viewport(), self.cell_box(1))
        if 'QT_SCALE_FACTOR' in os.environ:
            self.assertEqual(dpr, float(os.environ['QT_SCALE_FACTOR']))
        w.list.setCurrentRow(2)
        w._set_gallery(False)
        self.key('Y')
        self.idle()
        view = w.eyes.view
        self.exact(view, view.rect())
        x, y = view.jpeg_pos(QPointF(view.width() / 2, view.height() / 2))
        np.testing.assert_allclose((x, y), (.51 * 3000, .47 * 2000), atol=1)
        self.spin(.5)
        self.idle()
        self.assertIsNotNone(w.eyes.whole)                                         # and from the whole picture alike
        self.exact(view, view.rect())
        # (Not to the last digit: the row under the view gets its final height, 1 to 3 px, after it was shown for the first time.)
        np.testing.assert_allclose(view.jpeg_pos(QPointF(view.width() / 2, view.height() / 2)), (x, y), atol=2)


class Scales(unittest.TestCase):
    def test_on_screens_of_other_scales(self):
        for scale in ('2', '1.5', '1.25'):
            run = subprocess.run([sys.executable, '-m', 'unittest', f'{Scaled.__module__}.Scaled'],
                                 cwd=Path(__file__).parent, capture_output=True, text=True, timeout=300,
                                 env={**os.environ, 'QT_SCALE_FACTOR': scale,
                                      'PYTHONPATH': os.pathsep.join((str(Path(__file__).parents[1]), str(Path(__file__).parent)))})
            self.assertEqual(run.returncode, 0, (scale, run.stderr[-2000:]))
            self.assertRegex(run.stderr, r'Ran 1 test')


class Closing(Window):
    def test_closing_while_eyes_are_looked_for(self):
        w = self.w
        self.engine.gate.clear()
        self.key('Y')
        self.spin(.05)
        self.assertTrue(w.eyes.running)
        began = monotonic()
        w.close()
        self.wait(lambda: w.closed, 'closed', 10)
        self.assertLess(monotonic() - began, 3)
        self.assertEqual(w.eyes.records, {})


if __name__ == '__main__':
    unittest.main()
