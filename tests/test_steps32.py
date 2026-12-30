"""3.2 (4-5): the list of the edit steps. A click goes to a step as one move, and ends exactly where as many single undos or redos
end: settings and marks of all photos, what is stored, which copies are there.

`one_by_one` is the text of `MainWindow._step_history` of 3.1.0, but for its message and its first lines, which say when nothing
is to be undone: the reference is not made of the code that is tested."""
from contextlib import closing
from dataclasses import fields, replace
import os
from pathlib import Path
import random
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QSettings, QThreadPool, Qt  # noqa: E402
from PySide6.QtGui import QHelpEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tone_relay import history_panel, history_steps, moved_photos  # noqa: E402
from tone_relay.color import Match  # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings  # noqa: E402
from tone_relay.photo_copies import number_of  # noqa: E402

STAMP = 1_700_000_000 * 10**9


def one_by_one(self, *, forward):
    source = self.redo_history if forward else self.undo_history
    target = self.undo_history if forward else self.redo_history
    entry = source.pop()
    target.append(entry)
    for change in entry.changes:
        settings = change.after if forward else change.before
        if settings.keys() & {'match', 'reference_epoch', 'match_mode', 'fitted_mode', 'match_regions'}:
            self._invalidate_match(change.shot)
        for name, value in settings.items():
            setattr(change.shot, name, value)
    marked = [change.shot for change in entry.changes if 'catalog_mark' in change.after]
    edited = [change.shot for change in entry.changes if change.after.keys() - {'catalog_mark'}]
    self._mark_saved(edited)
    self._reload_changed_development(entry.changes)
    if marked:                              # (a rating, a flag or a tag)
        self._marks_changed(marked)
    shown = next((change.shot for change in entry.changes if change.shot.entry.listWidget() is self.list), None)
    seen = (self.current, *self._selected_photos())     # (a paste onto several: they stay selected)
    if shown is not None and not any(change.shot is shot for change in entry.changes for shot in seen):
        self.list.setCurrentItem(shown.entry)
    self._sync()
    if self.current is not None and edited:
        if self.current.portrait.in_use:
            self._request_detection()
        self._queue_preview(1)
        if forward and any(change.shot is self.current and 'match_regions' in change.after for change in entry.changes):
            self._fit_parts(entry)
    self._moved_stepped(entry, forward)
    self._copies_stepped((entry,))          # (3.2)


def fits(test, button):
    """What a button of the narrow column shows is inside it; what is left out is in the tip. (A host without fonts draws boxes twice
    as wide as letters.)"""
    shown, room = button.shown_text(), button.width()
    test.assertLessEqual(button.fontMetrics().horizontalAdvance(shown), room)
    if shown != button.text():
        test.assertTrue(shown.endswith('…') and button.text().startswith(shown[:-1]), shown)
        tips = []
        with patch.object(history_panel.QToolTip, 'showText', lambda _place, text, _widget: tips.append(text)):
            QApplication.sendEvent(button, QHelpEvent(QEvent.Type.ToolTip, QPoint(3, 3), button.mapToGlobal(QPoint(3, 3))))
        test.assertTrue(tips and tips[0].startswith(button.text()), tips)


