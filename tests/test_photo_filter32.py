"""3.2: filter and order by how photos were taken (`photo_facts`, `photo_filter`).

Orders 4-4: "依相機、鏡頭、ISO、焦段、日期、檔名、評分 ... 在背景讀取並存起來，2500 張的資料夾不可卡住". What was decided beside that, and what
these tests hold: the list does not move while photos are still being read; photos whose file says nothing are at the end and
have an entry of their own; versions of a photo stay beside it; the order is remembered, the filter does not go along to
another folder.
"""
from datetime import datetime
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import capture_info, photo_facts, photo_filter  # noqa: E402
from tone_relay.edit_state import CatalogMark, file_signature  # noqa: E402
from tone_relay.photo_facts import FIXED, Facts, FactStore  # noqa: E402
from tone_relay.photo_filter import UNKNOWN, Wanted, choices, interval, ordered  # noqa: E402

XT5, A7 = ('FUJIFILM', 'X-T5'), ('SONY', 'ILCE-7RM5')
PRIME, ZOOM, SONY = 'XF35mmF1.4 R', 'XF16-55mmF2.8 R LM WR', 'FE 50mm F1.2 GM'
# name: (camera, lens, ISO, focal length, when); None: a file that says nothing.
SET = {'a': (XT5, PRIME, 800, 35, '2026:12:21 10:00:00'), 'b': (A7, SONY, 100, 50, '2026:12:20 09:00:00'), 'c': None,
       'd': (XT5, ZOOM, 6400, 16, '2026:12:21 08:00:00'), 'e': (XT5, ZOOM, 800, 55, '2026:12:22 12:00:00'),
       'f': (A7, SONY, 3200, 50, '2026:12:21 09:00:00')}


def write(folder, name, data, turn=0):
    y, x = np.mgrid[0:200, 0:300]
    pixels = np.stack([x / 300 * 200 + 30, y / 200 * 180 + 40, (x + y + 60 * turn) % 160 + 60], -1).astype(np.uint8)
    exif = Image.Exif()
    if data is not None:
        (exif[271], exif[272]), lens, iso, focal, taken = data
        detail = exif.get_ifd(0x8769)
        detail[42036], detail[34855], detail[37386], detail[36867] = lens, iso, float(focal), taken
    path = Path(folder) / f'{name}.jpg'
    Image.fromarray(pixels).save(path, quality=85, exif=exif)
    return path


class Order(unittest.TestCase):
    PATHS = tuple(Path(f'/x/{name}.jpg') for name in 'abcdef')

    def names(self, values, down=False, paths=None):
        return ''.join(path.stem[0] for path in ordered(paths or self.PATHS, lambda path: values.get(path.stem), down))

    def test_the_unknown_are_at_the_end_both_ways(self):
        values = {'a': 3, 'b': 1, 'd': 2, 'f': 5}
        self.assertEqual(self.names(values), 'bdafce')
        self.assertEqual(self.names(values, True), 'fadbce')

    def test_equal_ones_stay_by_name_both_ways(self):
        values = dict.fromkeys('abcdef', 1) | {'d': 0}
        self.assertEqual(self.names(values, paths=self.PATHS[::-1]), 'dabcef')
        self.assertEqual(self.names(values, True, self.PATHS[::-1]), 'abcefd')

    def test_words_are_compared_without_regard_to_capitals(self):
        self.assertEqual(self.names({'a': 'xf35', 'b': 'EF 50', 'c': 'XF23', 'd': 'ef 35', 'e': 'Z', 'f': 'a'}), 'fdbcae')

    def test_versions_follow_their_photo(self):
        """Virtual copies (4-2): by the photo's own value, in the order of their numbers, wherever that is."""
        photo = {f'{name}{n}': name for name in 'abc' for n in (1, 2)}
        paths = [Path(f'/x/{name}.jpg') for name in ('b2', 'a', 'c1', 'b', 'a1', 'c', 'b1')]
        with patch.object(photo_filter, 'file_of', lambda path: Path(f'/x/{photo.get(path.stem, path.stem)}.jpg')), \
                patch.object(photo_filter, 'number_of', lambda path: int(path.stem[1:] or 0)):
            stars = {'a': 2, 'a1': 5, 'b': 4, 'b1': 0, 'b2': 5, 'c': 1, 'c1': 3}
            by = lambda down, paths=paths: [path.stem for path in ordered(paths, lambda path: stars[path.stem], down)]  # noqa: E731
            self.assertEqual(by(True), ['b', 'b1', 'b2', 'a', 'a1', 'c', 'c1'])
            self.assertEqual(by(False), ['c', 'c1', 'a', 'a1', 'b', 'b1', 'b2'])
            # (the photo itself filtered out: the first of its versions stands for it)
            self.assertEqual(by(True, [path for path in paths if path.stem != 'c']), ['b', 'b1', 'b2', 'c1', 'a', 'a1'])


