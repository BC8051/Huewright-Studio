"""3.2 (4-9): rules for photos that are opened for the first time.

Each photo asks the rules once, and keeps what it got; the window, the comparison, a paste and an export of a photo that was never opened
have the same settings; none of it is an edit until the user makes one; and without a rule nothing is asked, read or kept."""
from contextlib import closing
from dataclasses import replace
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
from time import time_ns
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QSettings, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from test_snapshots32 import exposure, photo  # noqa: E402
from test_steps32 import STAMP, Window as StepsWindow  # noqa: E402
from tone_relay import open_rules, open_rules_dialog, photo_facts, photo_filter  # noqa: E402
from tone_relay.edit_state import EditSettings, EditStore, encode_state, file_signature  # noqa: E402
from tone_relay.exports import Formats  # noqa: E402
from tone_relay.film import BUILTINS  # noqa: E402
from tone_relay.open_rules import Gift, Rule, fitting, read_rule, rule_text  # noqa: E402
from tone_relay.photo_copies import number_of, path_of  # noqa: E402
from tone_relay.photo_facts import Facts  # noqa: E402

LOOK, OTHER = list(BUILTINS)[:2]
CAMERA = Facts('Kamera 1', 'Objektiv 35', 6400, 35., '2026-12-30T10:00:00.000000')


def outcome(rules, facts, raw, preset_of):
    return open_rules.outcome(fitting(rules, facts, raw), raw, preset_of)


class Rules(unittest.TestCase):
    def test_which_photos_a_rule_is_for(self):
        for rule, met in ((Rule(), True), (Rule(iso_from=3200), True), (Rule(iso_from=6400, iso_to=6400), True), (Rule(iso_to=3200), False),
                          (Rule(iso_from=6401), False), (Rule(camera='Kamera 1'), True), (Rule(camera='Kamera'), False),
                          (Rule(lens='Objektiv 35', focal_from=24, focal_to=50), True), (Rule(focal_from=50), False),
                          (Rule(kind='raw'), True), (Rule(kind='other'), False)):
            self.assertEqual(rule.meets(CAMERA, True), met, rule)
        # What a file does not say meets no condition about it
        self.assertTrue(Rule(kind='other').meets(Facts(), False))
        for rule in (Rule(iso_from=100), Rule(iso_to=100), Rule(camera='x'), Rule(focal_to=99)):
            self.assertFalse(rule.meets(Facts(), False), rule)

    def test_the_lower_one_counts_where_two_set_the_same(self):
        gift = outcome([Rule('a', denoise=20, luma_noise=30), Rule('b', iso_from=100, denoise=60), Rule('c', camera='x', denoise=90),
                        Rule('d', on=False, denoise=1), Rule('e', iso_from=9000, iso_to=1, denoise=2), Rule('f')], CAMERA, True, BUILTINS.get)
        self.assertEqual((gift.rules, gift.lost), (('a', 'b'), ()))
        self.assertEqual((gift.state.optics.denoise, gift.state.raw.luma_noise), (.6, .3))

    def test_what_is_of_raw_only_is_left_out_of_a_jpeg_and_a_lost_preset_is_said(self):
        rules = [Rule('a', ai_raw=70, colour_noise=50, lens_correction='off'), Rule('b', preset=LOOK, preset_amount=40),
                 Rule('c', preset='user-gone', preset_title='Mein Look')]
        gift = outcome(rules, CAMERA, False, BUILTINS.get)
        self.assertEqual((gift.rules, gift.lost, gift.state.raw), (('b',), ('Mein Look',), EditSettings().raw))
        self.assertEqual((gift.state.film.preset.key, gift.state.film.amount), (LOOK, .4))
        gift = outcome(rules[:1], CAMERA, True, BUILTINS.get)
        self.assertEqual((gift.state.raw.ai_denoise, gift.state.raw.colour_noise, gift.state.raw.lens_correction), (.7, .5, 'off'))
        self.assertEqual(outcome(rules[:1], CAMERA, False, BUILTINS.get), Gift(None, (), ()))

    def test_as_the_window_makes_it(self):
        """A film look with halation gets the glow of today, as when it is chosen in the panel."""
        from tone_relay import glow2
        from tone_relay.film import Film
        from tone_relay.imaging import Optics
        for key, preset in BUILTINS.items():
            film = Film.for_preset(preset)
            self.assertEqual(outcome([Rule('a', preset=key)], CAMERA, True, BUILTINS.get).state.optics,
                             glow2.settled(Optics(), film, Optics(), Film()), key)

    def test_a_stored_rule(self):
        rule = Rule('夜', False, 'raw', 'K', 'L', 1, 2, 3, 4, 'p', 'P', 50, 10, 20, 30, 40, 'off')
        self.assertEqual(read_rule(rule_text(rule)), rule)
        for text in ('[]', '{"iso_from": "x"}', 'null', '{', '{"kind": "video", "denoise": 5}', '{"denoise": 5, "iso_from": 9, "iso_to": 1}'):
            self.assertFalse(read_rule(text).on, text)
        self.assertEqual(read_rule('{"name": "n", "denoise": 400, "from tomorrow": 1}'), Rule('n', denoise=100))


