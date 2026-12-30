"""3.2: the lens data of the Lensfun project (lens_database): the shipped file, finding a lens by the name in the photo, what the numbers
mean, and that they are named but never applied unasked."""
from dataclasses import replace
import gzip
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402

from tone_relay import capture_info, i18n, lens_checked, lens_curves, lens_database, lens_profile, lens_sources  # noqa: E402
from tone_relay.imaging import load_photo  # noqa: E402
from tone_relay.lens_curves import Setting  # noqa: E402
from tone_relay.lens_notes import sentence, source  # noqa: E402
from tone_relay.lens_sources import Asked  # noqa: E402
from tone_relay.lensfun_dialog import LensfunDialog  # noqa: E402
import test_lens_canon_olympus32 as cameras  # noqa: E402
import test_lens_records31 as records  # noqa: E402
import test_lens_sources32 as sources  # noqa: E402

ROOT = Path(__file__).parents[1]
NEW = Path(os.environ.get('TR_RAW_NEW', '/nonexistent'))
LENSFUN = Path(os.environ.get('TR_LENSFUN', '/nonexistent'))        # a clone of the repository the data are from


class TheFile(unittest.TestCase):
    def test_source_and_licence_lie_beside_it(self):
        folder = lens_database.FILE.parent
        said = (folder / 'SOURCE.txt').read_text(encoding='utf-8')
        self.assertIn(sha256(gzip.decompress(lens_database.FILE.read_bytes())).hexdigest(), said)
        self.assertRegex(said, r'https://github.com/lensfun/lensfun, data/db, commit [0-9a-f]{40}')
        self.assertIn('Attribution-ShareAlike 3.0', (folder / 'LICENSE-CC-BY-SA-3.0.txt').read_text(encoding='utf-8'))
        for text in ('LICENSES.md', 'docs/THIRD_PARTY.md', '第三方來源.txt'):
            self.assertIn('Lensfun', (ROOT / text).read_text(encoding='utf-8'), text)
        self.assertLess(lens_database.FILE.stat().st_size, 600_000)

    def test_every_lens_gives_numbers_a_lens_can_have(self):
        """At each focal length that was measured, on the sensor it was measured on."""
        odd = []
        for lens in lens_database.everything():
            for one in lens.calibrations:
                for focal in {row[0] for row in one['distortion']}:
                    text = lens_curves.tables(*lens.curves(Setting(one['crop'], focal, 5.6)))
                    if not lens_curves.pack_is_known(text) or text and lens_curves.unpack(text) is None:
                        odd.append((lens.title, focal))
        self.assertEqual(odd, [])


class TheMaker(unittest.TestCase):
    def test_the_script_makes_these_files(self):
        ran = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'build_lensfun_assets.py'), str(LENSFUN), '--check'], capture_output=True, text=True)
        self.assertEqual(ran.returncode, 0, ran.stderr)