class Filter(unittest.TestCase):
    FACTS = Facts('FUJIFILM X-T5', PRIME, 800, 35., '2026-12-21T10:00:00.000000')

    def test_each_of_them(self):
        fits = lambda **wanted: Wanted(**wanted).passes(self.FACTS)                     # noqa: E731
        self.assertTrue(fits())
        self.assertTrue(fits(camera='FUJIFILM X-T5', lens=PRIME, iso=(400, 800), focal=(35., 35.), day=('2026-12-21', None)))
        for wrong in (dict(camera='SONY ILCE-7RM5'), dict(lens=ZOOM), dict(iso=(1600, None)), dict(iso=(None, 400)),
                      dict(focal=(50., None)), dict(day=(None, '2026-12-20')), dict(camera=UNKNOWN), dict(iso=UNKNOWN)):
            self.assertFalse(fits(**wrong), wrong)

    def test_what_the_file_does_not_say(self):
        nothing = Facts()
        for name in ('camera', 'lens', 'iso', 'focal', 'day'):
            self.assertTrue(Wanted(**{name: UNKNOWN}).passes(nothing), name)
        self.assertFalse(Wanted(iso=(None, 800)).passes(nothing))
        self.assertFalse(Wanted(camera='FUJIFILM X-T5').passes(nothing))

    def test_an_interval_in_any_order(self):
        self.assertEqual((interval(None, None), interval(800, 100), interval(None, 5), interval(5, None)),
                         (None, (100, 800), (None, 5), (5, None)))

    def test_what_there_is_to_choose_from(self):
        found = choices([self.FACTS, self.FACTS._replace(iso=100, focal=35.02), Facts()])
        self.assertEqual(found['iso'], ([(100, 1), (800, 1)], 1))
        self.assertEqual(found['focal'], ([(35., 2)], 1))
        self.assertEqual(found['day'], ([('2026-12-21', 2)], 1))
        self.assertEqual(found['camera'], ([('FUJIFILM X-T5', 2)], 1))