class Way(unittest.TestCase):
    def test_which_steps_lie_between(self):
        a, b, c, d, e = (object() for _ in range(5))
        undone, redone = [a, b, c], [e, d]          # (d comes next)
        self.assertEqual(history_steps.way(undone, redone, c), (False, ()))
        self.assertEqual(history_steps.way(undone, redone, a), (False, (c, b)))
        self.assertEqual(history_steps.way(undone, redone, None), (False, (c, b, a)))
        self.assertEqual(history_steps.way(undone, redone, d), (True, (d,)))
        self.assertEqual(history_steps.way(undone, redone, e), (True, (d, e)))
        self.assertIsNone(history_steps.way(undone, redone, object()))
        self.assertEqual(history_steps.way([], [], None), (False, ()))


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        import tone_relay.desktop as desktop
        self.desktop = desktop
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = folder.name
        self.photos = self.folder / 'photos'
        self.photos.mkdir()
        self.moved = []
        cls = desktop.MainWindow
        self.enterContext(patch.object(cls, '_alert', lambda w, title, error: self.fail(f'{title}: {error}')))
        self.enterContext(patch.object(cls, '_tell_copies', lambda w: None))
        self.enterContext(patch.object(cls, '_ask_moved', lambda w, found, doubt: (self.moved.append(found), True)[1]))
        self.enterContext(patch.object(moved_photos, 'PRINTS_AFTER', 30))
        for index in range(4):
            pixels = np.random.default_rng(index).integers(60, 150, (48, 64, 3), np.uint8)
            Image.fromarray(pixels).save(self.photos / f'{"abcd"[index]}.tif')
            os.utime(self.photos / f'{"abcd"[index]}.tif', ns=(STAMP, STAMP))

    def wait(self, predicate, message, seconds=90):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.002)
        self.fail(message)

    def window(self, beside=False):
        settings = QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat)
        settings.setValue('xmp/auto', beside)
        w = self.desktop.MainWindow(settings=settings, data_dir=str(self.folder / 'data'))
        w.background_looks = False
        self.addCleanup(self.let_go, w)
        w.show()
        w.browse_folder(self.photos)
        self.wait(lambda: len(w.photos) >= 4, 'folder')
        self.settled(w)
        return w

    def let_go(self, w):
        """(A hidden window keeps its 33 MB, and a hundred tests have the machine out of memory.)"""
        self.close(w)
        # (A worker that has just said its result still needs the interpreter for a moment. The window's destructor waits for it and does
        # not give the interpreter away: they would wait for each other for ever.)
        for pool in w.findChildren(QThreadPool):
            self.wait(lambda: pool.waitForDone(50), 'workers')
        w.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def close(self, w):
        if w.isVisible():
            w.close()
            self.wait(lambda: not w.isVisible(), 'closed')

    def settled(self, w):
        quiet = lambda: not (w.jobs or w.preview_running or w.pending_saves or w.pending_marks or w.sidecar_waiting    # noqa: E731
                             or w.sidecar_busy or w.save_timer.isActive() or w.preview_timer.isActive() or w.loading
                             or w.prints_waiting or w.steps_timer.isActive())
        self.wait(quiet, 'settled')
        self.wait(quiet, 'settled')

    def stored(self, w):
        """What the catalog has of all photos now, but for the times."""
        w._save_catalog()
        w.save_timer.stop()
        self.wait(lambda: not w.save_jobs and not w.pending_saves and not w.pending_marks, 'stored')
        with closing(sqlite3.connect(self.folder / 'data' / 'photo-edits.sqlite3')) as db:
            return {name: db.execute(query).fetchall() for name, query in {
                'edits': 'SELECT path, state FROM edits ORDER BY path',
                'marks': 'SELECT path, rating, tag FROM photo_marks ORDER BY path',
                'flags': 'SELECT path, flag FROM photo_flags ORDER BY path',
                'copies': 'SELECT path, number, state, rating, tag, flag, deleted > 0 FROM photo_copies ORDER BY path, number',
                'moved': 'SELECT path, became FROM moved_photos ORDER BY path',
                'prints': 'SELECT path, print FROM photo_prints ORDER BY path',
                'left': 'SELECT print, path, number, state, rating, tag, flag, became FROM left_records ORDER BY print, path, number',
                'snapshots': 'SELECT path, number, made, name, state, deleted > 0, print, became FROM photo_snapshots ORDER BY 1, 2, 3, 7',
            }.items()}

    NAMES = (*(item.name for item in fields(EditSettings)), 'reference_epoch', 'catalog_mark', 'gone', 'settings_ready', 'edited')

    def state(self, w):
        return ({path: {name: getattr(shot, name) for name in self.NAMES} for path, shot in w.photo_index.items()},
                [shot.path for shot in w.photos], list(map(id, w.undo_history)), list(map(id, w.redo_history)))

    def same(self, first, second, about):
        """Settings are compared as the history does: a match by what it is, not by its numbers."""
        for path in first[0].keys() | second[0].keys():
            for name in self.NAMES:
                one, two = first[0][path][name], second[0][path][name]
                self.assertTrue(one is two or name != 'match' and one == two, (about, path.name, number_of(path), name, one, two))
        self.assertEqual(first[1:], second[1:], about)

    def put_back(self, w, state):
        """Everything as it was at `state`, for the other way to begin at."""
        for path, values in state[0].items():
            for name, value in values.items():
                setattr(w.photo_index[path], name, value)
        entries = {id(entry): entry for entry in (*w.undo_history, *w.redo_history)}
        w.undo_history.clear()
        w.undo_history.extend(entries[one] for one in state[2])
        w.redo_history[:] = [entries[one] for one in state[3]]
        w._mark_saved(list(w.photo_index.values()))
        w._marks_changed(list(w.photo_index.values()))
        w._list_copies()
        self.same(state, self.state(w), 'put back')


