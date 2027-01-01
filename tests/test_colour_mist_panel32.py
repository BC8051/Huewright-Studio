"""藍柔, 橘柔 and 綠柔 (3.2, colour_mist.py) in the window: choosing one, 彩色光環, what is kept and copied of them, and that the
preview, the view at 100 %, the file, a batch and the small pictures of a photo all have the same filter. What the filters look like
is not tested here (test_colour_mist32.py)."""
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
from time import time_ns
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import cv2
import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import tifffile

import test_edit_qa28 as qa
from test_wheel_guard25 import turn
from tone_relay import adobe, compare_view, copy_settings, desktop, glow2, i18n, look_thumbnail, sidecar
from tone_relay.colour_mist import MODES
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, decode_state, encode_state, file_signature, look_digest
from tone_relay.exports import Formats
from tone_relay.film import Film
from tone_relay.imaging import Optics, resize_photo
from tone_relay.tool_search import TOOLS, matching_tools

BLUE, ORANGE, GREEN = MODES
OTHERS = 'black_mist', 'glimmer', 'orton'
OLD = Optics(diffusion_amount=.5)                       # 黑柔擴散 of 3.0.1: no version is named
CATALOG = json.loads(Path(i18n.__file__).with_name('ui_strings.json').read_text(encoding='utf-8'))


def mist(mode, amount=.5, **fields):
    return Optics(diffusion_mode=mode, diffusion_amount=amount, **fields)


def evening(height=1400, width=2100):
    """A sky with the sun in it, a dark ground and a window that is lit: 16 bit, larger than the preview."""
    y, x = np.mgrid[:height, :width].astype(np.float32)
    down = (y / height)[..., None]
    image = np.array([70., 110., 190.]) * (1 - down) + np.array([235., 190., 150.]) * down
    image[y > .7 * height] = (26, 24, 22)
    image[int(.78 * height):int(.86 * height), int(.2 * width):int(.24 * width)] = (255, 214, 140)
    image[(x - .7 * width) ** 2 + (y - .3 * height) ** 2 < (.025 * width) ** 2] = 255
    return (cv2.GaussianBlur(image.astype(np.float32), (0, 0), 2.) * 257).astype(np.uint16)