class Store(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.path = self.folder / '照片.jpg'
        self.facts = {self.path: Facts('X', None, 100, 35.5, '2026-12-21T10:00:00.250000')}
        self.signatures = {self.path: (1000, 5_000_000_000)}

    def test_kept_between_sessions(self):
        FactStore(self.folder / 'facts').keep(self.facts, self.signatures)
        self.assertEqual(FactStore(self.folder / 'facts').recall(self.signatures), self.facts)
        self.assertEqual(FactStore(self.folder / 'facts').recall({self.path: (1001, 5_000_000_000)}), {})      # another file now
        self.assertEqual(FactStore(self.folder / 'facts').recall({}), {})

    def test_a_better_reader_reads_again(self):
        FactStore(self.folder).keep(self.facts, self.signatures)
        with patch.object(photo_facts, 'READER', photo_facts.READER + 1):
            store = FactStore(self.folder)
            self.assertEqual(store.recall(self.signatures), {})
            store.keep(self.facts, self.signatures)
            self.assertEqual(store.recall(self.signatures), self.facts)

    def test_damaged_another_table_locked_and_no_folder(self):
        store = FactStore(self.folder)
        store.file.write_bytes(b'no database at all' * 500)
        self.assertEqual(store.recall(self.signatures), {})
        store.keep(self.facts, self.signatures)
        self.assertEqual(store.recall(self.signatures), self.facts)
        self.assertTrue(store.file.with_suffix('.damaged').is_file())
        other = FactStore(self.folder / 'other')
        other.file.parent.mkdir()
        db = sqlite3.connect(other.file)
        db.execute('CREATE TABLE facts (path TEXT)')
        db.commit()
        db.close()
        other.keep(self.facts, self.signatures)
        self.assertEqual(other.recall(self.signatures), self.facts)
        with patch.object(FactStore, 'WAIT', .05):
            db = sqlite3.connect(store.file, isolation_level=None)
            db.execute('BEGIN EXCLUSIVE')
            self.assertEqual(store.recall(self.signatures), {})     # held by another program: read again, nothing is lost
            store.keep(self.facts, self.signatures)
            db.execute('ROLLBACK')
            db.close()
        self.assertEqual(store.recall(self.signatures), self.facts)
        blocked = FactStore(self.path)                              # a file where the folder should be
        self.path.write_bytes(b'x')
        blocked.keep(self.facts, self.signatures)
        self.assertEqual(blocked.recall(self.signatures), {})

    def test_many_at_once(self):
        paths = [self.folder / f'{n}.jpg' for n in range(1700)]
        store, signatures = FactStore(self.folder), {path: (n, n) for n, path in enumerate(paths)}
        store.keep({path: Facts(iso=n) for n, path in enumerate(paths)}, signatures)
        self.assertEqual(len(store.recall(signatures)), 1700)

    def test_reading(self):
        path = write(self.folder, 'a', SET['a'])
        self.assertEqual(photo_facts.read(path), Facts('FUJIFILM X-T5', PRIME, 800, 35., '2026-12-21T10:00:00.000000'))
        self.assertEqual(photo_facts.read(path).day, '2026-12-21')
        self.assertEqual(photo_facts.read(self.folder / 'gone.jpg'), Facts())
        compact = capture_info.CaptureInfo('FUJIFILM', 'X100VI', None, True, 200, 23., 2., .01, 0., datetime(2026, 12, 1))
        with patch.object(capture_info, 'read', lambda _: compact):
            self.assertEqual(photo_facts.read(path).lens, FIXED)        # its lens is part of it: no gap


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        import tone_relay.desktop as desktop
        cls.desktop = desktop

    def wait(self, predicate, message, seconds=60):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.003)
        self.fail(message)

    def spin(self, seconds=.1):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            sleep(.003)

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name).resolve() / 'data'
        self.photos, self.others = Path(folder.name).resolve() / 'photos', Path(folder.name).resolve() / 'others'
        for place in (self.data, self.photos, self.others):
            place.mkdir()
        for turn, (name, data) in enumerate(SET.items()):
            write(self.photos, name, data, turn)
        for name in ('p', 'q'):
            write(self.others, name, (('Canon', 'Canon EOS R5'), 'RF85mm F1.2 L USM', 200, 85, '2026:11:02 10:00:00'))
        self.reads = []
        self.held = Event()                         # set: reading goes on
        self.held.set()
        read = photo_facts.read

        def counted(path):
            self.held.wait(30)
            self.reads.append(path.stem)
            return read(path)
        reading = patch.object(photo_filter, 'read', counted)
        reading.start()
        self.addCleanup(reading.stop)
        self.w = self.start()

    def start(self):
        settings = QSettings(str(self.data / 'p.ini'), QSettings.Format.IniFormat)
        settings.setValue('beside/on', False)
        w = self.desktop.MainWindow(settings=settings, data_dir=str(self.data))
        w.background_looks = False
        w._alert = lambda title, error: self.fail(f'{title}: {error}')
        w.show()
        self.addCleanup(self.close, w)
        return w

    def close(self, w):
        self.held.set()
        if w.closed:
            return
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.pending_marks and not w.save_jobs, 'saved')
        w.close()
        self.wait(lambda: w.closed, 'closed')
        w.deleteLater()

    def open(self, folder=None, count=6, w=None):
        w, folder = w or self.w, folder or self.photos
        w.browse_folder(folder)
        self.wait(lambda: w.folder == folder and len(w.display_paths) == count, 'folder opened')

    def names(self, w=None):
        return ''.join(shot.path.stem for shot in (w or self.w).photos)

    def quiet(self):
        w = self.w
        self.wait(lambda: w.facts_job is None and w.facts_wish is None and not w.sort_waits, 'read')

    def test_the_orders(self):
        w = self.w
        self.open()
        self.assertEqual(self.names(), 'abcdef')
        for key, up, down in (('taken', 'bdfaec', 'eafdbc'), ('iso', 'baefdc', 'dfaebc'), ('focal', 'dabfec', 'ebfadc'),
                              ('camera', 'adebfc', 'bfadec'), ('lens', 'bfdeac', 'adebfc'), ('name', 'abcdef', 'fedcba')):
            for way, expected in ((False, up), (True, down)):
                w._sort_chosen(key, way)
                self.quiet()
                self.assertEqual(self.names(), expected, (key, way))
        for name, stars in zip('abcdef', (0, 5, 3, 0, 5, 1)):
            w.photo_index[self.photos / f'{name}.jpg'].catalog_mark = CatalogMark(rating=stars)
        w._sort_chosen('rating')                    # the best first, unless asked otherwise
        self.assertTrue(w.sort_down)
        self.assertEqual(self.names(), 'becfad')

    def test_the_filters(self):
        w = self.w
        self.open()
        for wanted, expected in ((Wanted(camera='FUJIFILM X-T5'), 'ade'), (Wanted(lens=SONY), 'bf'), (Wanted(iso=(800, 3200)), 'aef'),
                                 (Wanted(focal=(50., None)), 'bef'), (Wanted(day=('2026-12-21', '2026-12-21')), 'adf'),
                                 (Wanted(camera='FUJIFILM X-T5', iso=(None, 800)), 'ae'), (Wanted(camera=UNKNOWN), 'c'),
                                 (Wanted(), 'abcdef')):
            w._facts_want(wanted)
            self.quiet()
            self.assertEqual(self.names(), expected, wanted)
            self.assertEqual(w.facts_clear.isHidden(), not wanted.count)

    def test_with_the_filters_that_were_there(self):
        w = self.w
        self.open()
        w._facts_want(Wanted(camera='FUJIFILM X-T5'))
        self.quiet()
        w.list.setCurrentRow(1)
        self.wait(lambda: w.current is w.photos[1], 'd shown')
        w._set_photo_mark(rating=4)
        w.rating_filter.setCurrentIndex(w.rating_filter.findData(3))
        self.assertEqual(self.names(), 'd')
        w._facts_want(Wanted())
        self.assertEqual(self.names(), 'd')         # the stars still count
        w.rating_filter.setCurrentIndex(0)
        self.assertEqual(self.names(), 'abcdef')
        # A rating that takes a photo out of the list does not turn the rest over (order by rating).
        w._sort_chosen('rating')
        self.assertEqual(self.names(), 'dabcef')
        w.list.setCurrentRow(3)
        w._set_photo_mark(rating=5)
        self.assertEqual(self.names(), 'dabcef')
        w._sort_chosen('rating')                    # chosen again: put in order again
        self.assertEqual(self.names(), 'cdabef')

    def test_nothing_moves_while_photos_are_read(self):
        w = self.w
        self.held.clear()
        self.open()
        w._sort_chosen('taken')
        w._facts_want(Wanted(camera='FUJIFILM X-T5'))
        self.spin(.3)
        self.assertEqual(self.names(), 'abcdef')
        self.assertIn('讀取', w.facts_button.text())
        self.assertIn('讀取', w.sort_button.text())
        moves = []
        shown = w._display_photos
        w._display_photos = lambda *args, **options: (moves.append(1), shown(*args, **options))[1]
        self.held.set()
        self.quiet()
        self.assertEqual(self.names(), 'dae')
        self.assertEqual(len(moves), 1)             # once, and not photo by photo
        self.assertIn('更多篩選 · 1', w.facts_button.text())

    def test_the_photo_on_screen_and_the_selection_stay(self):
        w = self.w
        self.open()
        w.list.setCurrentRow(3)
        for row in (0, 5):
            w.list.item(row).setSelected(True)
        shot = w.current
        w._sort_chosen('taken')
        self.quiet()
        self.assertIs(w.current, shot)
        self.assertEqual([each.path.stem for each in w._selected_photos()], ['d', 'f', 'a'])
        w.list.selectAll()
        with patch.object(photo_filter, 'len', lambda rows: 1000 if isinstance(rows, set) else len(rows), create=True):
            w._facts_want(Wanted(camera='SONY ILCE-7RM5'))      # (as with a great many of them)
        self.assertEqual([each.path.stem for each in w._selected_photos()], ['b', 'f'])

    def test_the_order_is_remembered_and_the_data_are_kept(self):
        w = self.w
        self.open()
        w._sort_chosen('iso')
        self.quiet()
        self.assertEqual(sorted(self.reads), list('abcdef'))
        w.settings.sync()
        self.close(w)
        self.reads.clear()
        self.w = w = self.start()
        orders = []
        shown = w._display_photos
        w._display_photos = lambda paths, *args, **options: (shown(paths, *args, **options), orders.append(self.names(w)))
        self.open(w=w)
        self.assertEqual(orders, ['baefdc'])        # it comes up in its order: nothing turns over
        self.assertEqual(self.reads, [])
        # A photo that was changed meanwhile is read again.
        write(self.photos, 'c', SET['b'], 4)
        self.assertNotEqual(w.facts[self.photos / 'c.jpg'][0], file_signature(self.photos / 'c.jpg'))
        self.open(self.others, 2)
        self.open()
        self.quiet()
        self.assertEqual(self.names(), 'bcaefd')

    def test_a_remembered_order_does_not_turn_the_list_over_under_the_hands(self):
        w = self.w
        w.settings.setValue(photo_filter.SORT_KEY, 'taken')
        w.sort_by = 'taken'
        self.held.clear()
        with patch.object(photo_filter, 'AHEAD', -1.):
            self.open()
        self.spin(.1)
        self.assertEqual(self.names(), 'abcdef')
        w.list.setCurrentRow(2)                     # he has begun to work
        self.held.set()
        self.wait(lambda: w.sort_waits == 'offered', 'offered')
        self.assertEqual(self.names(), 'abcdef')
        self.assertIn('套用', w.sort_button.text())
        w.sort_button.click()
        self.assertEqual(self.names(), 'bdfaec')
        self.assertEqual(w.sort_waits, '')

    def test_another_folder(self):
        """The filter would hide all of it: it is taken back and said so. The order goes along."""
        w = self.w
        self.open()
        w._sort_chosen('taken', True)
        w._facts_want(Wanted(camera='FUJIFILM X-T5'))
        self.quiet()
        self.open(self.others, 2)
        self.quiet()
        self.assertEqual(self.names(), 'pq')
        self.assertEqual(w.facts_wanted, Wanted())
        self.wait(lambda: '已取消上一個資料夾的拍攝資料篩選' in w.status.text(), 'said')
        self.assertEqual((w.sort_by, w.sort_down), ('taken', True))

    def test_leaving_a_folder_stops_the_reading(self):
        w = self.w
        self.held.clear()
        self.open()
        w._sort_chosen('taken')
        self.spin(.1)
        self.open(self.others, 2)
        self.assertTrue(w.facts_job[1].is_set())
        self.held.set()
        self.quiet()
        self.assertEqual(self.names(), 'pq')
        self.assertLess(len(set(self.reads) & set('abcdef')), 6)

    def test_added_photos_keep_the_order_they_came_in(self):
        w = self.w
        paths = [self.photos / f'{name}.jpg' for name in 'eadb']
        w.add_files([str(path) for path in paths])
        self.wait(lambda: len(w.photos) == 4, 'added')
        self.assertEqual(self.names(), 'eadb')
        w._sync_sort_menu()
        self.assertTrue(w.sort_actions[photo_filter.AS_ADDED].isVisible())
        w._sort_chosen('name')
        self.assertEqual(self.names(), 'abde')
        w._sort_chosen(photo_filter.AS_ADDED)
        self.assertEqual(self.names(), 'eadb')

    def test_a_folder_is_read_in_the_end_although_nobody_asked(self):
        with patch.object(photo_filter, 'QUIET', 30):
            self.open()
            self.wait(lambda: len(self.reads) == 6, 'read')
        self.assertEqual(self.names(), 'abcdef')

    def test_the_panel(self):
        w = self.w
        self.open()
        w._facts_open()
        self.wait(lambda: w.facts_job is None, 'read')
        panel = w.facts_panel
        entries = lambda key: [panel.boxes[key].itemText(i) for i in range(panel.boxes[key].count())]      # noqa: E731
        self.assertEqual(entries(('camera', 0)), ['所有相機', 'FUJIFILM X-T5  (3)', 'SONY ILCE-7RM5  (2)', '沒有資料  (1)'])
        self.assertEqual(entries(('iso', 1))[:3], ['不限', 'ISO 100  (1)', 'ISO 800  (2)'])
        self.assertEqual(entries(('focal', 0))[1], '16 mm  (1)')

        def pick(key, text):
            box = panel.boxes[key]
            index = next(i for i in range(box.count()) if box.itemText(i).startswith(text))
            box.setCurrentIndex(index)
            box.activated.emit(index)
        pick(('iso', 0), 'ISO 3200')
        self.assertEqual((w.facts_wanted.iso, self.names()), ((3200, None), 'df'))
        pick(('iso', 1), 'ISO 800')                 # from 3200 to 800: put the right way round
        self.assertEqual((w.facts_wanted.iso, self.names()), ((800, 3200), 'aef'))
        pick(('camera', 0), 'SONY')
        self.assertEqual(self.names(), 'f')
        self.assertIn('符合 1 張，共 6 張', panel.note.text())
        pick(('iso', 0), '沒有資料')
        self.assertEqual((w.facts_wanted.iso, self.names()), (UNKNOWN, ''))
        self.assertFalse(panel.boxes['iso', 1].isEnabled())
        self.assertTrue(w.catalog_bar.isVisibleTo(w))       # (or nothing would bring the photos back)
        w.facts_clear.click()
        self.assertEqual(self.names(), 'abcdef')
        self.assertEqual(panel.boxes['camera', 0].currentIndex(), 0)
        panel.hide()

    def test_the_sign_is_seen_in_the_single_view(self):
        w = self.w
        self.open()
        w._set_gallery(False)
        self.assertFalse(w.catalog_bar.isVisibleTo(w))      # as before, without the filter bar
        w._facts_want(Wanted(camera='FUJIFILM X-T5'))
        self.quiet()
        w._sync_workspace()
        self.assertTrue(w.catalog_bar.isVisibleTo(w))
        self.assertTrue(w.facts_clear.isVisibleTo(w))

    def test_the_smallest_window_in_three_languages(self):
        w = self.w
        long = self.others / ('a folder with a long name ' * 4).strip()
        long.mkdir()
        for name, data in SET.items():
            write(long, name, data)
        self.open(long)
        w._sort_chosen('focal')
        w._facts_want(Wanted(camera='FUJIFILM X-T5', iso=(400, None)))
        self.quiet()
        self.addCleanup(w._select_language, 'zh-Hant')
        for language in ('zh-Hant', 'zh-Hans', 'en'):
            w._select_language(language)
            for eyes in (False, True):
                w.eyes.set_only(eyes)
                w.resize(1030, 670)
                self.spin(.05)
                self.assertEqual((w.width(), w.height()), (1030, 670), (language, eyes))
                bar = w.catalog_bar
                for control in (w.sort_button, w.facts_button, w.facts_clear, w.eyes.only_button):
                    right = control.mapTo(bar, control.rect().topRight()).x()
                    self.assertLessEqual(right, bar.width(), (language, eyes, control.text()))
                    self.assertGreaterEqual(control.width(), control.minimumSizeHint().width() if control is not w.facts_clear else 20)
            w.eyes.set_only(False)
            if language == 'en':
                self.assertEqual((w.sort_button.text(), w.facts_button.text()), ('Focal Length ↑', 'Filters · 2'))

    def test_every_text_in_three_languages(self):
        import json
        import re
        catalog = json.loads(Path(photo_filter.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))
        source = Path(photo_filter.__file__).read_text(encoding='utf-8')
        texts = {text for text in re.findall(r"'([^'\n{}]*[\u4e00-\u9fff][^'\n{}]*)'", source) if text not in ('只看眼睛',)}
        self.assertGreater(len(texts), 25)
        for text in texts | {'讀取 {share}', '套用：{title}', '正在讀取照片的拍攝資料：{done} / {total}', '符合 {count} 張，共 {total} 張',
                             '共 {count} 張照片 · 已取消上一個資料夾的拍攝資料篩選'}:
            for language in ('en', 'zh-Hans'):
                self.assertIn(text, catalog[language])


if __name__ == '__main__':
    unittest.main()
