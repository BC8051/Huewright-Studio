"""3.2: lens numbers from elsewhere than the file: `.lcp` files the photographer brings along (lens_lcp, lens_sources).

What is applied unasked, that an edited photo keeps its picture whatever is brought along, remembered or thrown away later, and that
the window, the 100 % view, the file and the batch agree. The `.lcp` files are made here: none of a maker's or Adobe's is in the
repository."""
from dataclasses import replace
import json
import os
import unittest
from unittest.mock import patch
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402

from tone_relay import copy_settings, frame_change, lens_curves, lens_lcp, lens_profile, lens_sources  # noqa: E402
from tone_relay.edit_state import EditSettings, decode_state, encode_state, newer_features  # noqa: E402
from tone_relay.film_negative import Negative  # noqa: E402
from tone_relay.lens_curves import Setting  # noqa: E402
from tone_relay.lens_sources import Asked  # noqa: E402
from tone_relay.raw_engine import LEGACY, RawOptions  # noqa: E402
from tone_relay.same_scene import decode_digest  # noqa: E402
from tone_relay import capture_info, desktop  # noqa: E402
from tone_relay.batch import process_batch  # noqa: E402
from tone_relay.exports import Formats  # noqa: E402
from tone_relay.imaging import load_photo  # noqa: E402
import test_lens_canon_olympus32 as cameras  # noqa: E402
import test_lens_records31 as records  # noqa: E402

LENS = 'RF24-70mm F2.8 L IS USM'                # of the CR3 that is built here, whose own numbers nobody has checked
BENDS, LIGHT = (-.12, .05, -.01), (-.9, .4, -.1)
EDITED = EditSettings(grade=replace(EditSettings().grade, exposure=.5))


def lcp(entries, lens=LENS, title='Test 24-70', model='PerspectiveModel', raw='True'):
    """`entries`: dicts of camera, crop, focal, distance, aperture (as the file has it), bends, light, fx."""
    items = ''
    for entry in entries:
        entry = dict(camera='Canon EOS R99', crop=1, focal=50, distance=1000, aperture=2.970854, bends=BENDS, light=LIGHT, fx=None) | entry
        light = ''.join(f' stCamera:VignetteModelParam{n + 1}="{value}"' for n, value in enumerate(entry['light'] or ()))
        items += f"""<rdf:li><rdf:Description stCamera:Make="Canon" stCamera:Model="{entry['camera']}" stCamera:LensPrettyName="{lens}"
 stCamera:ProfileName="{title}" stCamera:SensorFormatFactor="{entry['crop']}" stCamera:ImageWidth="6000" stCamera:ImageLength="4000"
 stCamera:FocalLength="{entry['focal']}" stCamera:FocusDistance="{entry['distance']}" stCamera:ApertureValue="{entry['aperture']}"
 stCamera:CameraRawProfile="{raw}"><stCamera:{model}><rdf:Description stCamera:Version="2"
 {f'stCamera:FocalLengthX="{entry["fx"]}"' if entry['fx'] else ''}
 {''.join(f' stCamera:RadialDistortParam{n + 1}="{value}"' for n, value in enumerate(entry['bends']))}>
 {f'<stCamera:VignetteModel><rdf:Description{light}/></stCamera:VignetteModel>' if entry['light'] else ''}
 </rdf:Description></stCamera:{model}></rdf:Description></rdf:li>"""
    return f"""<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF
 xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about=""
 xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/" xmlns:stCamera="http://ns.adobe.com/photoshop/1.0/camera-profile">
 <photoshop:CameraProfiles><rdf:Seq>{items}</rdf:Seq></photoshop:CameraProfiles></rdf:Description></rdf:RDF></x:xmpmeta>""".encode()


def curve(numbers, r):
    return 1 + numbers[0] * r ** 2 + numbers[1] * r ** 4 + numbers[2] * r ** 6