class WithoutAWindow(unittest.TestCase):
    def test_every_text_is_there_in_three_languages_and_names_no_maker(self):
        texts = {'藍柔', '橘柔', '綠柔', '彩色光環', desktop.MIST_TIP, *desktop.MIST_NOTES.values()}
        self.assertEqual(set(desktop.MIST_NOTES), set(MODES))
        for text in texts:
            self.assertNotRegex(CATALOG['en'][text], '[\u3400-\u9fff]')
            self.assertNotRegex(CATALOG['zh-Hans'][text], '[藍綠強帶變輕濾鏡約於疊張實點環]')
            for said in (text, CATALOG['en'][text], CATALOG['zh-Hans'][text]):
                self.assertNotRegex(said, '(?i)kenko|肯高')
        for text in desktop.MIST_NOTES.values():
            self.assertIn('強度 50 約等於一片濾鏡，100 約等於兩片疊用', text)
        self.assertNotRegex(' '.join(tool.aliases for tool in TOOLS), '(?i)kenko|肯高')

    def test_the_tool_search_finds_them(self):
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        for language, _ in i18n.LANGUAGES:
            i18n.set_language(language)
            for words in ('藍柔', '橘柔', '綠柔', '柔光', '黑柔', '濾鏡', '蓝柔', '绿柔', '滤镜', 'mist', 'soft filter', 'halo', 'ring', '光環', '彩色光环'):
                self.assertIn('optical', [tool.key for tool in matching_tools(words)], (language, words))
            self.assertEqual(matching_tools('藍柔')[0].key, 'optical')

    def test_copied_with_the_effects(self):
        source = EditSettings(optics=mist(ORANGE, .7, diffusion_radius=.5, diffusion_ring=.4, diffusion_scope='sky', glow_model=2))
        target = EditSettings(optics=replace(OLD, vignette=.2, denoise=.3))
        self.assertEqual(copy_settings.modified(source), {'effects'})
        self.assertEqual(copy_settings.modified(EditSettings(optics=Optics(diffusion_ring=.2))), {'effects'})
        taken = copy_settings.chosen(source, target, {'effects'})['optics']
        self.assertEqual(taken, replace(source.optics, denoise=.3, denoise_order=taken.denoise_order))  # (that one: denoise_order.py)
        self.assertEqual(copy_settings.chosen(source, target, {'detail', 'tone'})['optics'].diffusion_mode, 'black_mist')

    def test_stored_in_the_catalog_and_beside_the_photo(self):
        old = json.loads(zlib.decompress(encode_state(EditSettings(optics=OLD))))['settings']
        self.assertNotIn('diffusion_ring', old['optics'])
        self.assertNotIn('features', old)
        names = {look_digest(EditSettings(optics=OLD))}         # (the small pictures are kept under these)
        for mode in MODES:
            for ring in (0., .4):
                state = EditSettings(optics=mist(mode, diffusion_ring=ring))
                self.assertEqual(decode_state(encode_state(state)).optics, state.optics)
                packet = sidecar.packet_for(Path('/photos/a.jpg'), state, CatalogMark())
                self.assertEqual(sidecar.read(packet, Path('/photos/a.jpg')).state.optics, state.optics)
                packet = adobe.editable_packet(state, adobe.adobe_look(state, 'x'), linear=False)
                self.assertEqual(adobe.packet_settings(packet).optics, state.optics)
                names.add(look_digest(state))
        self.assertEqual(len(names), 7)

    def test_the_pace_of_a_drag_is_kept_for_each_kind(self):
        key = desktop.MainWindow._pace_key
        keys = {key(optics, None) for optics in (Optics(), *(mist(mode) for mode in (*MODES, *OTHERS)), mist(BLUE, diffusion_ring=.3))}
        self.assertEqual(len(keys), 8)
        self.assertEqual(key(mist(BLUE, .2, diffusion_ring=.1), None), key(mist(BLUE, .9, diffusion_ring=.8), None))
        self.assertEqual(key(Optics(diffusion_mode=BLUE), None), key(Optics(), None))

    def test_the_version_of_glow(self):
        """The rules in the docstring of glow2.py: the three look the same in both versions."""
        def after(optics, before, film=Film()):
            return glow2.settled(optics, film, before, Film())
        for mode in MODES:
            new = after(mist(mode), Optics())
            self.assertEqual(new.glow_model, 2)
            self.assertEqual(after(replace(new, diffusion_amount=0.), new).glow_model, 1)
            kept = after(replace(OLD, diffusion_mode=mode), OLD)
            self.assertEqual(kept.glow_model, 1)
            self.assertFalse(glow2.former(kept) or glow2.differs(kept))
            self.assertEqual(after(replace(kept, diffusion_mode='black_mist'), kept), OLD)
            self.assertEqual(after(replace(kept, glow=.3), kept).glow_model, 2)
            self.assertEqual(after(replace(OLD, diffusion_mode=mode, glow=.3), replace(OLD, glow=.3)).glow_model, 1)     # (the glow stays)
            pasted = copy_settings.chosen(EditSettings(optics=new), EditSettings(optics=OLD), {'effects'})['optics']
            self.assertEqual(pasted, new)