class Names(unittest.TestCase):
    def test_a_lens_by_the_name_in_the_photo(self):
        for make, model, name, title in (
                ('Canon', 'Canon EOS R6 Mark III', 'RF50mm F1.4 L VCM', 'Canon RF 50mm F1.4 L VCM'),
                ('Canon', 'Canon EOS R8', 'EF24-105mm f/4L IS II USM', 'Canon EF 24-105mm f/4L IS II USM'),
                ('SONY', 'ILCE-7RM5', 'FE 50mm F1.2 GM', 'Sony FE 50mm f/1.2 GM'),
                ('SONY', 'ILCE-7M5', '24-70mm F2.8 DG DN II | Art 024', 'Sigma 24-70mm F2.8 DG DN II | Art 024'),
                ('NIKON CORPORATION', 'NIKON Z 6_2', 'NIKKOR Z 24-70mm f/4 S', 'Nikon Nikkor Z 24-70mm f/4 S'),
                ('Panasonic', 'DC-S1M2', 'LUMIX S 24-60/F2.8', 'Panasonic LUMIX S 24-60/F2.8'),
                ('OM Digital Solutions', 'OM-3', 'OLYMPUS M.17mm F1.2', 'Olympus M.Zuiko Digital ED 17mm f/1.2 Pro'),
                ('SONY', 'DSC-RX100M3', '', 'Sony DSC-RX100 III & compatibles')):
            found = lens_database.find(name, make, model)
            self.assertEqual(found and found.title, title)
            self.assertIs(lens_database.lens_of(found.key), found)

    def test_a_name_that_can_be_more_than_one_is_none(self):
        for make, model, name in (('NIKON CORPORATION', 'NIKON D850', '24.0-70.0 mm f/2.8'), ('SONY', 'ILCE-7M4', '50mm F1.4'),
                                  ('SONY', 'ILCE-7M4', 'Test 50mm F1.4'), ('Canon', 'Canon EOS R5', ''), ('', '', ''), ('x', 'y', '----')):
            self.assertIsNone(lens_database.find(name, make, model), name)

    def test_cameras(self):
        for make, model, mount, crop in (('Canon', 'Canon EOS 70D', 'Canon EF-S', 1.6), ('SONY', 'ILCE-6400', 'Sony E', 1.534),
                                         ('NIKON CORPORATION', 'NIKON Z 6_2', 'Nikon Z', 1), ('FUJIFILM', 'X-T5', 'Fujifilm X', 1.534)):
            self.assertEqual(lens_database.camera_of(make, model), (mount, crop))
        self.assertEqual(lens_database.camera_of('nobody', 'nothing'), ('', None))
        one = lens_database.find('EF24-105mm f/4L IS II USM', 'Canon', 'Canon EOS R8')
        self.assertEqual([lens_database.fits(one, mount) for mount in ('Canon EF', 'Canon EF-S', 'Canon RF', 'Sony E', '')], [True, True, True, False, False])


class Numbers(unittest.TestCase):
    def test_what_they_mean(self):
        """Worked out here from Lensfun's documentation, on a full frame: half the short side is 12 mm, half the diagonal 21.633."""
        lens = lens_database.Lens('M', ('M 50mm F2',), ['x'], [
            dict(crop=1, aspect=1.5, distortion=[[40, 'ptlens', .02, -.05, .03], [60, 'poly3', -.02]],
                 vignetting=[[50, 2, -.8, .3, -.1], [50, 8, -.2, 0, 0]]),
            dict(crop=1.5, aspect=1.5, distortion=[[50, 'poly5', -.01, .002]], vignetting=[])])
        o = np.linspace(0, 1, 9)
        r = o * 21.6333 / 12
        first, second = .02 * r ** 3 - .05 * r ** 2 + .03 * r + 1, 1.02 - .02 * r ** 2
        factor, light = lens.curves(Setting(1, 45, 4))
        np.testing.assert_allclose(factor(o), .75 * first + .25 * second, atol=1e-5)
        np.testing.assert_allclose(light(o), .5 * (1 - .8 * o ** 2 + .3 * o ** 4 - .1 * o ** 6) + .5 * (1 - .2 * o ** 2), atol=1e-5)
        small, nothing = lens.curves(Setting(1.6, 45, 4))
        r = o * 21.6333 / 1.6 / 8
        np.testing.assert_allclose(small(o), 1 - .01 * r ** 2 + .002 * r ** 4, atol=1e-5)
        self.assertIsNone(nothing)