class Reading(unittest.TestCase):
    def values(self, profile, setting, radii=np.linspace(0, 1, 11), camera='Canon EOS R99'):
        factor, light = profile.curves(setting, camera)
        return factor and factor(radii), light and light(radii), radii * setting.half

    def test_the_numbers(self):
        """The radius counts in focal lengths of the lens, or in what the file says is one."""
        profile = lens_lcp.read(lcp([{}]))
        self.assertEqual((profile.title, profile.lenses, profile.entries[0].aperture), ('Test 24-70', (LENS,), 2.8))
        self.assertTrue(profile.matches('Rf 24-70mm f/2.8L IS USM') and not profile.matches('RF24-105mm F4 L IS USM') and not profile.matches(''))
        for crop in (1, 1.6):
            factor, light, mm = self.values(profile, Setting(crop, 50, 2.8))
            np.testing.assert_allclose(factor, curve(BENDS, mm / 50), atol=1e-12)
            np.testing.assert_allclose(light, curve(LIGHT, mm / 50), atol=1e-12)
        factor, _, mm = self.values(lens_lcp.read(lcp([dict(fx=1.5)])), Setting(1, 50, 2.8))
        np.testing.assert_allclose(factor, curve(BENDS, mm / 54), atol=1e-4)            # 1.5 times the 36 mm of the sensor

    def test_between_focal_lengths_and_apertures(self):
        profile = lens_lcp.read(lcp([dict(focal=focal, aperture=aperture, bends=(focal / 1000, 0, 0), light=(-aperture / 10, 0, 0), distance=distance)
                                     for focal in (24, 70) for aperture in (2.970854, 6) for distance in (1, 100)]))
        factor, light, _ = self.values(profile, Setting(1, 47, 5.4))
        r = np.linspace(0, 1, 11) * Setting(1).half
        np.testing.assert_allclose(factor, 1 + .5 * .024 * (r / 24) ** 2 + .5 * .070 * (r / 70) ** 2, atol=1e-9)
        half = .5 * (1 - .2970854 * (r / 24) ** 2 + 1 - .6 * (r / 24) ** 2), .5 * (1 - .2970854 * (r / 70) ** 2 + 1 - .6 * (r / 70) ** 2)
        np.testing.assert_allclose(light, .5 * half[0] + .5 * half[1], atol=1e-3)
        for focal, end in ((14, 24), (200, 70)):                    # beyond the ends: the end
            np.testing.assert_allclose(self.values(profile, Setting(1, focal, 2.8))[0], 1 + end / 1000 * (r / end) ** 2, atol=1e-9)

    def test_which_camera_of_the_file(self):
        entries = [dict(camera='Full', crop=1, bends=(.01, 0, 0)), dict(camera='Small', crop=1.6, bends=(.02, 0, 0))]
        profile = lens_lcp.read(lcp(entries))
        for camera, crop, wanted in (('Full', 1.6, .01), ('Small', 1, .02), ('x', 1, .01), ('x', 1.5, .01), ('x', 1.6, .02), ('x', 2, .02)):
            self.assertEqual(profile._for(camera, crop)[0].bends[0], wanted, (camera, crop))
        self.assertEqual(lens_lcp.read(lcp(entries[1:]))._for('x', 1)[0].bends[0], .02)         # (only a smaller one: better than none)

    def test_apertures_in_either_form(self):
        apex = lens_lcp.read(lcp([dict(aperture=.970854), dict(aperture=4)], lens='X 50mm f/1.4'))
        plain = lens_lcp.read(lcp([dict(aperture=1.4), dict(aperture=4)], lens='X 50mm f/1.4'))
        self.assertEqual([entry.aperture for entry in apex.entries], [1.4, 4.])
        self.assertEqual([entry.aperture for entry in plain.entries], [1.4, 4.])

    def test_what_cannot_be_used_says_why(self):
        for data, said in ((b'', '這不是鏡頭設定檔'), (b'\x89PNG....', '這不是鏡頭設定檔'), (b'<a/>', '沒有可以使用'), (lcp([]), '沒有可以使用'),
                           (lcp([{}], model='FisheyeModel'), '魚眼'), (lcp([dict(focal=0)]), '沒有可以使用')):
            with self.assertRaisesRegex(lens_lcp.NotUsable, said):
                lens_lcp.read(data)
        bomb = b'<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa">' + b''.join(b'<!ENTITY %c "%s">' % (98 + n, b'&%c;' % (97 + n) * 10) for n in range(9)) + b']>'
        for data in (bomb + b'<x>&j;</x>', (bomb + b'<x/>').decode().encode('utf-16'), b' ' * (lens_lcp.LARGEST + 1)):
            with self.assertRaisesRegex(lens_lcp.NotUsable, '這不是鏡頭設定檔'):
                lens_lcp.read(data)
        rng = np.random.default_rng(5)
        whole = lcp([{}, dict(focal=70)])
        for _ in range(200):
            hurt = bytearray(whole)
            for at in rng.integers(0, len(hurt), 4):
                hurt[at] = rng.integers(32, 127)
            try:
                lens_lcp.read(bytes(hurt))
            except lens_lcp.NotUsable:
                pass