class Moves(Window):
    def random_step(self, w, rng):
        """One step of a kind the program makes, on one or several photos."""
        change = self.desktop.PhotoChange
        shots = [shot for shot in w.photo_index.values() if not shot.gone]
        chosen = rng.sample(shots, rng.choice((1, 1, 1, 2, len(shots))))
        kind = rng.choice(('grade', 'grade', 'grade', 'crop', 'mark', 'raw', 'match', 'parts', 'portrait', 'copy', 'drop', 'paste'))
        number = lambda: round(rng.uniform(-1, 1), 2)                   # noqa: E731
        if kind == 'mark':
            w._let_go()
            changes = [change.apply(shot, catalog_mark=CatalogMark(rng.randrange(6), rng.choice(('', 'x', '夜')), rng.choice((-1, 0, 1))))
                       for shot in chosen]
            changes = tuple(filter(None, changes))
            if changes:
                w.undo_history.append(self.desktop.HistoryEntry('照片評分', changes))
                w.redo_history.clear()
                w._sync_history()
                w._marks_changed([one.shot for one in changes])
            return
        if kind == 'copy':
            w.list.clearSelection()
            w.list.setCurrentItem(chosen[0].entry)
            return w._make_copies() if len(shots) < 9 else None
        if kind == 'drop':
            return w._drop_copies([shot for shot in chosen if number_of(shot.path)])
        values = {
            'grade': lambda shot: dict(grade=replace(shot.grade, exposure=number(), contrast=abs(number()))),
            'crop': lambda shot: dict(crop=(.1, .1, round(rng.uniform(.5, 1), 2), .9)),
            'raw': lambda shot: dict(raw=replace(shot.raw, **rng.choice((dict(wb_kelvin=rng.randrange(3000, 8000)), dict(recovery=abs(number())),
                                                                        dict(shadows=abs(number())))))),
            'match': lambda shot: dict(match=Match(), reference_epoch=rng.randrange(4), fitted_mode='scene', tone=rng.randrange(100)),
            'parts': lambda shot: dict(match_regions=rng.choice(((), ('hair',), ('skin', 'hair')))),
            'portrait': lambda shot: dict(portrait=replace(shot.portrait, smooth=abs(number()))),
            'paste': lambda shot: dict(grade=replace(shot.grade, saturation=number()), match=None, reference_epoch=-1),
        }[kind]
        changes = [one for shot in chosen if (one := change.apply(shot, **values(shot))) is not None]
        if changes:
            w._record_edit(kind, changes)

    def test_a_move_ends_where_as_many_single_steps_end(self):
        """240 moves in 12 histories."""
        rng = random.Random(20261230)
        w = self.window()
        w._prints_soon = lambda paths, stored=True: None            # (they come when they come; see the exchange of names below)
        self.enterContext(patch.object(self.desktop.MainWindow, '_request_detection', lambda w, **_: None))
        self.enterContext(patch.object(self.desktop.MainWindow, '_fit_parts', lambda w, step: fitted.append(
            (w.current, step, w.current.match_revision))))
        fitted, compared, long, epochs, parts = [], 0, 0, 0, 0

        def to_fit():
            """The choices of parts that are fitted now, or when their photo is shown: those no later step has undone."""
            return {(shot, id(step)) for shot, step, revision in fitted if shot.match_revision == revision and shot.match_regions} | {
                (shot, id(step)) for shot, (step, revision) in w.parts_waiting.items() if shot.match_revision == revision}
        w._set_gallery(True)
        for _ in range(12):
            w.undo_history.clear()
            w.redo_history.clear()
            for _ in range(rng.randrange(6, 28)):
                self.random_step(w, rng)
            for _ in range(20):
                total = len(w.undo_history) + len(w.redo_history)
                place = rng.randrange(total + 1)
                steps = [*w.undo_history, *reversed(w.redo_history)]
                begin, count = self.state(w), place - len(w.undo_history)
                self.put_back(w, begin)                 # (both ways begin alike, in the catalog as well)
                self.stored(w)
                fitted.clear()
                w.parts_waiting = {}
                for _ in range(abs(count)):
                    one_by_one(w, forward=count > 0)
                fits, singles, kept = to_fit(), self.state(w), self.stored(w)
                self.put_back(w, begin)
                self.stored(w)
                fitted.clear()
                w._go_to_step(steps[place - 1] if place else None)
                about = (len(begin[2]), place, [step.title for step in steps])
                self.same(singles, self.state(w), about)
                self.assertEqual(self.stored(w), kept, about)
                self.assertLessEqual(fits, to_fit(), about)
                parts += bool(fits)
                compared += 1
                long += abs(count) > 3
                epochs += any(values['reference_epoch'] != -1 for values in singles[0].values())
        self.assertEqual(compared, 240)
        self.assertGreater(long, 100)                   # (they were moves, not single steps)
        self.assertGreater(epochs, 40)
        self.assertGreater(parts, 10)
        self.settled(w)

    def test_what_lies_between_is_not_drawn_not_saved_and_not_written(self):
        w = self.window(beside=True)
        w._set_gallery(False)
        a, b = w.photos[:2]
        w.list.setCurrentItem(a.entry)
        self.wait(lambda: a.photo is not None, 'photo')
        for index in range(20):
            shot = b if index % 5 == 4 else a
            w._record_edit('曝光度', [self.desktop.PhotoChange.apply(shot, grade=replace(shot.grade, exposure=(index + 1) / 20))])
        self.settled(w)
        saves, written, drawn = [], [], []
        store, write = w.catalog.save_many, w._write_beside
        w.catalog.save_many = lambda records, marks=(): (saves.append([state.grade.exposure for *_, state in records]),
                                                         store(records, marks=marks))[1]
        w._write_beside = lambda edits, marks, **options: (written.extend((path.name, record[3].grade.exposure)
                                                                          for path, record in edits.items()),
                                                           write(edits, marks, **options))[1]
        render = w.preview_renderer.render
        w.preview_renderer.render = lambda pixels, colour, *rest, **options: (drawn.append(colour[4].exposure if len(colour) > 4 else None),
                                                                              render(pixels, colour, *rest, **options))[1]
        w._go_to_step(w.undo_history[1])
        self.settled(w)
        self.assertEqual((a.grade.exposure, b.grade.exposure), (.1, 0.))
        self.assertEqual([sorted(one) for one in saves], [[0., .1]])
        self.assertEqual(sorted(written), [('a.tif', .1), ('b.tif', 0.)])
        self.assertTrue(set(drawn) <= {.1}, drawn)
        self.assertGreaterEqual(len(drawn), 1)
        self.assertIs(w.current, a)
        self.assertEqual(w.status.text(), '已退回 18 步，其中 4 步在其他照片')

    def test_a_raw_setting_that_comes_back_to_what_it_was_develops_nothing(self):
        w = self.window()
        w._set_gallery(False)
        a = w.photos[0]
        w.list.setCurrentItem(a.entry)
        self.wait(lambda: a.photo is not None, 'photo')
        self.settled(w)
        first = a.raw
        for kelvin in (4000, 5000, first.wb_kelvin):
            w._record_edit('色溫', [self.desktop.PhotoChange.apply(a, raw=replace(a.raw, wb_kelvin=kelvin))])
        w._record_edit('對比', [self.desktop.PhotoChange.apply(a, grade=replace(a.grade, contrast=.3))])
        self.settled(w)
        self.wait(lambda: a.photo is not None, 'photo')
        photo, asked = a.photo, []
        reload = w._reload_changed_development
        w._reload_changed_development = lambda changes: (asked.extend(changes), reload(changes))
        with patch.object(self.desktop.MainWindow, '_load_source', lambda w, shot: asked.append(shot)):
            w._go_to_step(None)
        self.assertEqual((a.raw, a.grade.contrast, asked), (first, 0., []))
        self.assertIs(a.photo, photo)
        self.settled(w)

    def test_parts_that_were_never_fitted_are_when_their_photo_is_shown(self):
        w = self.window()
        w._set_gallery(False)
        a, b = w.photos[:2]
        for shot in (a, b):
            w.list.setCurrentItem(shot.entry)
            self.wait(lambda: shot.photo is not None, 'photo')
            w._record_edit('追色的部位', [self.desktop.PhotoChange.apply(shot, match_regions=('hair',))])
        self.settled(w)
        w._go_to_step(None)
        self.assertEqual((a.match_regions, b.match_regions, w.parts_waiting), ((), (), {}))
        self.settled(w)
        w.list.setCurrentItem(a.entry)
        self.settled(w)
        fitted = []
        with patch.object(self.desktop.MainWindow, '_fit_parts', lambda w, step: fitted.append((w.current, step))):
            w._go_to_step(w.redo_history[0])
            self.settled(w)
            self.assertIs(w.current, a)                     # (one of the steps was on it)
            self.assertEqual(fitted, [(a, w.undo_history[0])])
            w.list.setCurrentItem(b.entry)
            self.wait(lambda: len(fitted) > 1, 'the other photo')
            w.list.setCurrentItem(a.entry)
            self.settled(w)
            w.list.setCurrentItem(b.entry)
            self.settled(w)
        self.assertEqual(fitted, [(a, w.undo_history[0]), (b, w.undo_history[1])])      # (once each)

    def test_the_way_leads_over_photos_that_had_changed_names(self):
        """The step that gave them their own edits is passed with others before and after it, by single steps and as one move."""
        w = self.window()
        for index, shot in enumerate(w.photos):
            w._record_edit('曝光度', [self.desktop.PhotoChange.apply(shot, grade=replace(shot.grade, exposure=(index + 1) / 10))])
        self.settled(w)
        w._store_snapshot(lambda catalog: catalog.add_snapshot(self.photos / 'a.tif', w.photos[0].signature, 'A', EditSettings()),
                          lambda _: None)
        self.settled(w)
        self.wait(lambda: w.prints_job is None and not w.prints_waiting, 'fingerprints')
        self.close(w)
        a, b = self.photos / 'a.tif', self.photos / 'b.tif'
        a.rename(self.photos / 'x')
        b.rename(a)
        (self.photos / 'x').rename(b)
        w = self.window()
        self.wait(lambda: self.moved, 'asked')
        self.settled(w)
        for value in (.5, .6):
            shot = w.photo_index[self.photos / 'c.tif']
            w._record_edit('曝光度', [self.desktop.PhotoChange.apply(shot, grade=replace(shot.grade, exposure=value))])
        exposures = lambda: [round(shot.grade.exposure, 2) for shot in w.photos]                       # noqa: E731
        self.assertEqual(exposures(), [.2, .1, .6, .4])

        def stored():
            """What the photos have. (What gave way is kept as well, and more of it after each time back and forth; none of it
            may be waiting for its photo.)"""
            tables = self.stored(w)
            self.assertEqual([row for row in tables.pop('left') if not row[7]], [])
            self.assertEqual([row[:4] for row in tables['snapshots'] if row[6] and not row[7]], [])
            tables['snapshots'] = [row for row in tables['snapshots'] if not row[6]]
            return tables
        first = stored()
        self.assertEqual([row[0] for row in first['snapshots']], [str(b)])
        for _ in range(3):
            one_by_one(w, forward=False)
        singles, kept = self.state(w), stored()
        self.assertEqual(exposures(), [.1, .2, .3, .4])
        self.assertEqual([row[0] for row in kept['snapshots']], [str(a)])
        for _ in range(3):
            one_by_one(w, forward=True)
        self.assertEqual(stored(), first)
        w._go_to_step(None)
        self.same(singles, self.state(w), 'back')
        self.assertEqual(stored(), kept)
        w._go_to_step(w.redo_history[0])
        self.assertEqual((exposures(), stored()), ([.2, .1, .6, .4], first))
        self.settled(w)

    def test_a_match_under_way_and_a_batch(self):
        w = self.window()
        a = w.photos[0]
        for value in (.1, .2, .3):
            w._record_edit('曝光度', [self.desktop.PhotoChange.apply(a, grade=replace(a.grade, exposure=value))])
        w.list.setCurrentItem(a.entry)
        w.matching[a] = self.desktop.MatchRequest(w.reference_epoch, w.undo_history[-1])
        w._go_to_step(w.undo_history[0])                    # (Ctrl+Z would have taken that back first)
        self.assertEqual((a.grade.exposure, a in w.matching, len(w.redo_history)), (.1, False, 2))
        w.batch_job = 1
        w._go_to_step(None)
        self.assertEqual(a.grade.exposure, .1)
        w.batch_job = None
        w._go_to_step(self.desktop.HistoryEntry('曝光度', ()))
        self.assertEqual((a.grade.exposure, w.status.text()), (.1, '這個步驟已經不在了'))
        # On another photo, whose match is passed on the way: what is being computed for it is not taken any more.
        b = w.photos[1]
        w._record_edit('追色', [self.desktop.PhotoChange.apply(b, match_mode='aligned')])
        w._record_edit('曝光度', [self.desktop.PhotoChange.apply(a, grade=replace(a.grade, exposure=.5))])
        for entry, mode in ((w.undo_history[0], 'scene'), (w.undo_history[-1], 'aligned')):
            w.matching[b], revision = self.desktop.MatchRequest(w.reference_epoch, None), b.match_revision
            w._go_to_step(entry)
            self.assertEqual((b.match_mode, b in w.matching, b.match_revision > revision), (mode, False, True))