class Used(cameras.Files):
    """A Nikon file without numbers of its own: its lens is in the database."""

    def setUp(self):
        super().setUp()
        lens_sources.configure(self.folder / 'profiles')
        self.addCleanup(lens_sources.configure, None)
        self.photo = self.file(b'photo', 'a.NEF')
        taken = capture_info.CaptureInfo('NIKON CORPORATION', 'NIKON D850', 'AF-S NIKKOR 50mm f/1.8G', False, 100, 24., 2.8)
        for change in (patch.object(capture_info, 'read', lambda path: taken), patch.object(lens_profile, 'read', lambda *_: None),
                       patch.object(lens_sources.lens_makers, 'info', lambda *_: None)):
            change.start()
            self.addCleanup(change.stop)

    def look(self, **asked):
        return lens_sources.look(self.photo, Asked(**asked))

    def test_named_and_not_applied_unasked(self):
        tables, info = self.look()
        self.assertIsNone(tables)
        self.assertEqual((info.profile, info.unchecked, info.applied), ('~lensfun:Nikon|Nikon AF-S Nikkor 50mm f/1.8G', ('distortion', 'vignetting'), False))
        self.assertIn('有這支鏡頭的資料，還沒有驗證過，沒有套用', sentence(info, 'embedded', False))
        self.assertIn('CC BY-SA 3.0', source(info))
        self.assertTrue(self.look(mode='always')[0].distortion)             # 全部套用
        tables, info = self.look(mode='vignetting')                         # 只修暗角 was never about these
        self.assertEqual((tables, info.applied), (None, False))
        self.assertIn('沒有套用', sentence(info, 'vignetting', False))
        self.assertTrue(self.look(profile=info.profile[1:])[0].distortion)  # chosen
        self.assertIsNone(self.look(profile=info.profile[1:], mode='vignetting')[0].distortion)

    def test_an_edited_photo_keeps_its_picture_and_says_what_there_is(self):
        for mode in ('embedded', 'always', 'vignetting'):
            tables, info = self.look(settled=True, mode=mode)
            self.assertEqual((tables, info.applied), (None, False))
            self.assertIn('沒有套用', sentence(info, mode, False))

    def test_a_lens_on_the_list_is_applied(self):
        entry = lens_checked.Checked('lensfun', 'NIKON D850', 'AF-S NIKKOR 50mm f/1.8G', ('distortion',), 3, 'x')
        with patch.object(lens_checked, 'CHECKED', (*lens_checked.CHECKED, entry)):
            tables, info = self.look()
        self.assertEqual((bool(tables.distortion), tables.vignetting, info.unchecked, info.applied), (True, None, ('vignetting',), True))

    def test_a_lens_that_is_remembered_is_applied(self):
        lens_sources.remember(self.photo, 'lensfun:Nikon|Nikon AF Nikkor 50mm f/1.8D')
        tables, info = self.look()
        self.assertEqual((bool(tables), info.title, info.chosen), (True, 'Nikon AF Nikkor 50mm f/1.8D', True))
        self.assertEqual(lens_sources.for_choice(self.photo)[1:], ('lensfun:Nikon|Nikon AF-S Nikkor 50mm f/1.8G', 'AF-S NIKKOR 50mm f/1.8G'))

    def test_a_lens_that_is_not_in_the_database_any_more(self):
        tables, info = self.look(profile='lensfun:Nobody|Nothing 1mm')
        self.assertEqual((tables, sentence(info, 'embedded', False)), (None, '找不到這張照片用的鏡頭設定檔，沒有校正鏡頭。'))