class Tables(unittest.TestCase):
    def test_the_text_keeps_the_numbers(self):
        factor, light = (lambda r: curve((-.08, .02, 0), r)), (lambda r: curve((-.5, .1, 0), r))
        text = lens_curves.tables(factor, light)
        self.assertLess(len(text), 500)
        self.assertTrue(lens_curves.pack_is_known(text) and lens_curves.pack_is_known(''))
        for size in ((6000, 4000), (4000, 6000), (1200, 800)):
            tables = lens_profile.placed(lens_curves.unpack(text), size, *size)
            half = np.hypot(*size) / 2 * lens_profile.CAMERA_FRAME
            radii = np.linspace(.05, .99, 30)
            drawn = lens_profile.source_factor(tables, *size, np.square(radii * half))
            smaller = lens_profile.scale(tables, *size)
            np.testing.assert_allclose(drawn / drawn[0], factor(radii / smaller) / factor(radii[0] / smaller), atol=2e-4)
            np.testing.assert_allclose(lens_profile._by_square(tables, tables.vignetting, 100., np.square(radii)), 100 * light(radii), atol=.03)

    def test_what_no_lens_does(self):
        self.assertEqual(lens_curves.tables(None, None), '')
        self.assertEqual(lens_curves.tables(np.ones_like, np.ones_like), '')
        self.assertEqual(lens_curves.tables(lambda r: 1 - 3 * r ** 2, lambda r: 1 - 2 * r ** 2), '')
        for bad in ('1|', '1|-|-|', '2|-|-', '1|1,2|-', None, 5, '1|' + ','.join(['99999'] * 32) + '|-'):
            self.assertIsNone(lens_curves.unpack(bad if isinstance(bad, str) else ''))