class List(Window):
    def rows(self, w):
        from tone_relay import history_panel as panel
        self.settled(w)
        items = [w.step_rows.item(row) for row in range(w.step_rows.count())]
        return [(item.text(), item.data(panel.NOTE), ('now', 'done', 'undone')[item.data(panel.STATE)]) for item in items]

    def click(self, w, row):
        view = w.step_rows
        view.scrollToItem(view.item(row))
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=view.visualItemRect(view.item(row)).center())
        self.settled(w)

    def test_what_it_shows_and_a_click(self):
        w = self.window()
        a, b, c = w.photos[:3]
        w.list.setCurrentItem(a.entry)
        self.assertFalse(w.folder_panel.isVisible())
        w.left_rail.buttons['steps'].click()
        self.assertEqual(self.rows(w), [])
        self.assertTrue(w.step_rows.isHidden() and w.step_note.isVisible())
        apply = self.desktop.PhotoChange.apply
        w._record_edit('曝光度', [apply(a, grade=replace(a.grade, exposure=.1))])
        w._record_edit('對比', [apply(b, grade=replace(b.grade, contrast=.2))])
        w._record_edit('貼上設定', [apply(shot, crop=(.1, .1, .9, .9)) for shot in (a, b, c)])
        self.assertEqual(self.rows(w), [('貼上設定', '共 3 張照片', 'now'), ('對比', 'b.tif', 'done'), ('曝光度', '', 'done'),
                                        ('一開始的樣子', '', 'done')])
        self.click(w, 2)
        self.assertEqual((a.crop, b.grade.contrast, a.grade.exposure), ((0., 0., 1., 1.), 0., .1))
        self.assertIs(w.current, a)
        self.assertEqual(self.rows(w), [('貼上設定', '共 3 張照片', 'undone'), ('對比', 'b.tif', 'undone'), ('曝光度', '', 'now'),
                                        ('一開始的樣子', '', 'done')])
        self.click(w, 2)                                    # (where it is: nothing)
        self.assertEqual((len(w.undo_history), len(w.redo_history)), (1, 2))
        self.click(w, 1)
        self.assertEqual((b.grade.contrast, a.crop), (.2, (0., 0., 1., 1.)))
        self.assertIs(w.current, b)                         # (nothing of it was on the photo shown: the other one is, as with Ctrl+Y)
        self.click(w, 3)
        self.assertEqual((a.grade.exposure, b.grade.contrast, len(w.redo_history)), (0., 0., 3))
        w._record_edit('對比', [apply(c, grade=replace(c.grade, contrast=.5))])
        self.assertEqual([row[0] for row in self.rows(w)], ['對比', '一開始的樣子'])     # a new edit: what was undone is gone
        w.list.setCurrentItem(c.entry)
        self.assertEqual(self.rows(w)[0], ('對比', '', 'now'))
        w._select_language('en')
        self.assertEqual([row[0] for row in self.rows(w)], ['Contrast', 'As it was at the start'])

    def test_a_drag_is_no_step_until_it_is_let_go_and_costs_the_list_nothing(self):
        w = self.window()
        w.left_rail.buttons['steps'].click()
        self.settled(w)
        filled = []
        fill = w._fill_steps
        w._fill_steps = lambda steps: (filled.append(len(steps)), fill(steps))
        w._set_gallery(False)
        self.wait(lambda: w.current is not None and w.current.photo is not None, 'photo')
        self.settled(w)
        filled.clear()
        gesture = object()
        for value in range(30):
            w._change_photo('曝光度', gesture=gesture, grade=replace(w.current.grade, exposure=value / 100))
            self.app.processEvents()
        self.assertEqual(filled, [])
        w._finish_drag_edit()
        self.settled(w)
        self.assertEqual((filled, self.rows(w)[0]), ([1], ('曝光度', '', 'now')))

    def test_the_two_panels_share_one_column(self):
        w = self.window()
        buttons = w.left_rail.buttons
        checked = lambda: (buttons['folders'].isChecked(), buttons['steps'].isChecked(), w.folder_panel.isVisible())    # noqa: E731
        self.assertEqual(checked(), (False, False, False))
        buttons['steps'].click()
        self.assertEqual(checked(), (False, True, True))
        buttons['folders'].click()
        self.assertEqual(checked(), (True, False, True))
        buttons['steps'].click()
        self.assertEqual(checked(), (False, True, True))
        buttons['steps'].click()
        self.assertEqual(checked(), (False, False, False))
        w.folder_action.trigger()                           # (F7 and P are for the folders)
        self.assertEqual(checked(), (True, False, True))
        w._open_tool('steps')
        self.assertEqual(checked(), (False, True, True))
        self.close(w)
        w = self.window()
        self.assertEqual((w.left_rail.buttons['steps'].isChecked(), w.folder_panel.isVisible()), (True, True))

    def test_a_hundred_steps_at_the_smallest_window_in_three_languages(self):
        w = self.window()
        w.resize(1030, 670)
        w._show_side_steps()
        for index in range(130):
            shot = w.photos[index % 4]
            w._record_edit('曝光度', [self.desktop.PhotoChange.apply(shot, grade=replace(shot.grade, exposure=(index + 1) / 200))])
        for language in ('zh-Hant', 'zh-Hans', 'en'):
            w._select_language(language)
            rows = self.rows(w)
            self.assertEqual((len(rows), rows[0][2]), (101, 'now'))
            self.assertIn(rows[-1][0], ('最早可以退回的樣子', '最早可以退回的样子', 'As far back as possible'))
            self.assertEqual((w.width(), w.height()), (1030, 670))
            side = w.folder_panel
            for part in (w.snapshot_button, w.step_rows, w.snapshot_note):
                corner = part.mapTo(side, QPoint(part.width(), part.height()))
                self.assertLessEqual(corner.x(), side.width())
                self.assertLessEqual(corner.y(), side.height())
            fits(self, w.snapshot_button)
            self.assertGreater(w.step_rows.height(), 200)


if __name__ == '__main__':
    unittest.main()