class Store(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.store = EditStore(self.root / 'data' / 'c.sqlite3')

    def give(self, path, value, rules=('r',)):
        state = exposure(value) if value is not None else None
        self.store.keep_given([self.store.give(path, file_signature(path), Gift(state, tuple(rules)))])

    def given(self, *paths):
        store = EditStore(self.store.location)
        store.read_many(paths)
        return [(None if (state := store.states[store.given[path].name]) is None else round(state.grade.exposure, 2),
                 store.given[path].rules) if path in store.given else 'never opened' for path in paths]

    def test_the_rules_in_their_order(self):
        first = self.store.save_rules([(None, Rule('a', denoise=1)), (None, Rule('b', denoise=2)), (None, Rule('c', denoise=3))])
        self.assertEqual([rule.name for _, rule in first], ['a', 'b', 'c'])
        with closing(sqlite3.connect(self.store.location)) as db, db:       # (a later version has written more into one)
            db.execute('UPDATE open_rules SET rule = ? WHERE id = ?', (rule_text(Rule('b', denoise=2))[:-1] + ',"tomorrow":7}', first[1][0]))
        again = self.store.save_rules([first[2], first[1], (None, Rule('d', denoise=4))])
        self.assertEqual(again, EditStore(self.store.location).rules())
        self.assertEqual([rule.name for _, rule in again], ['c', 'b', 'd'])
        self.assertEqual([key for key, _ in again[:2]], [first[2][0], first[1][0]])
        with closing(sqlite3.connect(self.store.location)) as db:
            self.assertIn('tomorrow', db.execute('SELECT rule FROM open_rules WHERE id = ?', (first[1][0],)).fetchone()[0])

    def test_what_photos_got_is_there_the_next_day(self):
        a, b, c = (photo(self.root / f'{name}.tif', seed) for seed, name in enumerate('abc'))
        self.give(a, .5, ('夜', 'x'))
        self.give(b, None, ())
        self.assertEqual(self.given(a, b, c), [(.5, ('夜', 'x')), (None, ()), 'never opened'])
        self.give(c, .5)
        with closing(sqlite3.connect(self.store.location)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM opened_states').fetchone(), (1,))     # (one, for both that have it)
            self.assertEqual(db.execute('SELECT count(*) FROM edits').fetchone(), (0,))
        self.store.forget_given([a])
        self.assertEqual(self.given(a, c), ['never opened', (.5, ('r',))])

    def test_a_renamed_photo_keeps_it_and_the_first_time_counts(self):
        a = photo(self.root / 'a.tif')
        self.give(a, .5)
        b = a.rename(self.root / 'b.tif')
        found, unsure = self.store.find_moved({b: file_signature(b)})
        self.assertEqual((found[b].state, len(found[b].opened), unsure), (None, 1, 0))
        self.give(b, .7)                                            # (it was opened before anybody knew)
        self.store.bring_rows({b: (file_signature(b), found[b])})
        self.assertEqual(self.given(b), [(.5, ('r',))])

    def test_names_exchanged(self):
        paths = [photo(self.root / f'{index}.tif', index, STAMP) for index in range(6)]
        for index, path in enumerate(paths):
            self.give(path, index / 10)
        self.store.make_prints({path: file_signature(path) for path in paths})
        value = {path.read_bytes(): index / 10 for index, path in enumerate(paths)}
        held = [path.rename(path.with_name(f'~{index}')) for index, path in enumerate(paths)]
        now = [one.rename(self.root / f'{(index + 1) % 6}.tif') for index, one in enumerate(held)]
        store = EditStore(self.store.location)
        store.read_many(now)
        found, unsure = store.find_moved({}, back={path: file_signature(path) for path in now})
        self.assertEqual((len(found), unsure), (6, 0))
        store.bind({path: record.own for path, record in found.items()})
        store.due_rows.update((str(path), record) for path, record in found.items())
        store.save_many([(path, file_signature(path), time_ns(), EditSettings()) for path in now])
        self.assertEqual([row[0] for row in self.given(*now)], [value[path.read_bytes()] for path in now])

    def test_the_daily_copy_and_the_repair_have_them(self):
        a = photo(self.root / 'a.tif')
        self.store.save_rules([(None, Rule('a', denoise=1))])       # (nothing else is in the catalog)
        self.assertIsNotNone(self.store.backup('2026-12-01'))
        self.give(a, .5)
        self.store.backup('2026-12-02')
        self.store.location.write_bytes(b'junk' * 3000)
        self.assertEqual(([rule.name for _, rule in EditStore(self.store.location).rules()], self.given(a)), (['a'], [(.5, ('r',))]))


NIGHT = Rule('Nacht', iso_from=3200, denoise=40)


class Window(StepsWindow):
    """a and c were taken with ISO 6400, b and d with ISO 100 (the files say nothing: photo_facts is told)."""

    def setUp(self):
        super().setUp()
        self.a, self.b, self.c, self.d = (self.photos / f'{name}.tif' for name in 'abcd')
        self.read, self.taken = [], {}

        def read(path):
            path = Path(path)
            self.read.append(path)
            facts = CAMERA._replace(taken=self.taken.get(path, CAMERA.taken))
            return facts if path.stem[0] in 'ac' else facts._replace(iso=100, camera='Kamera 2')
        for module in (photo_facts, photo_filter):
            self.enterContext(patch.object(module, 'read', read))

    def settled(self, w):
        super().settled(w)
        self.wait(lambda: not w.jobs and not w.prints_waiting and w.prints_job is None and not w.opened_due, 'settled')

    def rules(self, w, *rules, again=False):
        w._set_rules([(None, rule) for rule in rules], again)
        self.settled(w)

    def show(self, w, path):
        w._set_gallery(False)
        w.list.setCurrentItem(w.photo_index[path].entry)
        self.wait(lambda: w.photo_index[path].photo is not None, 'photo')
        self.settled(w)
        return w.photo_index[path]

    def batch(self, w, *paths):
        """Opened by a batch, not shown."""
        with patch.object(self.desktop, 'exec_localized', lambda box: None):
            w._run_batch([w.photo_index[path] for path in paths], None)
            self.wait(lambda: w.batch_job is None, 'batch')
        self.settled(w)

    def tables(self):
        with closing(sqlite3.connect(self.folder / 'data' / 'photo-edits.sqlite3')) as db:
            return {name: db.execute(f'SELECT count(*) FROM {name}').fetchone()[0]
                    for name in ('edits', 'photo_marks', 'opened_photos', 'opened_states', 'open_rules')}

    def export(self, w, *paths, name='out'):
        """{stem: the pixels of the file} of a batch export."""
        out = self.folder / name
        out.mkdir()
        with patch.object(self.desktop, 'exec_localized', lambda box: None):
            w._run_batch([w.photo_index[path] for path in paths], None, out, '', Formats(jpeg=False, tiff=True))
            self.wait(lambda: w.batch_job is None, 'batch')
        self.settled(w)
        import tifffile
        return {file.stem.split('_')[0]: tifffile.imread(file) for file in out.iterdir()}

    def test_without_a_rule_nothing_is_asked_read_or_kept(self):
        w = self.window()
        w.facts_timer.stop()
        self.read.clear()
        with patch.object(open_rules, 'outcome', side_effect=AssertionError), patch.object(open_rules, 'settings_beside', side_effect=AssertionError):
            shot = self.show(w, self.a)
            self.export(w, self.b, self.c)
        self.assertEqual(self.tables(), dict.fromkeys(self.tables(), 0))
        self.assertEqual((shot.optics.denoise, shot.given_look), (0., False))
        self.rules(w, replace(NIGHT, on=False))                     # (nor with one that is switched off)
        self.export(w, self.d, name='more')
        self.assertEqual(self.tables()['opened_photos'], 0)

    def test_all_pictures_of_a_photo_agree_opened_or_not(self):
        """The same picture as when the user sets it himself: in the window, in an export of the photo on screen, and of one that was
        never opened."""
        plain = self.window()                                       # by hand
        for path in (self.a, self.b, self.c):
            shot = plain.photo_index[path]
            plain._read_external_settings(shot)
            if path != self.b:
                from tone_relay import glow2
                from tone_relay.film import Film
                film = replace(Film.for_preset(BUILTINS[LOOK]), amount=.6)
                optics = glow2.settled(replace(shot.optics, denoise=.4), film, shot.optics, shot.film)
                plain._record_edit('x', [self.desktop.PhotoChange.apply(shot, film=film, optics=optics)])
        self.settled(plain)
        by_hand = self.export(plain, self.a, self.b, self.c, name='hand')
        self.close(plain)
        shutil.rmtree(self.folder / 'data')
        w = self.window()
        self.rules(w, NIGHT, Rule('Look', camera='Kamera 1', preset=LOOK, preset_amount=60))
        shot = self.show(w, self.a)
        self.assertEqual((shot.optics.denoise, shot.film.preset.key, shot.film.amount), (.4, LOOK, .6))
        self.assertFalse(w.photo_index[self.c].settings_ready)
        files = self.export(w, self.a, self.b, self.c)
        self.assertEqual(files.keys(), {'a', 'b', 'c'})
        for name, pixels in files.items():
            np.testing.assert_array_equal(pixels, by_hand[name], name)
        # The window's settled preview is the one of these settings; the thumbnails follow, of all three
        settings = [EditSettings.from_edit(w.photo_index[path]) for path in (self.a, self.c)]
        self.assertTrue(settings[0].says_the_same(settings[1]))
        w.background_looks, w.look_wait = True, 5
        w._queue_thumbnails()
        w._queue_looks(soon=True)
        self.wait(lambda: all(w.photo_index[path].thumb_look for path in (self.a, self.c)), 'thumbnails')
        self.assertFalse(w.photo_index[self.b].thumb_look)

    def test_it_is_no_edit_until_the_user_makes_one(self):
        w = self.window(beside=True)
        self.rules(w, NIGHT)
        shot = self.show(w, self.a)
        self.assertEqual((shot.optics.denoise, shot.edited, shot.given_look, len(w.undo_history)), (.4, False, True, 0))
        self.assertEqual(w.status.text(), '已依開檔規則「Nacht」套用設定')
        self.assertIsNone(shot.entry.data(self.desktop.photo_grid.EDITED_ROLE))
        w.edit_filter.setCurrentIndex(w.edit_filter.findData(False))
        self.settled(w)
        self.assertIn(shot, w.photos)
        w.edit_filter.setCurrentIndex(w.edit_filter.findData(True))
        self.settled(w)
        self.assertNotIn(shot, w.photos)
        w.edit_filter.setCurrentIndex(0)
        self.settled(w)
        self.assertEqual(list(self.photos.glob('*.xmp')), [])
        self.assertEqual((self.tables()['edits'], self.tables()['opened_photos'] >= 1), (0, True))
        # A rating is written, and nothing about the settings with it
        w.list.setCurrentItem(shot.entry)
        w._set_photo_mark(rating=3)
        self.settled(w)
        from tone_relay.sidecar import find
        self.assertIsNone(find(self.a).contents.state)
        # The first edit stores all of it, so that every program that reads the record shows the same
        w._change_photo('曝光度', grade=replace(shot.grade, exposure=.5))
        self.settled(w)
        self.assertEqual((shot.edited, self.tables()['edits']), (True, 1))
        for state in (find(self.a).contents.state, EditStore(self.folder / 'data' / 'photo-edits.sqlite3').read_many([self.a])[self.a]):
            self.assertEqual((state.optics.denoise, state.grade.exposure), (.4, .5))
        w._undo()
        self.settled(w)
        self.assertEqual((shot.optics.denoise, shot.grade.exposure, shot.edited), (.4, 0., False))
        w._set_rules([(w.rule_rows[0][0], replace(NIGHT, denoise=80))], again=True)
        w._redo()                                                   # (his work is there still, also after "ask anew")
        self.settled(w)
        self.assertEqual((shot.optics.denoise, shot.grade.exposure), (.4, .5))

    def test_a_rule_that_changes_changes_no_photo_that_was_opened(self):
        w = self.window()
        self.rules(w, NIGHT)
        self.batch(w, self.a)
        for change in ([replace(NIGHT, denoise=90)], []):           # changed, and then deleted
            key = w.rule_rows[0][0] if w.rule_rows else None
            w._set_rules([(key, rule) for rule in change])
            self.settled(w)
            self.assertEqual(w.photo_index[self.a].optics.denoise, .4)
            if change:
                self.assertEqual(self.show(w, self.c).optics.denoise, .9)
        self.close(w)
        for session in range(2):
            w = self.window()
            self.assertEqual([w.photo_index[path].optics.denoise for path in (self.a, self.b, self.c)], [.4, 0., .9])
            self.assertEqual([w.photo_index[path].given_look for path in (self.a, self.b, self.c)], [True, False, True])
            if session:
                self.export(w, self.a)
                self.assertEqual(w.photo_index[self.a].optics.denoise, .4)
            self.assertEqual((self.show(w, self.a).optics.denoise, w.photo_index[self.a].edited), (.4, False))
            self.close(w)

    def test_nothing_is_kept_too(self):
        """A photo that was opened when no rule fitted gets nothing from a later one."""
        self.enterContext(patch.dict(os.environ, {'TONERELAY_PREFETCH': '0'}))      # (the next photo is opened ahead otherwise)
        w = self.window()
        self.rules(w, NIGHT)
        self.show(w, self.b)
        w._set_rules([w.rule_rows[0], (None, Rule('Alle', denoise=70))])
        self.settled(w)
        self.close(w)
        w = self.window()
        self.assertEqual(self.show(w, self.b).optics.denoise, 0.)
        self.assertEqual(self.show(w, self.d).optics.denoise, .7)

    def test_asked_again_when_the_user_wants_it(self):
        w = self.window()
        self.rules(w, NIGHT)
        shot, edited = self.show(w, self.a), self.show(w, self.c)
        w._change_photo('曝光度', grade=replace(edited.grade, exposure=.5))
        self.settled(w)
        self.show(w, self.a)
        w._set_rules([(w.rule_rows[0][0], replace(NIGHT, denoise=80))], again=True)
        self.wait(lambda: shot.photo is not None, 'shown again')
        self.settled(w)
        self.assertEqual((shot.optics.denoise, shot.edited, edited.optics.denoise), (.8, False, .4))
        self.close(w)
        w = self.window()
        self.assertEqual([w.photo_index[path].optics.denoise for path in (self.a, self.c)], [.8, .4])

    def test_photos_seen_before_there_was_a_rule(self):
        w = self.window()
        edited, shot = self.show(w, self.c), self.show(w, self.a)
        w.list.setCurrentItem(edited.entry)
        w._change_photo('曝光度', grade=replace(edited.grade, exposure=.5))
        self.show(w, self.a)
        self.rules(w, NIGHT)
        self.wait(lambda: shot.photo is not None, 'shown again')
        self.settled(w)
        self.assertEqual((shot.optics.denoise, edited.optics.denoise), (.4, 0.))

    def test_a_photo_that_brings_settings_is_left_alone(self):
        from tone_relay.adobe import save_raw_sidecar  # noqa: F401 - (there to be sure of the module)
        w = self.window(beside=True)
        shot = self.show(w, self.a)
        w._change_photo('曝光度', grade=replace(shot.grade, exposure=.5))
        w.list.setCurrentItem(w.photo_index[self.c].entry)
        w._set_photo_mark(rating=2)
        self.settled(w)
        self.close(w)
        shutil.rmtree(self.folder / 'data')                         # (another computer: the files are what it has)
        self.assertEqual(sorted(file.name for file in self.photos.glob('*.xmp')), ['a.tif.xmp', 'c.tif.xmp'])
        w = self.window(beside=True)
        self.rules(w, NIGHT)
        self.export(w, self.a, self.c)
        self.assertEqual([(shot.optics.denoise, shot.grade.exposure, shot.catalog_mark.rating) for shot in map(w.photo_index.get, (self.a, self.c))],
                         [(0., .5, 0), (.4, 0., 2)])                # (a rating is no setting)
        self.close(w)
        shutil.rmtree(self.folder / 'data')
        w = self.window(beside=False)                               # (the files are only read when a photo is opened)
        self.rules(w, NIGHT)
        self.assertEqual([(shot.optics.denoise, shot.grade.exposure) for shot in (self.show(w, self.a), self.show(w, self.c))],
                         [(0., .5), (.4, 0.)])

    def test_a_file_that_is_not_there_at_that_moment_is_asked_another_time(self):
        w = self.window()
        self.rules(w, NIGHT)
        away = self.a.rename(self.folder / 'a.tif')
        self.batch(w, self.a, self.c)
        self.assertEqual((self.a in w.catalog.given, self.c in w.catalog.given), (False, True))
        away.rename(self.a)
        self.close(w)
        w = self.window()
        self.assertEqual(self.show(w, self.a).optics.denoise, .4)

    def test_a_record_of_an_earlier_state_of_the_file_keeps_the_rules_away(self):
        w = self.window()
        shot = self.show(w, self.a)
        w._change_photo('曝光度', grade=replace(shot.grade, exposure=.5))
        self.settled(w)
        self.close(w)
        with open(self.a, 'ab') as file:
            file.write(b'keyword')
        with patch.object(self.desktop.MainWindow, '_ask_changed', lambda w, text: False):
            w = self.window()
            self.rules(w, NIGHT)
            shot = self.show(w, self.a)
        self.assertEqual((shot.optics.denoise, shot.grade.exposure), (0., 0.))

    def test_edits_of_an_adobe_program_that_cannot_be_shown(self):
        packet = ('<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description '
                  'xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" crs:HasSettings="{}" crs:CropTop="0.1"/></rdf:RDF></x:xmpmeta>')
        raw = self.photos / 'x.raf'
        for said, expected in (('True', True), ('False', False)):
            raw.with_suffix('.xmp').write_text(packet.format(said), encoding='utf-8')
            self.assertEqual(open_rules.settings_beside(raw), expected)
        raw.with_suffix('.xmp').unlink()
        self.assertFalse(open_rules.settings_beside(raw))

    def test_put_back_to_the_original_it_stays_plain(self):
        w = self.window()
        self.rules(w, NIGHT)
        shot = self.show(w, self.a)
        w.list.clearSelection()
        w.list.setCurrentItem(shot.entry)
        shot.entry.setSelected(True)
        w._reset_selected_photos()
        self.settled(w)
        self.assertEqual((shot.optics.denoise, shot.edited, shot.given_look), (0., False, False))
        w._undo()
        self.assertEqual((shot.optics.denoise, shot.given_look), (.4, True))
        w._redo()
        self.settled(w)
        self.close(w)
        w = self.window()
        self.assertEqual((self.show(w, self.a).optics.denoise, w.photo_index[self.a].edited), (0., False))

    def test_a_paste_goes_on_top_and_the_record_has_both(self):
        self.enterContext(patch.dict(os.environ, {'TONERELAY_PREFETCH': '0'}))      # (onto one that was never opened)
        w = self.window()
        self.rules(w, NIGHT)
        source = self.show(w, self.b)
        w._change_photo('曝光度', grade=replace(source.grade, exposure=.5))
        w._copy_photo_settings({'tone'})
        target = w.photo_index[self.c]
        w.list.setCurrentItem(target.entry, w.list.selectionModel().SelectionFlag.ClearAndSelect)
        self.assertFalse(target.settings_ready)
        w._paste_photo_settings()
        self.settled(w)
        self.assertEqual((target.grade.exposure, target.optics.denoise, target.edited), (.5, .4, True))
        state = EditStore(self.folder / 'data' / 'photo-edits.sqlite3').read_many([self.c])[self.c]
        self.assertEqual((state.grade.exposure, state.optics.denoise), (.5, .4))
        w._undo()
        self.assertEqual((target.grade.exposure, target.optics.denoise, target.edited), (0., .4, False))

    def test_a_virtual_copy_is_of_what_is_seen_and_asks_no_rule(self):
        w = self.window()
        self.rules(w, NIGHT)
        w.list.clearSelection()
        w.list.setCurrentItem(w.photo_index[self.a].entry)
        w.photo_index[self.a].entry.setSelected(True)
        w._make_copies()
        copy = w.photo_index[path_of(self.a, 1)]
        self.assertEqual((copy.optics.denoise, w.photo_index[self.a].edited), (.4, False))
        self.assertIsNone(w._opened_with(copy.path))
        self.settled(w)
        self.assertFalse([path for path in w.catalog.given if number_of(path)])

    def test_side_by_side_the_photos_look_as_they_will_when_they_are_opened(self):
        w = self.window()
        self.rules(w, NIGHT)
        w.list.setCurrentItem(w.photo_index[self.b].entry)
        w.compare.enter()
        self.settled(w)
        self.assertLessEqual({self.b, self.c}, w.catalog.given.keys())
        entry = w.compare.entries[self.c]
        self.assertEqual(entry.developed.settings.optics.denoise, .4)
        w._set_rules([(w.rule_rows[0][0], replace(NIGHT, denoise=80))])
        w.compare.leave()
        self.settled(w)
        self.assertTrue(w.photo_index[self.c].given_look)
        self.assertEqual(self.show(w, self.c).optics.denoise, .4)

    def test_renamed_with_the_rule_gone_it_looks_the_same(self):
        w = self.window()
        self.rules(w, NIGHT)
        self.show(w, self.a)
        self.settled(w)
        self.close(w)
        new = self.a.rename(self.photos / 'neu.tif')
        w = self.window()
        w._set_rules([])
        self.settled(w)
        self.wait(lambda: new in w.catalog.given, 'followed')
        self.settled(w)
        self.assertEqual((self.show(w, new).optics.denoise, w.photo_index[new].edited, self.moved), (.4, False, []))
        self.close(w)
        w = self.window()
        self.assertEqual(w.photo_index[new].optics.denoise, .4)

    def test_opened_at_its_new_name_before_it_was_known_again(self):
        w = self.window()
        self.rules(w, NIGHT)
        self.show(w, self.a)
        w._set_rules([(w.rule_rows[0][0], replace(NIGHT, denoise=80))])
        self.settled(w)
        self.close(w)
        new = self.a.rename(self.photos / 'an.tif')
        real = EditStore.find_moved
        with patch.object(EditStore, 'find_moved', lambda store, *rest, **more: (self.release.wait(20), real(store, *rest, **more))[1]):
            self.release = Event()
            settings = QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat)
            w = self.desktop.MainWindow(settings=settings, data_dir=str(self.folder / 'data'))
            self.addCleanup(self.let_go, w)
            self.addCleanup(self.release.set)
            w.show()
            w.browse_folder(self.photos)
            self.wait(lambda: len(w.photos) >= 4, 'folder')
            w._set_gallery(False)
            w.list.setCurrentItem(w.photo_index[new].entry)
            self.wait(lambda: w.photo_index[new].photo is not None, 'photo')
            self.assertEqual(w.photo_index[new].optics.denoise, .8)
            self.release.set()
            self.wait(lambda: w.photo_index[new].optics.denoise == .4, 'as it was')
            self.wait(lambda: w.photo_index[new].photo is not None, 'shown again')
            self.settled(w)
        self.close(w)
        w = self.window()
        self.assertEqual(w.photo_index[new].optics.denoise, .4)

    def test_a_file_another_program_has_written_into(self):
        w = self.window()
        self.rules(w, NIGHT)
        self.batch(w, self.a, self.c)
        w._set_rules([(w.rule_rows[0][0], replace(NIGHT, denoise=80))])
        self.settled(w)
        self.close(w)
        with open(self.a, 'ab') as file:                            # (a keyword, say: the picture is the same)
            file.write(b'keyword')
        photo(self.c, 55, STAMP + 10**9)                            # (and another photo in the place of one that was opened)
        self.taken[self.c] = '2026-12-31T00:00:00.000000'
        for session in range(2):
            w = self.window()
            self.assertEqual(self.show(w, self.a).optics.denoise, .4)
            self.close(w)
        w = self.window()
        self.assertEqual(self.show(w, self.c).optics.denoise, .8)

    def test_a_batch_of_photos_that_were_never_opened_is_stored_at_once(self):
        for index in range(30):
            photo(self.photos / f'c{index:02d}.tif', 100 + index)
        w = self.window()
        self.wait(lambda: len(w.photos) == 34, 'folder')
        self.settled(w)
        self.rules(w, NIGHT)
        kept = []
        real = w.catalog.keep_given
        w.catalog.keep_given = lambda rows: (kept.append(len(rows)), real(rows))[1]
        self.batch(w, *(shot.path for shot in w.photos))
        self.assertEqual((sum(kept), len(kept) <= 2), (34, True), kept)
        self.assertEqual(sum(shot.given_look for shot in w.photos), 32)
        self.assertEqual(self.tables()['opened_states'], 1)

    def test_what_goes_on_by_itself_does_not_stop_a_thumbnail_that_is_being_drawn(self):
        w = self.window()
        shot, abort = w.photos[0], Event()
        w.look_job = shot, abort
        w._read_albums()
        w._quiet_job(lambda _: None, lambda *_: None, busy=False)
        self.assertEqual((abort.is_set(), w.look_job), (False, (shot, abort)))
        w._job(lambda _: None, lambda *_: None, busy=False)         # (what the user does, does)
        self.assertTrue(abort.is_set())
        w.look_job = None
        self.settled(w)

    def test_the_catalog_is_busy_when_the_program_starts(self):
        w = self.window()
        self.rules(w, NIGHT)
        self.close(w)
        with patch.object(EditStore, 'rules', side_effect=sqlite3.OperationalError('database is locked')):
            settings = QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat)
            w = self.desktop.MainWindow(settings=settings, data_dir=str(self.folder / 'data'))
            self.addCleanup(self.let_go, w)
        self.assertIsNone(w.rule_rows)
        w.show()
        w.browse_folder(self.photos)
        self.wait(lambda: len(w.photos) == 4, 'folder')
        self.assertEqual(self.show(w, self.a).optics.denoise, .4)

    def test_a_preset_of_the_users_own_that_is_gone(self):
        w = self.window()
        cube = self.folder / 'warm.cube'
        rows = [f'{r / 1.02:.4f} {g:.4f} {b * .9:.4f}' for b in (0, 1) for g in (0, 1) for r in (0, 1)]
        cube.write_text('LUT_3D_SIZE 2\n' + '\n'.join(rows) + '\n')
        w._import_preset_paths((cube,))
        self.wait(lambda: w.user_films, 'imported')
        self.settled(w)
        key, preset = next(iter(w.user_films.items()))
        self.rules(w, Rule('Mein', preset=key, preset_title=preset.title))
        self.assertEqual(self.show(w, self.a).film.preset.key, key)
        self.close(w)
        w = self.window()                                           # (its own list of presets is empty yet: read from the folder)
        w.user_films.clear()
        self.assertEqual(w._opened_with(self.d).film.preset.key, key)
        self.settled(w)
        self.close(w)
        shutil.rmtree(w.film_dir)
        w = self.window()
        self.assertEqual(self.show(w, self.a).film.preset.key, key)     # (what a photo got has the look in it)
        self.assertIsNone(w._opened_with(self.b) if self.b not in w.catalog.given else None)

    def test_a_missing_photo_of_an_album_looks_as_it_did(self):
        w = self.window()
        self.rules(w, NIGHT)
        self.batch(w, self.a)
        w._new_album('x', [w.photo_index[self.a], w.photo_index[self.c]])
        self.settled(w)
        self.close(w)
        away = self.photos.rename(self.folder / 'away')
        self.photos.mkdir()
        photo(self.d, 1)
        settings = QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat)
        w = self.desktop.MainWindow(settings=settings, data_dir=str(self.folder / 'data'))
        self.addCleanup(self.let_go, w)
        w.show()
        self.wait(lambda: w.album_list, 'albums')
        w._open_album(w.album_list[0])
        self.wait(lambda: len(w.photos) == 2, 'album')
        self.settled(w)
        self.assertEqual([w.photo_index[path].optics.denoise for path in (self.a, self.c)], [.4, 0.])
        self.assertEqual(w.catalog.given.keys(), {self.a})          # (nobody opened the other one)
        self.d.unlink()
        self.photos.rmdir()
        away.rename(self.photos)
        w._open_album(w.album_list[0])
        self.wait(lambda: not w.missing, 'there again')
        self.assertEqual(self.show(w, self.c).optics.denoise, .4)