class Sources(cameras.Files):
    def setUp(self):
        super().setUp()
        lens_sources.configure(self.folder / 'profiles')
        self.addCleanup(lens_sources.configure, None)
        self.photo = self.file(cameras.canon(on=1), 'a.CR3')

    def bring(self, name='x.lcp', **options):
        return lens_sources.bring(self.file(lcp([{}], **options), name))[0]

    def look(self, path=None, **asked):
        return lens_sources.look(path or self.photo, Asked(**asked))

    def test_nothing_brought_changes_nothing(self):
        for mode in lens_profile.MODES:
            self.assertEqual(self.look(mode=mode)[0], lens_profile.read(self.photo, mode))
        self.assertEqual(self.look()[1].profile, '')
        self.assertFalse((self.folder / 'profiles').exists())

    def test_a_file_that_is_for_the_lens_is_used_for_new_photos_only(self):
        name = self.bring()
        tables, info = self.look()
        self.assertEqual((info.profile, info.title, info.lens, info.chosen, info.distortion, info.vignetting),
                         (f'~{name}', 'Test 24-70', LENS, False, True, True))
        self.assertTrue(tables.distortion and tables.vignetting)
        self.assertEqual(self.look(settled=True)[0], None)                  # an edited photo stays as it is
        self.assertEqual(self.look(settled=True)[1].profile, '')
        self.assertIsNone(self.look(mode='vignetting')[0].distortion)
        self.assertEqual(self.look(mode='off')[0], None)
        other = self.file(cameras.canon(lens='RF50mm F1.2 L USM'), 'b.CR3')
        self.assertEqual(self.look(other)[1].profile, '')
        # the camera had its own correction switched off: so is this one, unless it is asked for
        off = self.file(cameras.canon(on=0), 'c.CR3')
        self.assertEqual((self.look(off)[0].distortion, self.look(off)[1].off), (None, ('distortion',)))
        self.assertIsNotNone(self.look(off, mode='always')[0].distortion)
        self.assertIsNotNone(self.look(off, profile=name)[0].distortion)

    def test_numbers_in_the_file_that_were_checked_come_first(self):
        self.bring(lens='OLYMPUS M.17mm F1.2')
        checked = self.file(cameras.orf(), 'a.ORF')
        self.assertEqual((self.look(checked)[1].profile, self.look(checked)[1].maker), ('', 'Olympus'))
        self.bring('y.lcp', lens='OM 12-40mm F2.8 II')
        self.assertTrue(self.look(self.file(cameras.orf(lens='OM 12-40mm F2.8 II'), 'b.ORF'))[1].profile)

    def test_what_is_remembered_comes_before_all(self):
        name = self.bring(lens='Another lens')
        checked = self.file(cameras.orf(), 'a.ORF')
        self.assertEqual(self.look(checked)[1].profile, '')
        lens_sources.remember(checked, name)
        self.assertEqual(self.look(checked)[1].profile, f'~{name}')
        lens_sources.configure(self.folder / 'profiles')                    # the program is started again
        self.assertEqual(self.look(checked)[1].title, 'Test 24-70')
        lens_sources.remember(checked, '')
        self.assertEqual(self.look(checked)[1].profile, '')

    def test_a_lens_that_says_nothing_is_remembered_for_the_camera(self):
        silent, same = (self.file(cameras.canon(lens=''), f'{n}.CR3') for n in 'de')
        lens_sources.remember(silent, self.bring())
        self.assertTrue(self.look(same)[1].profile)
        self.assertFalse(self.look(self.file(cameras.canon(lens='', model='Canon EOS R98'), 'f.CR3'))[1].profile)

    def test_numbers_in_the_record_need_no_file(self):
        name = self.bring()
        tables, info = self.look(profile=name)
        lens_sources.configure(self.folder / 'elsewhere')                   # another computer, or the file was thrown away
        self.assertIsNone(self.look(profile=name)[0])
        kept, said = self.look(profile=name, numbers=info.numbers)
        self.assertEqual(kept, tables)
        self.assertEqual((said.title, said.distortion), ('', True))

    def test_damaged_choices_and_files(self):
        folder = self.folder / 'profiles'
        folder.mkdir()
        (folder / 'choices.json').write_text('[1, 2')
        (folder / 'broken.lcp').write_bytes(b'nothing')
        self.assertEqual(self.look()[1].profile, '')
        (folder / 'choices.json').write_text(json.dumps({'lens ' + lens_curves.plain(LENS): 'lcp:0123456789abcdef'}))
        lens_sources.configure(folder)
        self.assertEqual(self.look()[0], None)                              # (what is not there any more corrects nothing)