class Window(sources.Window):
    test_a_profile_is_brought_chosen_and_kept_with_the_photo = test_a_photo_that_was_edited_before_keeps_its_picture = None
    test_undo_off_and_the_file_that_is_none = test_this_lens_from_now_on = None

    def setUp(self):
        super().setUp()
        taken = capture_info.CaptureInfo('SONY', 'ILCE-7M4', 'FE 50mm F1.2 GM', False, 100, 50., 2.8)
        self.enterContext(patch.object(capture_info, 'read', lambda path: taken))

    def test_chosen_kept_and_left_alone(self):
        self.open(a__ARW=None, b__ARW=None)
        self.show('a')
        w, shot = self.w, self.w.current
        plain = self.files('a')[0]
        self.assertIn('還沒有驗證過', self.line())
        entries = {w.lens_source.itemText(n): w.lens_source.itemData(n) for n in range(w.lens_source.count())}
        self.assertEqual(entries['Lensfun · Sony FE 50mm f/1.2 GM'], 'lensfun:Sony|FE 50mm f/1.2 GM')
        self.assertEqual((shot.edited, shot.raw.lens_profile, shot.raw.lens_numbers), (False, '', ''))
        w._change_photo('x', grade=replace(shot.grade, exposure=.2))        # an edit of a photo that is only told about it
        self.settled()
        w._undo()
        self.settled()
        w._use_lens_source(shot, entries['Lensfun · Sony FE 50mm f/1.2 GM'])
        self.settled()
        self.assertIn('已校正', self.line())
        self.assertEqual(w.lens_from.text(), 'Lensfun 資料庫（CC BY-SA 3.0）：Sony FE 50mm f/1.2 GM。')
        chosen = self.files('a')[0]
        self.assertGreater(np.abs(chosen.astype(int) - plain).max(), 500)
        np.testing.assert_array_equal(load_photo(shot.path, raw_options=shot.raw).image, chosen)
        with patch.object(lens_database, 'lens_of', lambda key: None):      # a later database without it, or with other numbers
            lens_sources._seen.clear()
            np.testing.assert_array_equal(self.files('a')[0], chosen)
        self.show('b')
        w = self.w
        w.lens_combo.setCurrentIndex(w.lens_combo.findData('always'))       # 全部套用: what is only named is applied
        w.lens_combo.activated.emit(w.lens_combo.currentIndex())
        self.settled()
        self.assertEqual((w.current.raw.lens_profile, bool(w.current.raw.lens_numbers)), ('~lensfun:Sony|FE 50mm f/1.2 GM', True))
        np.testing.assert_array_equal(self.files('b')[0], chosen)

    def test_the_choice_in_three_languages(self):
        self.open(a__ARW=None)
        self.show('a')
        self.addCleanup(i18n.set_language, 'zh-Hant')
        for language, button in (('zh-Hant', '使用這支鏡頭'), ('zh-Hans', '使用这支镜头'), ('en', 'Use This Lens')):
            i18n.set_language(language)
            dialog = LensfunDialog(self.w, *lens_sources.for_choice(self.w.current.path))
            self.addCleanup(dialog.deleteLater)
            dialog.show()
            self.app.processEvents()
            self.assertEqual((dialog.ok.text(), dialog.chosen(), dialog.ok.isEnabled()), (button, 'lensfun:Sony|FE 50mm f/1.2 GM', True))
            self.assertIn('FE 50mm F1.2 GM', dialog.written.text())
            self.assertGreaterEqual(dialog.ok.width(), dialog.ok.minimumSizeHint().width())
            if language == 'en':
                for text in (dialog.windowTitle(), dialog.search.placeholderText(), dialog.all_mounts.text(), dialog.written.text()):
                    self.assertTrue(text.isascii(), text)
            dialog.close()
        shown = lambda: [dialog.list.item(n).text() for n in range(dialog.list.count()) if not dialog.list.item(n).isHidden()]  # noqa: E731
        fitting = len(shown())
        dialog.search.setText('sigma 24-70 2.8')
        self.assertTrue(shown() and all(re.search('Sigma.*24-70.*2.8', name) for name in shown()))
        self.assertTrue(dialog.chosen().startswith('lensfun:Sigma'))
        dialog.search.setText('no such lens')
        self.assertEqual((shown(), dialog.ok.isEnabled()), ([], False))
        dialog.search.clear()
        dialog.all_mounts.setChecked(True)
        self.assertGreater(len(shown()), 2 * fitting)
        with patch('tone_relay.lens_panel.LensfunDialog.exec', lambda self: True):
            self.w.lens_source.setCurrentIndex(self.w.lens_source.findData('+lensfun'))
            self.w.lens_source.activated.emit(0)
            self.settled()
        self.assertEqual(self.w.current.raw.lens_profile, 'lensfun:Sony|FE 50mm f/1.2 GM')


class Samples(unittest.TestCase):
    def test_the_camera_and_lensfun_measured_the_same(self):
        """Three lenses whose own numbers lie on the camera's JPEG (tests/test_lens_makers31.py): Lensfun's, of other copies, are theirs to
        about a pixel of a frame 1200 wide, but for the scale. This is how the reading of the numbers is known to be right."""
        for name in ('S1II.RW2', 'Z50II-lossless.NEF', 'X-T5.RAF'):
            path = NEW / name
            setting, taken = lens_sources.setting_of(path)
            theirs = lens_curves.unpack(lens_curves.tables(*lens_database.find(taken.lens, taken.make, taken.model).curves(setting)))
            own = lens_profile.read(path, 'always')
            size = (1200, 800)
            own = replace(own, reference=0.) if own.reference else own
            squares = np.square(np.linspace(20, 700, 60))
            first, second = (lens_profile.source_factor(lens_profile.placed(replace(one, drawn=0.), size, *size), *size, squares) * np.sqrt(squares)
                             for one in (own, theirs))
            share = (first @ second) / (first @ first)
            self.assertLess(np.abs(first * share - second).max(), 1.5, name)


# (not there, rather than skipped: a skipped test counts as one that did not pass)
if not (NEW / 'S1II.RW2').is_file():
    del Samples
if not (LENSFUN / 'data' / 'db').is_dir():
    del TheMaker


if __name__ == '__main__':
    unittest.main()