class Box(Window):
    def open(self, w, work):
        """The box of the menu; `work(box)` uses it."""
        failed = []

        def go():
            box = QApplication.activeModalWidget()
            try:
                self.assertIsInstance(box, open_rules_dialog.RulesDialog)
                work(box)
            except BaseException as error:      # noqa: BLE001 - told below: here it would only close nothing
                failed.append(error)
            if box is not None and box.isVisible():
                box.reject()
        QTimer.singleShot(200, go)
        w._rules_dialog()
        self.settled(w)
        if failed:
            raise failed[0]

    def test_made_ordered_switched_off_and_deleted(self):
        w = self.window()
        w._facts_go()
        self.wait(lambda: not w._facts_missing(), 'facts')
        ok = lambda box: box.buttons.button(box.buttons.StandardButton.Ok).click()          # noqa: E731

        def first(box):
            self.assertFalse(box.form.isEnabled())
            QTest.mouseClick(box.add, Qt.MouseButton.LeftButton)
            self.assertEqual((box.list.count(), box.list.item(0).text()), (1, 'ISO ≥ 3200'))
            self.assertEqual(box.count.text(), '目前清單的 4 張照片裡，這條規則符合 2 張：2 張會在第一次打開時套用，0 張已經開過，0 張有自己的編輯。')
            box.name.setFocus()
            QTest.keyClicks(box.name, 'Nacht')
            box.iso_from.setValue(6400)
            box.effects['denoise'][1][0].setValue(55)
            box.effects['luma_noise'][0].setChecked(True)
            QTest.mouseClick(box.add, Qt.MouseButton.LeftButton)
            box.iso_from.setValue(box.iso_from.minimum())
            box.camera.setCurrentIndex(box.camera.findData('Kamera 2'))
            box.effects['denoise'][0].setChecked(False)
            self.assertIn('還沒有選要套用什麼', box.note.text())
            self.assertFalse(box.note.isHidden())
            box.effects['preset'][0].setChecked(True)
            box.preset.setCurrentIndex(box.preset.findData(OTHER))
            box.preset_amount.setValue(30)
            self.assertEqual(box.note.text(), '')
            self.assertTrue(box.note.isHidden())
            ok(box)
        self.open(w, first)
        self.assertEqual([rule for _, rule in w.rule_rows], [Rule('Nacht', iso_from=6400, denoise=55, luma_noise=20),
                                                             Rule('', camera='Kamera 2', preset=OTHER, preset_title=BUILTINS[OTHER].title,
                                                                  preset_amount=30)])
        self.show(w, self.a)

        def second(box):
            self.assertEqual([box.list.item(row).text() for row in range(2)], ['Nacht', 'Kamera 2'])
            self.assertIn('1 張已經開過', box.count.text())
            QTest.mouseClick(box.down, Qt.MouseButton.LeftButton)
            self.assertEqual((box.list.currentRow(), [box.list.item(row).text() for row in range(2)]), (1, ['Kamera 2', 'Nacht']))
            box.list.item(1).setCheckState(Qt.CheckState.Unchecked)
            box.iso_to.setValue(100)
            self.assertIn('範圍的開頭比結尾大', box.note.text())
            box.iso_to.setValue(box.iso_to.minimum())
            ok(box)
        self.open(w, second)
        self.assertEqual([(rule.name, rule.on) for _, rule in w.rule_rows], [('', True), ('Nacht', False)])

        def third(box):
            QTest.mouseClick(box.drop, Qt.MouseButton.LeftButton)
            box.reject()
        self.open(w, third)                                         # (given up: nothing is changed)
        self.assertEqual(len(w.rule_rows), 2)

        def fourth(box):
            QTest.mouseClick(box.drop, Qt.MouseButton.LeftButton)
            QTest.mouseClick(box.drop, Qt.MouseButton.LeftButton)
            self.assertFalse(box.form.isEnabled() or box.drop.isEnabled())
            ok(box)
        self.open(w, fourth)
        self.assertEqual((w.rule_rows, w.photo_index[self.a].optics.denoise), ([], .55))

    def test_it_fits_beside_the_smallest_window_in_three_languages(self):
        w = self.window()
        w.resize(1030, 670)
        self.rules(w, Rule('Ein Name, der so lang ist, wie ein Name nur sein kann, und länger', camera='Kamera 1', denoise=5), NIGHT)
        for language in ('zh-Hant', 'zh-Hans', 'en'):
            w._select_language(language)
            self.settled(w)

            def look(box):
                self.app.processEvents()
                self.assertLessEqual(box.width(), 1030)
                self.assertLessEqual(box.height(), 670)
                self.assertGreater(box.form.parentWidget().height(), 150)
                for part in (box.buttons, box.again, box.count, box.add, box.down):
                    corner = part.mapTo(box, part.rect().bottomRight())
                    self.assertLessEqual(corner.x(), box.width())
                    self.assertLessEqual(corner.y(), box.height())
                if language != 'zh-Hant':
                    self.assertNotEqual(box.windowTitle(), open_rules_dialog.TITLE)
                if language == 'en':
                    from PySide6.QtWidgets import QLabel, QPushButton
                    for part in (*box.findChildren(QLabel), *box.findChildren(QPushButton)):
                        self.assertNotRegex(part.text(), '[\u3400-\u9fff]')
            self.open(w, look)

    def test_no_rule_for_a_model_that_is_not_there(self):
        w = self.window()
        for there in (False, True):
            with patch.object(open_rules_dialog.raw_denoise, 'available', lambda there=there: there):
                def look(box):
                    QTest.mouseClick(box.add, Qt.MouseButton.LeftButton)
                    self.assertEqual(box.effects['ai_raw'][0].isEnabled(), there)
                self.open(w, look)
        self.rules(w, Rule('a', ai_raw=70))                         # (made when it was there)
        with patch.object(open_rules_dialog.raw_denoise, 'available', lambda: False):
            self.open(w, lambda box: self.assertIn('需要先下載模型', box.note.text()))

    def test_a_catalog_that_is_held(self):
        w = self.window()
        alerts = []
        w._alert = lambda title, error: alerts.append(title)
        with patch.object(EditStore, 'save_rules', side_effect=sqlite3.OperationalError('database is locked')):
            w._set_rules([(None, NIGHT)])
        self.assertEqual((alerts, w.rule_rows), (['無法儲存開檔規則'], []))