class Records(cameras.Files):
    def test_what_is_stored(self):
        data = json.loads(zlib.decompress(encode_state(EDITED, path=self.folder / 'a.JPG')))['settings']
        self.assertFalse({'lens_profile', 'lens_numbers', 'lens_settled'} & set(data['raw']) or 'lens_open' in data)
        text = lens_curves.tables(lambda r: 1 + .01 * r ** 2, None)
        state = replace(EDITED, raw=replace(LEGACY, lens_profile='~lcp:0123456789abcdef', lens_numbers=text, lens_settled=True))
        data = json.loads(zlib.decompress(encode_state(state, path=self.folder / 'a.NEF')))['settings']
        self.assertEqual((data['raw']['lens_numbers'], data['features'], data['frame']), (text, {'lens_profile': 1}, 2))
        self.assertEqual(newer_features(data), {})
        read = decode_state(encode_state(state, path=self.folder / 'a.NEF'), path=self.folder / 'a.NEF')
        self.assertEqual((read.raw, read.raw.lens_settled), (state.raw, True))
        self.assertNotEqual(decode_digest(state.raw, Negative()), decode_digest(LEGACY, Negative()))
        self.assertEqual(decode_digest(replace(LEGACY, lens_settled=True), Negative()), decode_digest(LEGACY, Negative()))
        self.assertEqual(replace(LEGACY, lens_settled=True), LEGACY)

    def test_an_edited_photo_is_settled_and_one_that_was_only_pasted_to_is_not_yet(self):
        path = self.folder / 'a.NEF'
        self.assertFalse(decode_state(encode_state(EditSettings(), path=path), path=path).raw.lens_settled)
        self.assertFalse(decode_state(encode_state(EDITED, path=path), path=path).raw.lens_settled)         # (never developed)
        seen = replace(EDITED, raw=replace(LEGACY, lens_settled=True))
        self.assertTrue(decode_state(encode_state(seen, path=path), path=path).raw.lens_settled)
        for frame in (1, 2):
            self.assertTrue(decode_state(cameras.aged(EDITED, frame), path=path).raw.lens_settled)          # (every one of 3.1)
        self.assertFalse(frame_change.lens_is_open(EDITED, self.folder / 'a.JPG'))

    def test_odd_values(self):
        payload = json.loads(zlib.decompress(encode_state(EDITED)))
        for profile, numbers, wanted in ((5, '', ('', '')), ('x' * 300, '', ('', '')), ('lcp:a', 'no numbers', ('lcp:a', '')), ('', '1|-|-', ('', ''))):
            payload['settings']['raw'].update(lens_profile=profile, lens_numbers=numbers)
            raw = decode_state(zlib.compress(json.dumps(payload).encode())).raw
            self.assertEqual((raw.lens_profile, raw.lens_numbers), wanted)
        with self.assertRaises(ValueError):
            RawOptions(lens_numbers='1|x')

    def test_what_goes_along_when_settings_are_pasted(self):
        """A source that was chosen does, without its numbers: they are of another focal length. One that was found does not."""
        text = lens_curves.tables(lambda r: 1 + .01 * r ** 2, None)
        target = replace(EDITED, raw=replace(LEGACY, lens_profile='~lcp:b', lens_numbers=text))
        for profile, wanted in (('lcp:a', ('lcp:a', '')), ('~lcp:a', ('~lcp:b', text)), ('', ('~lcp:b', text))):
            source = replace(EDITED, raw=replace(LEGACY, lens_profile=profile, lens_numbers=text if profile else ''))
            raw = copy_settings.chosen(source, target, {'detail'})['raw']
            self.assertEqual((raw.lens_profile, raw.lens_numbers), wanted, profile)
        self.assertEqual(copy_settings.modified(EditSettings(raw=target.raw)), frozenset())
        self.assertEqual(copy_settings.modified(EditSettings(raw=replace(LEGACY, lens_profile='lcp:a'))), {'detail'})


