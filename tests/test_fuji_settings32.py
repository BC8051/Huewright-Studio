"""What a Fujifilm camera was set to (3.2): `fuji_settings` reads it, `FujiPanel` shows it under the histogram, and the colours of the camera's
JPEG are taken over when they are asked for (`camera_look`, `CameraColours`).

The files are built here with the numbers the cameras write; benchmarks/fuji_settings32/compare.py holds every number against ExifTool."""
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event, current_thread, main_thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QPoint, QSettings, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget  # noqa: E402

from test_capture_info32 import LONG_SIGNED, SHORT, directory, jpeg_of, raf_of, tiff  # noqa: E402
from tone_relay import camera_look, capture_info, desktop, fuji_panel, fuji_settings, same_scene  # noqa: E402
from tone_relay.capture_line import CaptureLine  # noqa: E402
from tone_relay.fuji_panel import COLOURS, OPEN, FujiPanel  # noqa: E402
from tone_relay.fuji_settings import Settings, rows  # noqa: E402
from tone_relay.i18n import DEFAULT_LANGUAGE, LANGUAGES, set_language  # noqa: E402

VELVIA = {0x1401: (SHORT, 0x200), 0x1003: (SHORT, 0x100), 0x1047: (LONG_SIGNED, 32), 0x104c: (SHORT, 16), 0x1048: (LONG_SIGNED, 64), 0x104e: (LONG_SIGNED, 32),
          0x1002: (SHORT, 0), 0x100a: (LONG_SIGNED, (40, -60)), 0x1403: (SHORT, 400), 0x1041: (LONG_SIGNED, 24), 0x1040: (LONG_SIGNED, -16), 0x1001: (SHORT, 0x82),
          0x100e: (SHORT, 0x2e0), 0x100f: (LONG_SIGNED, 3000)}


def photo(tags, make='FUJIFILM', model='X-T5'):
    return jpeg_of(tiff(make, model, note=(lambda at: b'FUJIFILM\x0c\0\0\0' + directory(tags, 12)) if tags is not None else None))