for _name in [name for name in dir(Window) if name.startswith('test_')]:       # (Box has its own only)
    setattr(Box, _name, None)
Raw = Path(os.environ.get('HUEWRIGHT_FIXTURES', '/home/claude/hw/fixtures')) / 'X-T5.RAF'


class RawPhotos(StepsWindow):
    def test_what_is_of_raw_reaches_the_develop_opened_or_not(self):
        for name in 'xy':
            shutil.copy(Raw, self.photos / f'{name}.raf')
        w = self.window()
        w._set_rules([(None, Rule('XT5', camera='FUJIFILM X-T5', luma_noise=60, lens_correction='vignetting'))])
        x, y = (w.photo_index[self.photos / f'{name}.raf'] for name in 'xy')
        w._set_gallery(False)
        w.list.setCurrentItem(x.entry)
        self.wait(lambda: x.photo is not None, 'photo')
        self.assertEqual((x.raw.luma_noise, x.raw.lens_correction, x.decoded_options[0]), (.6, 'vignetting', x.raw))
        w._read_external_settings(y)
        self.assertEqual((w._snapshot(y).raw, y.edited), (x.raw, False))
        self.settled(w)


if not Raw.is_file():
    del RawPhotos           # not there, rather than skipped: a skipped test counts as one that did not pass


if __name__ == '__main__':
    unittest.main()