class Window(records.Window):
    """RAW files whose maker's numbers are not read, all taken with one lens."""

    def setUp(self):
        super().setUp()
        taken = capture_info.CaptureInfo('SONY', 'ILCE-7M4', 'Test 50mm F1.4', False, 100, 50., 2.8)
        for change in (patch.object(records.lens_makers, 'info', lambda path, known=None: None), patch.object(lens_profile, 'read', lambda *_: None),
                       patch.object(capture_info, 'read', lambda path: taken)):
            change.start()
            self.addCleanup(change.stop)
        self.addCleanup(lens_sources.configure, None)
        self.profile = self.root / 'mine.lcp'
        self.profile.write_bytes(lcp([{}], lens='Test 50mm F1.4', title='My 50 mm'))

    def bring(self):
        self.w._take_lens_profile(self.w.current, self.profile)
        self.settled()

    def files(self, *names):
        """The exported pictures of these photos, as the batch makes them."""
        done = process_batch([self.w._snapshot(self.shot(name)) for name in names], None, destination=self.root, suffix='_x', formats=Formats(tiff=True))
        found = []
        for one in done:
            self.assertEqual(one.problems, [])
            found.append(load_photo(one.outputs[0]).image)
            one.outputs[0].unlink()
        return found

    def test_a_profile_is_brought_chosen_and_kept_with_the_photo(self):
        self.open(a__ARW=None, b__ARW=None)
        self.show('a')
        w, shot = self.w, self.w.current
        self.assertEqual([w.lens_source.itemData(n) for n in range(w.lens_source.count())], ['', '+lensfun', '+lcp'])
        self.assertFalse(w.lens_from.isVisibleTo(w.lens_from.parentWidget()) or not w.lens_remember.isHidden())
        plain = self.files('a')[0]
        self.bring()
        self.assertTrue(shot.raw.lens_profile.startswith('lcp:') and shot.raw.lens_numbers and shot.edited)
        self.assertEqual((w.lens_source.currentText(), self.line(), w.lens_from.text()),
                         ('My 50 mm', 'Test 50mm F1.4：已校正暗角與變形。', '數值來自你的設定檔「My 50 mm」。'))
        chosen, unopened = self.files('a', 'b')         # (b was never opened, and nobody has edited it: the lens is the same)
        self.assertGreater(np.abs(chosen.astype(int) - plain).max(), 2000)
        np.testing.assert_array_equal(unopened, chosen)
        np.testing.assert_array_equal(load_photo(shot.path, raw_options=shot.raw).image, chosen)
        self.show('b')                                  # and in the window it is no edit
        self.assertEqual((self.w.current.edited, self.w.current.raw.lens_profile[:5], w.lens_source.currentData()), (False, '~lcp:', ''))
        self.assertEqual(self.w.current.raw.lens_numbers, shot.raw.lens_numbers)
        # the file is thrown away, the program started again: the edited photo is what it was, the other one as if nothing had been
        self.close_window()
        for path in (self.root / 'data' / 'lens-profiles').iterdir():
            path.unlink()
        self.open_again()
        self.show('a')
        self.assertEqual((self.line(), self.w.lens_from.text()), ('Test 50mm F1.4：已校正暗角與變形。', '數值存在這張照片的編輯裡。'))
        again, untouched = self.files('a', 'b')
        np.testing.assert_array_equal(again, chosen)
        np.testing.assert_array_equal(untouched, plain)

    def open_again(self):
        from PySide6.QtCore import QSettings
        self.w = desktop.MainWindow(settings=QSettings(str(self.root / 'preferences.ini'), QSettings.Format.IniFormat), data_dir=self.root / 'data')
        self.w.catalog = records.EditStore(self.root / 'catalog.sqlite3')
        self.w._alert = lambda *said: self.alerts.append(said)
        self.w.show()
        self.w.browse_folder(self.photos)
        self.wait(lambda: len(self.w.photos) == 2, 'folder')

    def test_a_photo_that_was_edited_before_keeps_its_picture(self):
        self.open(a__ARW=None, b__ARW=None)
        self.show('a')
        self.w._change_photo('x', grade=replace(self.w.current.grade, exposure=.4))
        self.settled()
        before = self.files('a')[0]
        self.show('b')
        self.bring()
        self.show('a')
        self.assertEqual((self.w.current.raw.lens_profile, self.w.lens_from.isHidden()), ('', True))
        np.testing.assert_array_equal(self.files('a')[0], before)
        self.close_window()
        self.open_again()
        np.testing.assert_array_equal(self.files('a')[0], before)
        self.show('a')
        self.assertEqual(self.w.current.raw.lens_profile, '')
        self.w._use_lens_source(self.w.current, next(iter(lens_sources.known())))       # asked for, it is corrected
        self.settled()
        self.assertGreater(np.abs(self.files('a')[0].astype(int) - before).max(), 2000)

    def test_undo_off_and_the_file_that_is_none(self):
        self.open(a__ARW=None)
        self.show('a')
        w, shot = self.w, self.w.current
        self.bring()
        name = shot.raw.lens_profile
        w._undo()
        self.settled()
        self.assertEqual((shot.raw.lens_profile[:1], w.lens_source.currentData()), ('~', ''))   # back to 自動, which finds it by itself
        self.choose('off')
        self.assertEqual(self.line(), 'Test 50mm F1.4：檔案有暗角與變形的資料，沒有套用。'.replace('檔案有', '有'))
        w._use_lens_source(shot, name)
        self.settled()
        self.assertEqual((shot.raw.lens_correction, shot.raw.lens_profile), ('embedded', name))
        (self.root / 'no.lcp').write_text('nothing')
        w._take_lens_profile(shot, self.root / 'no.lcp')
        self.settled()
        self.assertEqual(self.alerts[-1], ('無法匯入鏡頭設定檔', '這不是鏡頭設定檔（.lcp）。'))
        self.assertEqual(shot.raw.lens_profile, name)

    def test_this_lens_from_now_on(self):
        self.profile.write_bytes(lcp([{}], lens='Another lens', title='Another'))
        self.open(a__ARW=None, b__ARW=None)
        self.show('a')
        w = self.w
        self.bring()
        self.assertFalse(w.lens_remember.isHidden() or w.lens_remember.isChecked())
        w.lens_remember.click()
        self.settled()
        w._sync()
        self.assertTrue(w.lens_remember.isChecked())
        self.show('b')
        self.assertEqual((w.current.raw.lens_profile[:5], w.current.edited, w.lens_from.text()), ('~lcp:', False, '數值來自你的設定檔「Another」。'))


if __name__ == '__main__':
    unittest.main()