class Panel(qa.Driven):
    def setUp(self):
        super().setUp()
        self.w._open_tool('optical')
        self.knobs = {name: self.w.optical_knobs[f'diffusion_{name}'] for name in ('amount', 'radius', 'ring')}

    @property
    def optics(self):
        return self.w.current.optics

    def choose(self, mode):
        combo = self.w.diffusion_mode
        combo.setCurrentIndex(combo.findData(mode))

    def steps(self):
        return [entry.title for entry in self.w.undo_history]

    def record(self, shot=None):
        shot = shot or self.w.current
        return encode_state(EditSettings.from_edit(shot), path=shot.path)

    def reopen(self, state=None):
        """The program started again; `state`: with these settings of the first photo in the catalog."""
        self.close_window()
        if state is not None:
            EditStore(self.folder / 'photo-edits.sqlite3').save_many([(self.paths[0], file_signature(self.paths[0]), time_ns(), state)])
        self.w = desktop.MainWindow(settings=self.w.settings, data_dir=str(self.folder))
        self.w._alert = lambda title, error: self.fail(f'{title}: {error}')
        self.w.show()
        self.canvas = self.w.canvas
        self.w.add_files([str(path) for path in self.paths])
        self.settled()
        self.w._open_tool('optical')
        self.knobs = {name: self.w.optical_knobs[f'diffusion_{name}'] for name in self.knobs}

    def shown(self):
        """(the chosen kind, strength, ring, whether the ring and the line of text are there)."""
        return (self.w.diffusion_mode.currentData(), self.knobs['amount'].value, self.knobs['ring'].value,
                self.knobs['ring'].isVisible(), self.w.mist_note.isVisible())

    def test_choosing_one(self):
        w, combo = self.w, self.w.diffusion_mode
        self.assertEqual([combo.itemText(row) for row in range(combo.count())], ['黑柔擴散', '藍柔', '橘柔', '綠柔', '微光擴散', 'Orton 柔焦'])
        self.assertEqual([combo.itemData(row) for row in range(combo.count())], ['black_mist', *MODES, 'glimmer', 'orton'])
        self.assertEqual(self.shown(), ('black_mist', 0, 0, False, False))
        plain, count = self.record(), len(self.steps())
        for mode in MODES:
            self.choose(mode)
            self.assertEqual(self.optics, mist(mode, .5, glow_model=2))
            self.assertEqual(self.shown(), (mode, 50, 0, True, True))
            self.assertEqual(w.mist_note.text(), desktop.MIST_NOTES[mode])
            self.assertEqual(self.steps()[count:], ['光學擴散'])                 # one step for both
            w._undo()
            self.assertEqual((self.record(), self.shown()), (plain, ('black_mist', 0, 0, False, False)))
        for mode in ('glimmer', 'orton', 'black_mist'):                         # as ever: nothing but the kind changes
            self.choose(mode)
            self.assertEqual((self.optics, self.shown()), (Optics(diffusion_mode=mode), (mode, 0, 0, False, False)))
        self.knobs['amount'].box.setValue(30)
        for mode in (BLUE, 'orton', GREEN, ORANGE):                             # a strength that is there stays
            self.choose(mode)
            self.assertEqual((self.optics.diffusion_amount, self.knobs['amount'].value), (.3, 30), mode)
        self.knobs['amount'].box.setValue(0)
        w.diffusion_scope.setCurrentIndex(w.diffusion_scope.findData('sky'))    # (the area is chosen, not the filter)
        self.assertEqual((self.optics.diffusion_amount, self.optics.diffusion_scope), (0., 'sky'))
        w.diffusion_scope.setCurrentIndex(0)
        self.settled()

    def test_the_wheel_scrolls_past_it(self):
        self.choose(ORANGE)
        self.settled()
        before, count = self.optics, len(self.steps())
        for box in (self.w.diffusion_mode, self.w.diffusion_scope, self.knobs['ring'].slider, self.knobs['ring'].box):
            self.place(box) if box is not self.knobs['ring'].box else None
            for notches in (-1, 1, 2):
                turn(box, notches)
                self.pump()
        self.assertEqual((self.optics, len(self.steps())), (before, count))

    def test_the_ring_is_a_slider_like_the_others(self):
        ring = self.knobs['ring']
        self.choose(BLUE)
        count = len(self.steps())
        self.press(self.handle(ring.slider))
        for _ in range(3):
            self.move(self.pointer + QPoint(20, 0))
        self.release()
        drawn = self.optics.diffusion_ring
        self.assertGreater(drawn, .1)
        self.assertEqual((self.steps()[count:], ring.value), (['彩色光環'], round(drawn * 100)))
        self.click(self.place(ring.box.lineEdit()))
        self.type(Qt.Key.Key_A, qa.CTRL)
        for key in (Qt.Key.Key_3, Qt.Key.Key_5, Qt.Key.Key_Return):
            self.type(key)
        self.assertEqual(self.optics.diffusion_ring, .35)
        QTest.mouseDClick(self.w.windowHandle(), qa.LEFT, qa.PLAIN, self.handle(ring.slider))
        self.pump()
        self.assertEqual((self.optics, ring.value), (mist(BLUE, glow_model=2), 0))
        self.w._undo()
        self.assertEqual((self.optics.diffusion_ring, ring.value), (.35, 35))
        self.choose(GREEN)                                                      # kept among the three, gone with them:
        self.assertEqual((self.optics.diffusion_ring, self.shown()), (.35, (GREEN, 50, 35, True, True)))
        self.choose('orton')                                                    # (hidden, nothing could take it away)
        self.assertEqual((self.optics, self.shown()), (mist('orton', glow_model=2), ('orton', 50, 0, False, False)))
        self.settled()

    def test_hidden_it_takes_no_room_and_no_focus(self):
        w, ring = self.w, self.knobs['ring']
        inside = w.pages.currentWidget().widget()
        tall = inside.layout().sizeHint().height()
        self.choose(BLUE)
        self.pump()
        self.assertGreater(inside.layout().sizeHint().height(), tall + ring.height())
        for part in (ring.slider, ring.box):
            part.setFocus()
            self.assertIs(QApplication.focusWidget(), part)
            w._undo()
            self.pump()
            self.assertIs(QApplication.focusWidget(), self.knobs['radius'].slider)      # (not 重設光學效果, the next control)
            w._redo()
        w._undo()
        self.pump()
        self.assertEqual(inside.layout().sizeHint().height(), tall)
        self.knobs['radius'].box.setFocus()
        self.type(Qt.Key.Key_Tab)
        self.assertFalse(ring.isAncestorOf(QApplication.focusWidget()))
        self.assertIsNot(QApplication.focusWidget(), self.knobs['radius'].box)

    def test_the_reset_and_the_marks(self):
        w, shot = self.w, self.w.current
        plain = self.record()
        self.choose(GREEN)
        self.knobs['ring'].box.setValue(20)
        self.assertTrue(shot.edited)
        self.assertEqual(copy_settings.own_changes(EditSettings.from_edit(shot)), {'effects'})
        w._reset_grade_group('optical')
        self.assertEqual((self.record(), self.steps()[-1], shot.edited), (plain, '重設光學效果', False))
        self.assertEqual(self.shown(), ('black_mist', 0, 0, False, False))
        w._undo()
        self.assertEqual(self.shown(), (GREEN, 50, 20, True, True))
        w._reset_grade_group('effects')                                         # (柔光, 暗角 … on the page 編輯: not this)
        self.assertEqual(self.shown(), (GREEN, 50, 20, True, True))
        w._reset_selected_photos()
        self.assertEqual((self.record(), shot.edited), (plain, False))
        self.settled()

    def test_an_older_black_mist_to_blue_and_back(self):
        self.reopen(EditSettings(optics=OLD))
        before, settled = self.record(), self.w.preview_pixels.copy()
        self.assertEqual((self.optics, self.shown()[0]), (OLD, 'black_mist'))
        notes = lambda: [note.isHidden() for note, _, film in self.w.glow_notes if not film]    # noqa: E731
        self.assertEqual(notes(), [False, False])
        self.choose(BLUE)
        self.assertEqual((self.optics, notes()), (replace(OLD, diffusion_mode=BLUE), [True, True]))     # nothing of a former version in it
        self.settled()
        self.assertFalse(np.array_equal(self.w.preview_pixels, settled))
        self.choose('black_mist')
        self.assertEqual((self.record(), notes()), (before, [False, False]))
        self.settled()
        np.testing.assert_array_equal(self.w.preview_pixels, settled)
        records, count = [self.record()], len(self.steps())                     # in several steps
        for act in (lambda: self.choose(BLUE), lambda: self.knobs['ring'].box.setValue(40), lambda: self.choose(ORANGE),
                    lambda: self.knobs['amount'].box.setValue(70), lambda: self.choose('black_mist')):
            act()
            records.append(self.record())
        self.assertEqual(self.optics, replace(OLD, diffusion_amount=.7))        # (still of its version)
        self.assertEqual(len(self.steps()), count + 5)
        for former in records[-2::-1]:
            self.w._undo()
            self.assertEqual(self.record(), former)
        self.choose(BLUE)                                                       # all glow taken away: what comes then is new
        self.knobs['amount'].box.setValue(0)
        self.assertEqual(self.optics, Optics(diffusion_mode=BLUE))
        self.knobs['amount'].box.setValue(50)
        self.choose('black_mist')
        self.assertEqual(self.optics, replace(OLD, glow_model=2))
        for _ in range(4):
            self.w._undo()
        self.assertEqual(self.record(), before)
        self.settled()

    def test_an_older_record_opens_as_it_was(self):
        for optics in (OLD, mist('orton', .4, vignette=.2), Optics()):
            state = EditSettings(optics=optics)
            self.reopen(state)
            self.assertEqual((self.optics, self.record()), (optics, encode_state(state, path=self.w.current.path)))
            self.assertEqual(self.steps(), [])

    def test_the_smallest_window_in_three_languages(self):
        w = self.w
        self.addCleanup(self.app.setStyleSheet, self.app.styleSheet())
        self.app.setStyleSheet(desktop.STYLE + desktop.WORKSPACE_STYLE + desktop.WORKSPACE_MODE_STYLE)
        self.addCleanup(i18n.set_language, i18n.DEFAULT_LANGUAGE)
        w.resize(1030, 670)
        for language, _ in i18n.LANGUAGES:
            w._select_language(language)
            for mode in MODES:
                self.choose(mode)
                self.pump(5)
                with self.subTest(language=language, mode=mode):
                    self.assertEqual((w.width(), w.height()), (1030, 670))
                    self.assertEqual(w.pages.currentWidget().horizontalScrollBar().maximum(), 0)
                    note, combo = w.mist_note, w.diffusion_mode
                    self.assertGreaterEqual(note.height(), note.heightForWidth(note.width()))
                    metrics = combo.fontMetrics()
                    self.assertLess(max(metrics.horizontalAdvance(combo.itemText(row)) for row in range(combo.count())), combo.width() - 26)
                    for knob in self.knobs.values():
                        title = knob.findChild(qa.QLabel)
                        self.assertGreaterEqual(title.height(), title.heightForWidth(title.width()))
                        self.assertLessEqual(max(map(title.fontMetrics().horizontalAdvance, title.text().split())), title.width())
                    said = ' '.join((note.text(), combo.toolTip(), self.knobs['ring'].toolTip(), *map(combo.itemText, range(combo.count()))))
                    self.assertTrue(note.text() and self.knobs['ring'].toolTip())
                    if language == 'en':
                        self.assertNotRegex(said, '[\u3400-\u9fff]')
                    elif language == 'zh-Hans':
                        self.assertNotRegex(said, '[藍綠強帶變輕濾鏡約於疊張實點環繞裡時現擴徑]')
        self.settled()