class Files(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        for memory in (fuji_settings._kept, capture_info._kept):
            memory.clear()
            self.addCleanup(memory.clear)

    def file(self, name, data):
        path = self.folder / name
        path.write_bytes(data)
        return path

    def of(self, **tags):
        """The settings of a JPEG with these: _1401=0x200 and so on."""
        return fuji_settings.read(self.file('a.jpg', photo({int(tag[1:], 16): (LONG_SIGNED if isinstance(value, tuple) or value < 0 else SHORT, value)
                                                            for tag, value in tags.items()})))


class Reading(Files):
    def test_all_of_a_photo(self):
        wanted = Settings(film='velvia', grain=('弱', '小顆粒'), chrome='強', chrome_blue='弱', range=400, highlight=-1.5, shadow=1., colour=2, sharpness=-1, noise=-4, clarity=3,
                          balance='自動', shift=(2, -3))
        for name, data in (('a.jpg', photo(VELVIA)), ('b.RAF', raf_of(photo(VELVIA)))):
            found = fuji_settings.read(self.file(name, data))
            self.assertEqual(found, wanted, name)
            self.assertEqual([(title, parts) for title, parts, _ in rows(found)],
                             [('軟片模擬', ('Velvia／鮮艷',)), ('顆粒效果', ('弱', '小顆粒')), ('彩色效果', ('強',)), ('色彩漸變特效藍色', ('弱',)), ('白平衡', ('自動', ('紅', '+2'), ('藍', '−3'))),
                              ('動態範圍', ('DR400',)), ('色調曲線', (('亮部', '−1.5'), ('陰影', '+1'))), ('色彩', ('+2',)), ('銳利度', ('−1',)), ('高ISO降噪', ('−4',)), ('清晰度', ('+3',))])

    def test_black_and_white_stands_in_the_saturation(self):
        found = self.of(_1003=0x502, _1401=0x000)
        self.assertEqual((found.film, found.colour), ('acros-ye', None))
        self.assertEqual(rows(found)[0][1], ('ACROS＋黃濾鏡',))
        self.assertEqual(self.of(_1003=0x310).film, 'sepia')
        self.assertEqual(rows(self.of(_1003=0x500, _1049=0xfb, _104b=3))[1][:2], ('單色', (('冷暖', '−5'), ('洋紅綠', '+3'))))
        self.assertIsNone(self.of(_1003=0, _1049=5).toning)                         # (nothing of a photo in colour)

    def test_the_white_balance(self):
        self.assertEqual(rows(self.of(_1002=0xff0, _1005=5600))[0][:2], ('白平衡', ('5600 K',)))
        self.assertEqual(rows(self.of(_1002=0x100, _100a=(0, 0)))[0][1], ('日光',))
        self.assertEqual(self.of(_1002=0x100, _100a=(-9, 5)).shift, (-9, 5))        # an older camera: the steps themselves
        self.assertIsNone(self.of(_1002=0x100, _100a=(33, 5)).shift)                # no step anybody knows

    def test_the_dynamic_range(self):
        self.assertEqual(rows(self.of(_1402=1, _140b=200))[0][:2], ('動態範圍', ('自動', 'DR200')))
        found = self.of(_1443=1, _1445=2, _1403=400, _1041=0, _1040=0)              # the priority takes the place of the range and the curve
        self.assertEqual([(title, parts) for title, parts, _ in rows(found)], [('D範圍優先順序', ('強',))])

    def test_what_is_not_known_is_left_out(self):
        self.assertIsNone(self.of(_1401=0xd00, _1003=0x777, _1001=0x55, _1002=0x999, _100f=1234, _1048=17))
        self.assertIsNone(self.of(_1000=1))
        self.assertEqual(rows(None), [])
        self.assertEqual(rows(self.of(_1401=0xb00)), [('軟片模擬', ('REALA ACE',), 'FILM SIMULATION')])
        self.assertIsNone(fuji_settings.read(self.file('c.jpg', photo(None))))      # a photo of the camera without its note
        self.assertIsNone(fuji_settings.read(self.file('d.jpg', photo(None, 'SONY', 'ILCE-7M5'))))
        self.assertIsNone(fuji_settings.read(self.folder / 'gone.jpg'))
        self.assertIsNone(fuji_settings.read(self.folder))

    def test_damage_anywhere_does_not_raise(self):
        whole = raf_of(photo(VELVIA))
        for cut in range(0, len(whole), 7):
            fuji_settings.read(self.file('cut.RAF', whole[:cut]))
        for at in range(160, len(whole), 5):
            fuji_settings.read(self.file('hit.RAF', whole[:at] + b'\xff\xff\xff\x7f' + whole[at + 4:]))

    def test_remembered_until_the_file_is_another_one(self):
        path = self.file('a.jpg', photo(VELVIA))
        self.assertEqual(fuji_settings.remembered(path), (False, None))
        first = fuji_settings.cached(path)
        with patch.object(fuji_settings, 'read', side_effect=AssertionError):
            self.assertIs(fuji_settings.cached(path), first)
        self.assertEqual(fuji_settings.remembered(path), (True, first))
        self.file('a.jpg', photo({0x1401: (SHORT, 0x600)}) + b'\0')
        self.assertEqual(fuji_settings.cached(path).film, 'classic-chrome')


class CameraPicture(Files):
    def picture(self, size=(1200, 800), side=600, turn=1, interop=None, icc=None, noise=False):
        """`camera_look.picture` of a RAF with such a JPEG inside."""
        level = np.full((size[1], size[0], 3), (200, 40, 40), np.uint8)
        level[:size[1] // 4] = 30, 200, 60                                          # the top is green
        image, exif, data = Image.fromarray(level), Image.Exif(), BytesIO()
        exif[274] = turn
        if interop:
            exif.get_ifd(34665)[40961] = interop
        image.save(data, 'JPEG', quality=95, exif=exif, **({'icc_profile': icc} if icc else {}))
        return camera_look.picture(self.file('a.RAF', raf_of(data.getvalue())), side)

    def test_upright_and_of_the_size(self):
        lying = self.picture()
        self.assertEqual((lying.shape, lying.dtype), ((400, 600, 3), np.uint16))
        standing = self.picture(turn=6)                                             # 90 degrees to the right: the top is on the right
        self.assertEqual(standing.shape, (600, 400, 3))
        self.assertGreater(standing[300, 390, 1], standing[300, 390, 0])
        self.assertGreater(standing[300, 10, 0], standing[300, 10, 1])

    def test_adobe_rgb_is_converted(self):
        plain, wide = self.picture()[350, 300], self.picture(interop=2)[350, 300]
        self.assertGreater(int(wide[0]), int(plain[0]) + 2000)                      # (its red reaches further)

    def test_a_reason_where_there_is_none(self):
        with self.assertRaisesRegex(ValueError, camera_look.NONE):
            self.picture(size=(900, 600))
        for name, data in (('b.RAF', raf_of(b'\xff\xd8\xff\xe0 no picture')), ('c.RAF', b'FUJIFILMCCD-RAW ' + bytes(300)), ('d.NEF', bytes(300))):
            with self.assertRaises(ValueError):
                camera_look.picture(self.file(name, data), 600)
        with self.assertRaises(ValueError) as gone:
            camera_look.picture(self.folder / 'gone.RAF', 600)
        self.assertNotEqual(str(gone.exception), camera_look.NONE)                  # (that says what is wrong with the file)
        self.assertTrue(camera_look.has_one(Path('a.RAF')) and camera_look.has_one(Path('a.cr3')) and not camera_look.has_one(Path('a.jpg')))


class Case(Files):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        super().setUp()
        self.addCleanup(set_language, DEFAULT_LANGUAGE)
        self.settings = QSettings(str(self.folder / 'p.ini'), QSettings.Format.IniFormat)

    def until(self, true, what='', seconds=60):
        end = monotonic() + seconds
        while not true() and monotonic() < end:
            self.app.processEvents()
            sleep(.002)
        self.assertTrue(true(), what)


class Panel(Case):
    def setUp(self):
        super().setUp()
        self.fuji, self.other = self.file('a.jpg', photo(VELVIA)), self.file('b.jpg', photo(None, 'SONY', 'ILCE-7M5'))
        self.raf = self.file('c.RAF', raf_of(photo({0x1401: (SHORT, 0x600), 0x100f: (LONG_SIGNED, 0)})))
        self.make()

    def make(self):
        host = QWidget()
        host.setStyleSheet(desktop.STYLE + desktop.WORKSPACE_STYLE)
        self.line = CaptureLine()
        self.panel = FujiPanel(self.line, self.settings)
        box = QVBoxLayout(host)
        for one in (self.line, self.panel):
            box.addWidget(one)
        box.addStretch()
        host.resize(300, 700)
        host.show()
        self.host = host
        self.addCleanup(host.deleteLater)

    def show_photo(self, path, beside=()):
        self.line.show_photo(path, beside)
        self.until(lambda: self.line.info is not None and not self.line.reader.running and not self.panel.reader.running)
        self.app.processEvents()

    def shown(self):
        return [(name.text(), value.text()) for name, value in self.panel.drawn if name.isVisibleTo(self.panel)]

    def test_closed_it_takes_no_place_and_a_click_opens_it(self):
        self.show_photo(self.other)
        self.assertTrue(self.line.more.isHidden() and self.panel.isHidden())
        height = self.line.sizeHint().height()
        self.show_photo(self.fuji)
        self.assertTrue(self.line.more.isVisible() and self.panel.isHidden() and not self.line.more.isChecked())
        self.assertEqual(self.line.sizeHint().height(), height)
        self.assertGreaterEqual(self.line.names.geometry().left(), self.line.more.geometry().right())
        QTest.mouseClick(self.line.cells[1], Qt.MouseButton.LeftButton)             # anywhere on the lines
        self.assertTrue(self.panel.isVisible() and self.line.more.isChecked())
        self.assertEqual(self.shown()[:2], [('軟片模擬', 'Velvia／鮮艷'), ('顆粒效果', '弱 · 小顆粒')])
        self.assertIn(('白平衡', '自動 · 紅 +2 · 藍 −3'), self.shown())
        QTest.mouseClick(self.line.more, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
        self.assertTrue(self.panel.isHidden())
        QTest.keyClick(self.line.more, Qt.Key.Key_Space)
        self.assertTrue(self.panel.isVisible())

    def test_it_stays_open_and_the_next_start_has_it_open(self):
        self.show_photo(self.fuji)
        self.line.more.click()
        self.show_photo(self.other)
        self.assertTrue(self.panel.isHidden() and self.line.more.isHidden())
        QTest.mouseClick(self.line, Qt.MouseButton.LeftButton)                      # (nothing to open: the setting stays)
        self.show_photo(self.raf)
        self.assertEqual(self.shown(), [('軟片模擬', 'CLASSIC CHROME'), ('清晰度', '0')])     # (and no row of the former photo)
        self.assertTrue(self.panel.isVisible())
        self.assertTrue(self.settings.value(OPEN, False, type=bool))
        self.make()
        self.show_photo(self.fuji)
        self.assertTrue(self.panel.isVisible())

    def test_the_button_is_there_for_a_raw(self):
        self.settings.setValue(OPEN, True)
        self.make()
        self.show_photo(self.fuji)
        self.assertTrue(self.panel.colours.isHidden())
        self.show_photo(self.raf)
        self.assertTrue(self.panel.colours.isVisible())
        with self.subTest('nothing in it'):
            self.show_photo(self.file('d.RAF', raf_of(photo(None))))
            self.assertTrue(self.panel.isHidden() and self.line.more.isHidden())
        self.line.show_photo(None)
        self.assertTrue(self.panel.isHidden())

    def test_no_value_of_another_photo_while_it_is_read_and_no_file_on_this_thread(self):
        self.settings.setValue(OPEN, True)
        self.make()
        self.show_photo(self.fuji)
        names, go, threads, read = [name for name, _ in self.shown()], Event(), set(), fuji_settings.read
        self.addCleanup(go.set)

        def slowly(path):
            threads.add(current_thread())
            go.wait(20)
            return read(path)
        with patch.object(fuji_settings, 'read', side_effect=slowly):
            self.line.show_photo(self.raf)
            self.until(lambda: threads and self.line.info is not None)
            self.app.processEvents()
            self.assertEqual(self.shown(), [(name, '') for name in names])
            self.assertTrue(self.panel.isVisible())
            go.set()
            self.until(lambda: self.shown() == [('軟片模擬', 'CLASSIC CHROME'), ('清晰度', '0')])
        self.assertNotIn(main_thread(), threads)

    def test_the_neighbours_are_known_before(self):
        self.show_photo(self.fuji, (self.other, self.raf))
        self.assertTrue(fuji_settings.remembered(self.raf)[0])
        self.assertFalse(fuji_settings.remembered(self.other)[0])                   # (another camera's file is not opened for this)

    def test_three_languages_and_a_narrow_panel(self):
        self.settings.setValue(OPEN, True)
        self.make()
        self.show_photo(self.file('d.RAF', raf_of(photo({**VELVIA, 0x1002: (SHORT, 0x304), 0x1003: (SHORT, 0x0c0)}))))
        said = set()
        for language, _ in LANGUAGES:
            set_language(language)
            self.panel.retranslate()
            for width in (300, 220):
                self.host.resize(width, 900)
                for _ in range(4):
                    self.app.processEvents()
                last = -1
                for name, value in self.panel.drawn:
                    if name.isVisible():
                        for control in (name, value):
                            self.assertGreaterEqual(control.height(), control.heightForWidth(control.width()), (language, width, control.text()))
                        self.assertGreater(min(name.geometry().top(), value.geometry().top()), last)
                        self.assertLess(name.geometry().right(), value.geometry().left())
                        last = max(name.geometry().bottom(), value.geometry().bottom())
                self.assertGreater(self.panel.colours.geometry().top(), last)
                self.assertLessEqual(self.panel.minimumSizeHint().width(), width)
            said.add(tuple(self.shown()))
        self.assertEqual(len(said), len(LANGUAGES))
        self.assertIn(('White Balance', 'Living Room Warm White Fluorescent · Red +2 · Blue −3'), self.shown())     # (English is the last)


class Colours(Case):
    """參考相機 JPEG 的顏色, in the window. The photo is a JPEG that is taken for a RAW, the camera's picture the same one with other tones."""

    def setUp(self):
        super().setUp()
        self.w = desktop.MainWindow(settings=self.settings, data_dir=str(self.folder / 'data'))
        self.w.background_looks = False
        self.told = []
        self.w._alert = lambda title, error: self.told.append((title, error))
        self.w.show()
        self.addCleanup(self.close_window)
        for name, value in (('has_one', lambda path: True), ('picture', self.camera)):
            changed = patch.object(camera_look, name, side_effect=value)
            changed.start()
            self.addCleanup(changed.stop)
        self.path = self.folder / 'demo.jpg'
        Image.open(desktop.ASSETS / 'demo_source.jpg').convert('RGB').resize((900, 600), Image.Resampling.LANCZOS).save(self.path, quality=95)
        self.go, self.failure, self.same = Event(), None, False
        self.go.set()
        self.w.add_files([self.path])
        self.until(lambda: self.w.current is not None and self.w.current.photo is not None and not self.w.preview_running and not self.w.jobs, 'opened')
        self.shot = self.w.current

    def close_window(self):
        self.go.set()
        self.w._save_catalog()
        self.until(lambda: self.w.closed or not (self.w.jobs or self.w.pending_saves or self.w.thumbnail_running), 'jobs')
        self.w.close()
        self.until(lambda: not self.w.isVisible(), 'closed')
        self.w.deleteLater()

    def camera(self, path, side):
        self.assertIsNot(current_thread(), main_thread())
        self.go.wait(30)
        if self.failure is not None:
            raise ValueError(self.failure)
        source = self.shot.photo.image
        if self.same:
            return source.copy()
        level = source.astype(np.int64)                                             # brighter shadows, less blue: whole numbers, the same on every host
        curved = 65535 - (65535 - level) * (65535 - level) // 65535
        return np.stack([(level[..., 0] + curved[..., 0]) // 2, (2 * level[..., 1] + curved[..., 1]) // 3, level[..., 2] * 5 // 6], -1).astype(np.uint16)

    def state(self):
        shot = self.shot
        return shot.match, shot.match_p1, shot.tone, shot.chroma, shot.skin, shot.fitted_mode

    def take(self):
        self.w.fuji_panel.wanted.emit()
        self.assertIn(self.shot, self.w.matching)
        self.assertFalse(self.w.camera_colours_action.isEnabled())
        self.until(lambda: not self.w.matching, 'taken')

    def test_one_step_that_can_be_undone(self):
        self.assertTrue(self.w.camera_colours_action.isEnabled() and self.w.fuji_panel.colours.isEnabled())
        before, steps = self.state(), len(self.w.undo_history)
        self.take()
        self.assertEqual((self.told, len(self.w.undo_history)), ([], steps + 1))
        self.assertEqual(self.w.status.text(), fuji_panel.APPLIED)
        self.assertIn(COLOURS, self.w.undo_action.text())
        self.assertEqual(self.state()[2:5], (100, 100, 0))
        record = json.loads(json.dumps(self.shot.match_p1))
        self.assertEqual(same_scene.load_record(record)['status'], 'same-scene-paired')     # (what the catalog and the .xmp take)
        self.assertEqual(self.w._effective_match(self.shot), self.shot.match)

        from tone_relay.color import apply_cube, build_cube
        source, wanted = self.shot.photo.image, self.camera_picture()
        made = np.clip(apply_cube(source, build_cube(self.shot.match, 1., 1., 0.)), 0, 1) * 65535
        off = lambda image: float(np.abs(image.astype(float) - wanted).mean())
        self.assertLess(off(made), off(source) / 5)

        again = self.state()                                                        # once more: nothing to change, no empty step
        self.take()
        self.assertEqual((len(self.w.undo_history), self.w.status.text()), (steps + 1, fuji_panel.AGAIN))
        self.assertTrue(all(one is other for one, other in zip(self.state(), again)))
        self.w._undo()
        self.assertTrue(all(one is other for one, other in zip(self.state(), before)))
        self.w._redo()
        self.assertIs(self.shot.match, again[0])

    def camera_picture(self):
        with patch(f'{__name__}.main_thread', return_value=None):                   # (asked for here, not by the window)
            return self.camera(self.path, 0).astype(float)

    def test_what_does_not_fit_is_said_and_nothing_is_changed(self):
        before, steps = self.state(), len(self.w.undo_history)
        self.failure = camera_look.NONE
        self.take()
        self.assertEqual(self.told, [(fuji_panel.REFUSED, camera_look.NONE)])
        self.failure = None
        other = self.shot.photo.image[:, ::-1].copy()
        with patch.object(camera_look, 'picture', side_effect=lambda path, side: other):    # (another picture: the JPEG does not belong to the photo)
            self.take()
        self.assertEqual(self.told[1:], [(fuji_panel.REFUSED, camera_look.APART)])
        self.same = True
        self.take()
        self.assertEqual((len(self.told), self.w.status.text()), (2, camera_look.SAME))
        self.assertEqual(len(self.w.undo_history), steps)
        self.assertTrue(all(one is other for one, other in zip(self.state(), before)))
        self.assertTrue(self.w.camera_colours_action.isEnabled())

    def test_undo_while_it_is_at_work_takes_it_back(self):
        before = self.state()
        self.go.clear()
        self.w._take_camera_colours()
        self.w._undo()
        self.assertFalse(self.w.matching)
        self.go.set()
        self.until(lambda: not self.w.jobs, 'over')
        self.assertTrue(all(one is other for one, other in zip(self.state(), before)))
        self.assertEqual((self.told, len(self.w.undo_history)), ([], 0))

    def test_not_for_a_photo_that_has_no_raw(self):
        with patch.object(camera_look, 'has_one', return_value=False):
            self.w._sync()
            self.assertFalse(self.w.camera_colours_action.isEnabled())
            self.w._take_camera_colours()
            self.assertFalse(self.w.matching)

    def test_the_key_that_hides_the_histogram_hides_the_panel(self):
        fuji = self.file('fuji.jpg', photo(VELVIA))
        self.w.fuji_panel._pressed(True)
        self.w._change_page(1)
        self.w.capture_line.show_photo(fuji)
        self.until(lambda: self.w.fuji_panel.isVisibleTo(self.w.fuji_panel.parentWidget()), 'there')
        self.w._toggle_histogram()
        self.assertTrue(self.w.fuji_panel.isHidden())
        self.w._toggle_histogram()
        self.assertFalse(self.w.fuji_panel.isHidden())


class Sample(unittest.TestCase):
    """A RAF as the camera wrote it: what ExifTool 13.71 says of it, and how near the colours come."""

    def test_the_settings_and_the_colours(self):
        from tone_relay.color import apply_cube, build_cube
        from tone_relay.imaging import load_photo
        path = Path(os.environ['TR_RAW_QA']) / 'X-T5.RAF'
        self.assertEqual(fuji_settings.read(path), Settings(film='provia', grain=('關',), chrome='關', chrome_blue='關', smooth_skin='關', range=100, highlight=0., shadow=0.,
                                                            colour=0, sharpness=0, noise=0, clarity=0, balance='自動', shift=(0, 0)))
        source, camera = load_photo(path, 1560).image, camera_look.picture(path, 1560)
        route = same_scene.analyse(source, (camera,))
        self.assertEqual(route.status, 'same-scene-paired')
        made = np.clip(apply_cube(source, build_cube(same_scene.make_match(route), 1., 1., 0.)), 0, 1)
        warp = same_scene.register(source, camera).warp
        wanted, inside = same_scene._warp(camera, warp, source.shape), same_scene._warp_valid(camera, warp, source.shape)
        off = lambda image: float(np.abs(image - wanted)[inside].mean())
        self.assertLess(off(made), off(source / 65535.) * .7)


if not (os.environ.get('TR_RAW_QA') and (Path(os.environ['TR_RAW_QA']) / 'X-T5.RAF').is_file()):
    del Sample                          # not there, rather than skipped: a skipped test counts as one that did not pass


if __name__ == '__main__':
    unittest.main()