class OneFilterEverywhere(Panel):
    """What is seen is what comes out: a photo larger than the preview, and its copy, which is never opened."""

    def setUp(self):
        super().setUp()
        self.big, self.copy = self.folder / 'evening.tif', self.folder / 'evening-2.tif'
        tifffile.imwrite(self.big, evening(), photometric='rgb')
        shutil.copyfile(self.big, self.copy)
        between = self.folder / 'between.jpg'                                   # (the next photo is loaded ahead)
        shutil.copyfile(self.paths[1], between)
        self.w.add_files([str(self.big), str(between), str(self.copy)])
        self.wait(lambda: len(self.w.photos) == 6, 'the photos in the list')
        self.show(3)
        self.w._open_tool('optical')

    def exported(self, name, run):
        """The TIFF that `run` makes, with the export window answered."""
        folder = self.folder / name
        folder.mkdir()
        dialog = SimpleNamespace(folder=SimpleNamespace(text=lambda: str(folder)), filename=SimpleNamespace(text=lambda: name),
                                 formats=Formats(tiff=True), converter='', workers=1, take_reference=SimpleNamespace(isChecked=lambda: False),
                                 take_portrait=SimpleNamespace(isChecked=lambda: False))
        w = self.w
        with patch.object(w, '_ask_export', lambda *_, **__: dialog), patch.object(desktop, 'exec_localized', lambda *_: 0):
            run()
            self.wait(lambda: w.export_job is None and w.batch_job is None and not w.jobs, 'the file')
        file, = folder.glob('*.tif*')
        return tifffile.imread(file)

    def test_what_is_seen_is_what_comes_out(self):
        w, shot, _, other = self.w, *self.w.photos[3:]
        self.assertEqual(max(shot.photo.image.shape), 1560)
        plain = w.preview_pixels.copy()
        self.choose(BLUE)
        self.knobs['amount'].box.setValue(80)
        self.knobs['ring'].box.setValue(50)
        self.settled()
        seen = w.preview_pixels.copy()
        apart = lambda a, b: float(np.abs(a.astype(np.float32) - b).mean() / 257)       # noqa: E731
        self.assertGreater(apart(seen, plain), 5)

        w.canvas.actual_size()
        self.wait(lambda: w.canvas.detail_after is not None and w.detail_target is None and w.detail_level == 'full', 'the view at 100 %')
        full = np.array(w.canvas.detail_after.pixels)
        self.assertEqual(full.shape, (1400, 2100, 3))
        small = resize_photo(full, 1560)
        self.assertLess(apart(small, seen), .15)
        np.testing.assert_array_equal(self.exported('window', w._export), full)
        w.canvas.fit()

        w._copy_photo_settings(frozenset({'effects'}))                          # onto the photo that is not opened
        with patch.object(w, '_selected_photos', return_value=[other]):
            w._paste_photo_settings()
            self.assertEqual(other.optics, shot.optics)
            np.testing.assert_array_equal(self.exported('batch', lambda: w._export_batch(only_selected=True)), full)
        self.assertIsNone(other.photo)
        w._save_catalog()
        self.wait(lambda: not w.pending_saves, 'saved')
        stored = EditStore(self.folder / 'photo-edits.sqlite3').read_many([self.copy])[self.copy]
        self.assertEqual(stored.optics, shot.optics)

        thumb = look_thumbnail.render(self.copy, stored)                        # the small pictures, and the two side by side
        self.assertLess(apart(thumb, look_thumbnail.view(seen, shot.geometry, shot.crop)), .6)
        beside = compare_view.develop(self.copy, stored, lambda: None)[1]
        self.assertEqual(beside, compare_view.picture(seen))

        for mode in (ORANGE, GREEN, 'black_mist'):                              # another kind: everything is made again
            self.choose(mode)
            self.settled()
            self.assertGreater(min(apart(w.preview_pixels, seen), apart(w.preview_pixels, plain)), .1, mode)
            seen = w.preview_pixels.copy()

    def test_saved_closed_and_opened_again(self):
        w = self.w
        self.choose(ORANGE)
        self.knobs['ring'].box.setValue(30)
        self.settled()
        seen, optics, thumb = w.preview_pixels.copy(), self.optics, look_digest(EditSettings.from_edit(w.current), self.big)
        self.paths = [self.big]
        self.reopen()
        self.assertEqual((self.optics, self.shown()), (optics, (ORANGE, 50, 30, True, True)))
        np.testing.assert_array_equal(self.w.preview_pixels, seen)
        self.assertEqual(look_digest(EditSettings.from_edit(self.w.current), self.big), thumb)
        self.assertEqual(self.steps(), [])

    def test_the_photo_in_the_list_is_drawn_again(self):
        """Its small picture is made from the preview and kept under the name of the settings."""
        w = self.w
        pictures = []
        for act in (lambda: self.choose(BLUE), lambda: self.choose(ORANGE), lambda: self.knobs['amount'].box.setValue(100)):
            act()
            self.settled()
            self.wait(lambda: w.current.thumb_look and w.current.thumb_stamp == w.current.edit_stamp, 'its small picture')
            picture = w.current.entry.icon().pixmap(168, 168).toImage()
            self.assertFalse(any(picture == former for former in pictures))
            pictures.append(picture)


for name in dir(Panel):                 # (the tests of the panel run once)
    if name.startswith('test_') and name not in OneFilterEverywhere.__dict__:
        setattr(OneFilterEverywhere, name, None)


if __name__ == '__main__':
    unittest.main()
