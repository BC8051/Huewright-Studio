"""Huewright 3.1: a photo that was edited before its lens could be corrected keeps its picture.

Up to 3.0.1 every RAW record says `lens_correction: embedded`, also for the files of Sony, Nikon and Panasonic, where that
had no effect. 3.1 reads the lens data of these files too, and the correction moves the picture by up to a twentieth of the
frame. An edited photo of 3.0.1 is therefore read as "off" (`frame_change.keep_lens`), an unedited one gets the correction.

The records in fixtures/records-before-31.json are written by the released 3.0.1 and 3.0.0. What a file carries is played by
`fake_info`: the reading of the files has tests of its own. With TR_RELEASED=<the 3.0.1 source tree> that version also reads
what this one writes.
"""
from base64 import b64decode, b64encode
from contextlib import closing
from dataclasses import fields, replace
from hashlib import sha1
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep, time_ns
import unittest
from unittest.mock import patch
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QStyle, QStyleOptionComboBox  # noqa: E402

from tone_relay import adobe, copy_settings, desktop, edit_state, frame_change, imaging, lens_makers, lens_sources, same_scene  # noqa: E402
from tone_relay.edit_state import EditSettings, EditStore, decode_state, encode_state, file_signature, look_digest  # noqa: E402
from tone_relay.film_negative import Negative  # noqa: E402
from tone_relay.i18n import set_language, tr  # noqa: E402
from tone_relay.imaging import LightMask, Optics  # noqa: E402
from tone_relay.lens_makers import LensInfo  # noqa: E402
from tone_relay.lens_notes import sentence  # noqa: E402
from tone_relay.raw_engine import LEGACY  # noqa: E402
from tone_relay.retouch import Retouch, Stroke  # noqa: E402
from tone_relay.tool_search import matching_tools  # noqa: E402
from synthetic_raw301 import jpeg_of, mosaic, scene, write_raw  # noqa: E402

FIXTURE = json.loads((Path(__file__).parent / 'fixtures' / 'records-before-31.json').read_text(encoding='utf-8'))
RELEASED = Path(os.environ.get('TR_RELEASED', '/nonexistent'))
EDITED = sorted(set(FIXTURE['3.0.1']) - {'plain', 'off'})
CORRECTED = 'a.ARW', 'a.NEF', 'a.RW2', 'a.CR3', 'a.ORF'        # files whose lens is corrected since 3.1; the last two since 3.2
AS_BEFORE = 'a.RAF', 'a.CR2', 'a.JPG', 'a.dng', 'a.tif', 'a.PEF'
PLAIN = EditSettings()
MASKS = Optics(masks=(LightMask('radial', (.4, .4), (.7, .7), .5),))


def record(name, version='3.0.1'):
    return b64decode(FIXTURE[version][name]['record'])


def of_its_text(name):
    """In place of the SHA-1 in `look_digest`: of the text before it was compressed, and what follows it. The compressed
    bytes, and with them the names of kept thumbnails, are others with another zlib (the fixture was made with zlib-ng)."""
    unpacker = zlib.decompressobj()
    return sha1(unpacker.decompress(name) + unpacker.unused_data)


def settings_in(encoded):
    return json.loads(zlib.decompress(encoded))['settings']


def aged(state, frame=1):
    """The settings as 3.0.1 (`frame` 1) or 3.0.0 (None) would have stored them."""
    data = json.loads(zlib.decompress(encode_state(state, frame=False)))
    if frame:
        data['settings']['frame'] = frame
    return zlib.compress(json.dumps(data, separators=(',', ':')).encode(), 3)


def fake_info(path, known=None):
    """`bare`: a RAW without lens data; `half`: the camera had the distortion switched off."""
    path = Path(path)
    maker = {'.arw': 'Sony', '.nef': 'Nikon', '.rw2': 'Panasonic', '.raf': 'Fujifilm'}.get(path.suffix.lower())
    if maker is None or 'bare' in path.name:
        return None
    return LensInfo(maker, 'FE 35mm F1.8', True, True, ('distortion',) if 'half' in path.name else ())


def lens(state):
    return state.raw.lens_correction, state.lens_kept


def otherwise_equal(state, other):
    """Whether two settings are the same but for the lens correction."""
    return frame_change.with_lens(state, 'embedded').says_the_same(frame_change.with_lens(other, 'embedded'))


def paired(raw=LEGACY, negative=Negative()):
    """A same-scene match and its evidence, made with these develop settings."""
    axis = np.linspace(0, 1, 33, dtype=np.float32)
    cube = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), -1) ** 1.1
    route = same_scene.Route('same-scene-paired', cube.astype(np.float32),
                             (dict(index=0, weight=1., kind='same-scene'),), ())
    pixels = np.zeros((16, 16, 3), np.uint16)
    return dict(match=same_scene.make_match(route), fitted_mode='scene',
                match_p1=same_scene.record(route, pixels, same_scene.decode_digest(raw, negative), 'a' * 64))


def refused(state):
    return same_scene.problem(state.match_p1, state.match, decode=same_scene.decode_digest(state.raw, state.negative))


class Files(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        asked = patch.object(lens_makers, 'info', side_effect=fake_info)
        self.info = asked.start()
        self.addCleanup(asked.stop)
        for name in (*CORRECTED, *AS_BEFORE):
            self.file(name)

    def file(self, name):
        path = self.root / name
        path.write_bytes(b'photo ' + name.encode())
        return path


class Reading(Files):
    def test_the_fixture_is_what_3_0_1_writes(self):
        for name in FIXTURE['3.0.1']:
            stored = settings_in(record(name))
            self.assertEqual((stored['frame'], 'lens_kept' in stored), (1, False))
            self.assertEqual(settings_in(aged(decode_state(record(name)))), stored, name)
            self.assertNotIn('frame', settings_in(record(name, '3.0.0')) if name in FIXTURE['3.0.0'] else {})

    def test_an_edited_photo_keeps_its_picture(self):
        for version, names in (('3.0.1', EDITED), ('3.0.0', ('exposure', 'mask'))):
            for name in names:
                before = decode_state(record(name, version))
                for file in CORRECTED:
                    with self.subTest(version=version, name=name, file=file):
                        state = decode_state(record(name, version), path=self.root / file)
                        self.assertEqual(lens(state), ('off', True))
                        self.assertTrue(otherwise_equal(state, before))

    def test_what_nobody_edited_gets_the_correction(self):
        for version in ('3.0.1', '3.0.0'):
            for file in (*CORRECTED, *AS_BEFORE):
                state = decode_state(record('plain', version), path=self.root / file)
                self.assertEqual(lens(state), ('embedded', False), file)
                self.assertFalse(copy_settings.modified(state))
        self.info.assert_not_called()               # (a folder of thousands of photos: their files are not opened)

    def test_files_that_are_developed_as_before_keep_their_record(self):
        for name in EDITED:
            before = decode_state(record(name))
            for file in AS_BEFORE:
                state = decode_state(record(name), path=self.root / file)
                self.assertEqual(lens(state), lens(before), (name, file))
                self.assertTrue(state.says_the_same(before))
        self.info.assert_not_called()

    def test_one_that_was_switched_off_stays_so_and_is_no_kept_one(self):
        state = decode_state(record('off'), path=self.root / 'a.ARW')
        self.assertEqual(lens(state), ('off', False))
        self.info.assert_not_called()

    def test_a_record_of_this_version_says_what_it_says(self):
        for mode in ('embedded', 'always', 'vignetting', 'off'):
            state = replace(PLAIN, grade=replace(PLAIN.grade, exposure=.5), raw=replace(LEGACY, lens_correction=mode))
            for file in ('a.ARW', 'a.RAF'):
                self.assertEqual(lens(decode_state(encode_state(state), path=self.root / file)), (mode, False))
        self.info.assert_not_called()

    def test_written_again_it_has_the_new_mark_and_is_not_asked_about(self):
        path = self.root / 'a.ARW'
        state = decode_state(record('exposure'), path=path)
        stored = encode_state(state)
        self.assertEqual([settings_in(stored)[name] for name in ('frame', 'lens_kept')], [2, True])
        self.assertEqual(settings_in(stored)['raw']['lens_correction'], 'off')
        self.info.reset_mock()
        again = decode_state(stored, path=path)
        self.assertEqual(lens(again), ('off', True))
        self.assertEqual(encode_state(again), stored)
        self.info.assert_not_called()

    def test_the_note_that_it_was_kept_belongs_to_off(self):
        on = replace(PLAIN, raw=replace(LEGACY, lens_correction='always'), lens_kept=True)
        self.assertNotIn('lens_kept', settings_in(encode_state(on)))
        data = json.loads(zlib.decompress(encode_state(on)))
        for odd in (True, 'yes'):
            data['settings']['lens_kept'] = odd
            self.assertEqual(lens(decode_state(zlib.compress(json.dumps(data).encode()))), ('always', False))

    def test_a_record_of_3_0_1_does_not_go_through_the_change_of_the_frame(self):
        with patch.object(frame_change, 'carry_over', side_effect=lambda state, path: state) as carried:
            decode_state(record('mask'), path=self.root / 'a.ARW')
            carried.assert_not_called()
            state = decode_state(record('mask', '3.0.0'), path=self.root / 'a.ARW')
            carried.assert_called_once()
        self.assertEqual(lens(state), ('off', True))

    def test_a_record_of_a_later_version_is_announced(self):
        for frame, said in ((None, {}), (1, {}), (2, {}), (3, {}), (4, {'frame': 4})):
            notes = {}
            state = decode_state(aged(decode_state(record('exposure')), frame), notes, self.root / 'a.RAF')
            self.assertEqual((notes, state.grade.exposure), (said, .5), frame)

    def test_no_file_is_opened_for_it(self):
        """Up to 9b02157 every edited RAW was opened, some twenty reads: a folder of 1500 of them on a drive with 2 ms per
        access took 89 s in place of 19, every time it was opened."""
        with patch('builtins.open', side_effect=AssertionError('opened')), patch('io.open', side_effect=AssertionError('opened')):
            for name in ('exposure', 'crop', 'white'):
                for file in ('a.NEF', 'bare.ARW', 'not-there.ARW'):
                    self.assertEqual(lens(decode_state(record(name), path=self.root / file)), ('off', True), (name, file))
        self.info.assert_not_called()


class Catalog(Files):
    def store(self):
        return EditStore(self.root / 'data' / 'c.sqlite3')

    def put(self, store, path, encoded, revision=None):
        """The row 3.0.1 would have written."""
        store.save_many([(path, file_signature(path), revision or time_ns(), PLAIN)])
        with closing(sqlite3.connect(store.location)) as db, db:
            db.execute('UPDATE edits SET state = ? WHERE path = ?', (encoded, str(path)))

    def test_a_folder(self):
        store = self.store()
        for number, name in enumerate((*CORRECTED, *AS_BEFORE)):
            self.put(store, self.root / name, record(EDITED[number % len(EDITED)]))
        fresh = self.file('plain.ARW')
        self.put(store, fresh, record('plain'))
        read = store.read_many([fresh, *(self.root / name for name in (*CORRECTED, *AS_BEFORE))])
        for name in CORRECTED:
            self.assertEqual(lens(read[self.root / name]), ('off', True))
        for name in AS_BEFORE:
            self.assertFalse(read[self.root / name].lens_kept)
        self.assertEqual(lens(read[fresh]), ('embedded', False))
        # stored again: the new mark, and the same settings
        path = self.root / 'a.ARW'
        store.save_many([(path, file_signature(path), time_ns(), read[path])])
        with closing(sqlite3.connect(store.location)) as db:
            row, = db.execute('SELECT state FROM edits WHERE path = ?', (str(path),)).fetchone()
        self.assertEqual((settings_in(row)['frame'], settings_in(row)['raw']['lens_correction']), (2, 'off'))
        self.assertTrue(store.read_many([path])[path].says_the_same(read[path]))

    def test_a_rating_alone_is_no_edit(self):
        store, path = self.store(), self.root / 'a.ARW'
        store.save_many([], marks=[(path, file_signature(path), time_ns(), edit_state.CatalogMark(5, 'x', 1))])
        self.assertEqual(store.read_many([path]), {})
        self.put(store, path, record('plain'))
        self.assertEqual(lens(store.read_many([path])[path]), ('embedded', False))

    def test_a_renamed_photo_and_its_way_back(self):
        store, path = self.store(), self.root / 'a.ARW'
        self.put(store, path, record('crop'))
        target = self.root / 'b.ARW'
        os.rename(path, target)
        found, unsure = store.find_moved({target: file_signature(target)})
        self.assertEqual((unsure, lens(found[target].state)), (0, ('off', True)))
        store.save_many([(target, file_signature(target), time_ns(), found[target].state)])
        store.note_moved({str(path): target})
        self.assertEqual(lens(store.read_many([target])[target]), ('off', True))
        # Back under its first name: that record is in the words of 3.0.1, and says the same.
        os.rename(target, path)
        self.assertEqual(store.find_moved({}, back={path: file_signature(path)}), ({}, 0))
        self.assertEqual(lens(store.read_many([path])[path]), ('off', True))

    def test_a_file_that_was_changed_since(self):
        store, path = self.store(), self.root / 'a.ARW'
        self.put(store, path, record('exposure'))
        path.write_bytes(b'another program wrote a keyword into it')
        self.assertEqual(store.read_many([path]), {})
        self.assertEqual(lens(store.read_changed([path])[path]), ('off', True))


class Xmp(Files):
    def beside(self, path, encoded):
        with patch.object(adobe, 'encode_state', lambda state, path=None: encoded):
            adobe.save_raw_sidecar(path, decode_state(encoded))
        return adobe.sidecar_path(path)

    def test_every_way_a_packet_is_read(self):
        for name, expected in (('exposure', ('off', True)), ('plain', ('embedded', False))):
            path = self.root / 'a.ARW'
            packet = self.beside(path, record(name)).read_bytes()
            for state in (adobe.read_photo_settings(path), adobe.later_sidecar_settings(path, 1),
                          adobe.packet_settings(packet, path)):
                self.assertEqual(lens(state), expected)
            adobe.save_raw_sidecar(path, adobe.read_photo_settings(path))
            self.assertEqual(lens(adobe.read_photo_settings(path)), expected)
        path = self.root / 'a.RAF'
        self.beside(path, record('exposure'))
        self.assertEqual(lens(adobe.read_photo_settings(path)), ('embedded', False))

    def test_the_catalog_and_the_xmp_say_the_same(self):
        """Else the window asked which of the two to keep, for a photo nothing had changed in."""
        path = self.root / 'a.ARW'
        self.beside(path, record('exposure'))
        mine = decode_state(record('exposure'), path=path)
        self.assertTrue(adobe.later_sidecar_settings(path, 1).says_the_same(mine))
        chosen_off = replace(mine, lens_kept=False)             # (as 3.0.1 stores it again)
        self.assertTrue(chosen_off.says_the_same(mine))

    def test_changes_of_another_program_beside_an_unedited_record(self):
        path = self.root / 'a.ARW'
        sidecar = self.beside(path, record('plain'))
        text = sidecar.read_text(encoding='utf-8')
        tag = 'Exposure2012="0"'
        self.assertIn(tag, text)
        sidecar.write_text(text.replace(tag, 'Exposure2012="1.5"'), encoding='utf-8')
        state = adobe.read_photo_settings(path)
        self.assertAlmostEqual(state.grade.exposure, 1.5)
        self.assertEqual(lens(state), ('off', True))

    def test_settings_of_adobe_alone_are_no_edits_of_ours(self):
        path = self.root / 'a.ARW'
        sidecar = self.beside(path, record('exposure'))
        root = adobe.ET.fromstring(sidecar.read_bytes())
        for name in ('State', 'Kind'):
            adobe._description(root).attrib.pop(adobe.ns(adobe.STATE_NS, name))
        sidecar.write_bytes(adobe.ET.tostring(root))
        state = adobe.read_photo_settings(path)
        self.assertAlmostEqual(state.grade.exposure, .5)
        self.assertEqual(lens(state), ('embedded', False))


class KeptWithTheEdit(Files):
    """What is stored beside the edits, under a name taken from the develop settings."""

    def test_a_match_holds_as_before(self):
        path = self.root / 'a.ARW'
        for mode in ('embedded', 'vignetting'):
            raw = replace(LEGACY, lens_correction=mode)
            state = decode_state(aged(replace(PLAIN, raw=raw, **paired(raw))), path=path)
            self.assertEqual(lens(state), ('off', True))
            self.assertIsNone(refused(state))
            self.assertIsNone(refused(decode_state(encode_state(state), path=path)))
            changed = replace(state, raw=replace(state.raw, lens_correction='embedded'))
            self.assertEqual(refused(changed), 'decode-changed')        # (switched on by hand: another picture)

    def test_one_that_was_refused_still_is(self):
        off = replace(LEGACY, lens_correction='off')
        for made_with in (off, replace(LEGACY, sharpen=1.)):
            before = replace(PLAIN, **paired(made_with))
            self.assertEqual(refused(before), 'decode-changed')
            self.assertEqual(refused(decode_state(aged(before), path=self.root / 'a.ARW')), 'decode-changed')

    def test_other_files_keep_the_evidence_as_it_is(self):
        before = replace(PLAIN, **paired())
        for file in ('a.RAF', 'a.CR2', 'a.PEF'):
            state = decode_state(aged(before), path=self.root / file)
            self.assertEqual(state.match_p1, decode_state(aged(before)).match_p1)
            self.assertIsNone(refused(state))

    def test_the_thumbnail_of_an_edited_photo_is_found_again(self):
        for file in (*CORRECTED, 'a.RAF', 'bare.ARW', 'a.ORF'):
            path = self.root / file
            with patch.object(edit_state.cameras, 'renewed', return_value=''), \
                    patch.object(edit_state, 'sha1', of_its_text):
                for name in set(EDITED) - {'vignetting'}:
                    state = decode_state(record(name), path=path)
                    self.assertEqual(look_digest(state, path), FIXTURE['3.0.1'][name]['look'], (file, name))
                matched = replace(PLAIN, **paired())
                self.assertEqual(look_digest(decode_state(aged(matched), path=path), path), look_digest(matched))

    def test_the_picture_kept_without_the_correction_is_not_shown_for_one_with_it(self):
        path, before = self.root / 'a.ARW', decode_state(record('exposure'))
        with patch.object(edit_state.cameras, 'renewed', return_value=''), \
                patch.object(edit_state, 'sha1', of_its_text):
            names = {mode: look_digest(replace(before, raw=replace(LEGACY, lens_correction=mode)), path)
                     for mode in ('embedded', 'always', 'vignetting', 'off')}
        self.assertEqual(names['off'], FIXTURE['3.0.1']['exposure']['look'])
        self.assertEqual(len(set(names.values())), 4)

    def test_the_name_says_nothing_of_who_switched_it_off(self):
        state = decode_state(record('exposure'), path=self.root / 'a.ARW')
        self.assertEqual(look_digest(state), look_digest(replace(state, lens_kept=False)))
        self.assertNotIn('lens_kept', settings_in(encode_state(state, frame=False)))

    def test_results_of_the_ai_noise_reduction_do_not_depend_on_the_lens(self):
        """They are of the frame before the lens step, and named by what that frame depends on."""
        seen = []
        path = write_raw(self.root / 'raw.ARW', model='ILCE-7M4', sensor=mosaic(scene(480, 320)))
        with patch.object(imaging.raw_denoise, 'available', return_value=True), \
                patch.object(imaging.raw_denoise, 'cache_key', side_effect=lambda _path, **more: seen.append(more) or 'k'), \
                patch.object(imaging, 'develop_camera_raw', return_value=np.zeros((160, 240, 3), np.uint16)):
            for mode in ('embedded', 'off'):
                imaging.load_photo(path, 200, raw_options=replace(LEGACY, ai_denoise=.5, lens_correction=mode))
        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[0], seen[1])


class Copying(Files):
    def paste(self, source, target, groups=copy_settings.DEFAULT):
        return replace(target, **copy_settings.chosen(source, target, groups))

    def setUp(self):
        super().setUp()
        self.kept = decode_state(record('exposure'), path=self.root / 'a.ARW')
        self.fresh = replace(PLAIN, grade=replace(PLAIN.grade, contrast=.3), raw=replace(LEGACY, sharpen=.9))

    def test_the_groups_are_complete(self):
        self.assertEqual(copy_settings.complete(), [])
        self.assertIn('lens_kept', [item.name for item in fields(desktop.Edit)])

    def test_an_older_photo_does_not_switch_the_correction_of_others_off(self):
        for mode in ('embedded', 'always', 'vignetting', 'off'):
            target = replace(self.fresh, raw=replace(self.fresh.raw, lens_correction=mode))
            for groups in (copy_settings.DEFAULT, copy_settings.IDS):
                got = self.paste(self.kept, target, groups)
                self.assertEqual(lens(got), (mode, False))
                self.assertEqual((got.grade.exposure, got.raw.sharpen), (.5, LEGACY.sharpen))   # (all else is copied)

    def test_between_two_older_photos_nothing_moves(self):
        other = decode_state(record('mask'), path=self.root / 'a.NEF')
        self.assertEqual(lens(self.paste(self.kept, other, copy_settings.IDS)), ('off', True))

    def test_without_the_detail_group_the_correction_is_not_touched(self):
        groups = copy_settings.DEFAULT - {'detail'}
        self.assertEqual(lens(self.paste(self.kept, self.fresh, groups)), ('embedded', False))
        self.assertEqual(lens(self.paste(self.fresh, self.kept, groups)), ('off', True))

    def test_a_mode_somebody_chose_goes_along(self):
        for mode in ('always', 'vignetting', 'off'):
            source = replace(self.fresh, raw=replace(LEGACY, lens_correction=mode))
            for target in (self.fresh, self.kept, decode_state(record('mask'), path=self.root / 'a.ARW')):
                self.assertEqual(lens(self.paste(source, target)), (mode, False))

    def test_the_correction_every_photo_starts_with_does_not_move_what_was_placed(self):
        path = self.root / 'a.ARW'
        for name, stays in (('mask', True), ('stroke', True), ('crop', True), ('exposure', False), ('white', False)):
            target = decode_state(record(name), path=path)
            self.assertEqual(lens(self.paste(self.fresh, target)), ('off', True) if stays else ('embedded', False), name)
            # What was placed is replaced as well: nothing of it is left on the former picture.
            self.assertEqual(lens(self.paste(self.fresh, target, copy_settings.IDS)), ('embedded', False), name)

    def test_what_counts_as_modified(self):
        self.assertEqual(copy_settings.modified(self.kept), {'tone', 'detail'})     # (the badge: it is not as a new one)
        self.assertEqual(copy_settings.own_changes(self.kept), {'tone'})            # (nobody changed its develop)
        chosen = replace(self.kept, lens_kept=False)
        self.assertEqual(copy_settings.own_changes(chosen), {'tone', 'detail'})


class Developing(Files):
    def test_the_mode_reaches_the_reading_for_every_raw_but_a_dng(self):
        sensor = mosaic(scene(480, 320))
        for file, make, model in (('x.ARW', 'SONY', 'ILCE-7M4'), ('x.NEF', 'NIKON CORPORATION', 'NIKON Z 6_2'),
                                  ('x.dng', 'SONY', 'ILCE-7M4')):
            path = write_raw(self.root / file, make, model, sensor=sensor)
            for mode in ('embedded', 'always', 'vignetting', 'off'):
                with patch.object(lens_sources.lens_profile, 'read', return_value=None) as read:
                    photo = imaging.load_photo(path, 200, raw_options=replace(LEGACY, lens_correction=mode))
                if file == 'x.dng':
                    read.assert_not_called()
                    self.assertIsNone(photo.lens)
                else:
                    read.assert_called_once_with(path, mode, LEGACY.lens_known)
                    self.assertEqual(photo.lens, replace(fake_info(path), applied=False))       # (it read nothing)

    def test_a_jpeg_has_nothing_to_say(self):
        path = self.root / 'photo.JPG'
        path.write_bytes(jpeg_of(scene(480, 320)))
        with patch.object(lens_sources.lens_profile, 'read') as read:
            self.assertIsNone(imaging.load_photo(path, 200).lens)
        read.assert_not_called()


class Sentence(unittest.TestCase):
    """The line under 鏡頭校正."""
    ALL = '全部套用（含相機關閉的）', '全部应用（含相机关闭的）', 'All of it (even if off)'

    def setUp(self):
        self.addCleanup(set_language, 'zh-Hant')

    def said(self, info, mode='embedded', kept=False):
        text = sentence(info, mode, kept)
        result = []
        for code in ('zh-Hant', 'zh-Hans', 'en'):
            set_language(code)
            result.append(tr(text))
        set_language('zh-Hant')
        return tuple(result)

    def test_what_is_corrected(self):
        info = LensInfo('Sony', 'FE 35mm F1.8', True, True)
        both = ('FE 35mm F1.8：已校正暗角與變形。', 'FE 35mm F1.8：已校正暗角与畸变。',
                'FE 35mm F1.8: vignetting and distortion corrected.')
        self.assertEqual((self.said(info), self.said(info, 'always')), (both, both))
        self.assertEqual(self.said(info, 'vignetting'), ('FE 35mm F1.8：已校正暗角。', 'FE 35mm F1.8：已校正暗角。',
                                                         'FE 35mm F1.8: vignetting corrected.'))
        self.assertEqual(self.said(info, 'off'), (
            'FE 35mm F1.8：檔案有暗角與變形的資料，沒有套用。', 'FE 35mm F1.8：文件有暗角与畸变的数据，没有应用。',
            'FE 35mm F1.8: the file has vignetting and distortion data; not applied.'))

    def test_what_the_camera_had_switched_off(self):
        info = LensInfo('Sony', 'FE 35mm F1.8', True, True, ('distortion',))
        self.assertEqual(self.said(info), (
            f'FE 35mm F1.8：已校正暗角。相機關閉了變形校正，要套用請選「{self.ALL[0]}」。',
            f'FE 35mm F1.8：已校正暗角。相机关闭了畸变校正，要应用请选“{self.ALL[1]}”。',
            'FE 35mm F1.8: vignetting corrected. The camera had the distortion correction switched off; to apply it, '
            f'choose “{self.ALL[2]}”.'))
        self.assertEqual(self.said(info, 'always')[0], 'FE 35mm F1.8：已校正暗角與變形。')
        both = replace(info, off=('distortion', 'vignetting'))
        self.assertEqual(self.said(both)[0], f'FE 35mm F1.8：相機關閉了暗角與變形校正，要套用請選「{self.ALL[0]}」。')
        self.assertEqual(self.said(both, 'vignetting')[0], 'FE 35mm F1.8：已校正暗角。')
        alone = replace(info, vignetting=False)
        self.assertEqual(self.said(alone)[0], f'FE 35mm F1.8：相機關閉了變形校正，要套用請選「{self.ALL[0]}」。')
        self.assertEqual(self.said(alone, 'vignetting')[0], 'FE 35mm F1.8：檔案有變形的資料，沒有套用。')

    def test_nothing_there_and_kept(self):
        none = ('這張照片沒有可以讀取的鏡頭資料。', '这张照片没有可以读取的镜头数据。', 'This photo has no lens data that can be read.')
        self.assertEqual((self.said(None), self.said(LensInfo('Sony', 'x')), self.said(None, 'off', True)), (none,) * 3)
        self.assertEqual(self.said(LensInfo('Sony', 'x', True), 'off', True), (
            '這張照片在 3.1 之前編輯過，維持原來的畫面，沒有校正鏡頭。', '这张照片在 3.1 之前编辑过，维持原来的画面，没有校正镜头。',
            'This photo was edited before 3.1 and keeps its picture: the lens is not corrected.'))
        self.assertEqual(self.said(LensInfo('Sony', '', True))[2], 'Lens: distortion corrected.')

    def test_every_sentence_is_translated(self):
        seen = set()
        for number in range(16 * 4 * 2):
            distortion, light, first, second = (bool(number >> bit & 1) for bit in range(4))
            off = tuple(name for name, on in (('distortion', first), ('vignetting', second)) if on)
            mode = ('embedded', 'always', 'vignetting', 'off')[number >> 4 & 3]
            seen.add(self.said(LensInfo('Sony', 'E 16mm', distortion, light, off), mode, bool(number >> 6)))
        self.assertGreater(len(seen), 12)
        for hant, hans, english in seen:
            self.assertFalse(set(hans) & set('機檔變與資沒鏡關閉請選張這編輯維畫來應套內'), hans)
            self.assertFalse(any('\u3000' <= char <= '\u9fff' or '\uff00' <= char <= '\uffef' for char in english), english)
            if self.ALL[0] in hant:
                self.assertTrue(self.ALL[1] in hans and self.ALL[2] in english)


SENSOR, JPEG = mosaic(scene(960, 640)), jpeg_of(scene(960, 640))


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait(self, predicate, message='timeout', seconds=90):
        end = monotonic() + seconds
        while monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            sleep(.004)
        self.fail(message)

    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.photos = self.root / 'photos'
        self.photos.mkdir()
        for change in (patch.dict(os.environ, TONERELAY_PREFETCH='0', XDG_DATA_HOME=folder.name, XDG_CONFIG_HOME=folder.name),
                       patch.object(lens_makers, 'info', side_effect=fake_info)):
            change.start()
            self.addCleanup(change.stop)
        self.addCleanup(set_language, 'zh-Hant')
        self.w = None
        self.addCleanup(self.close_window)

    def open(self, **records):
        """A folder of photos by name (the ending after `__`), each with the record 3.0.1 stored for it, or None."""
        catalog = self.root / 'catalog.sqlite3'
        store = EditStore(catalog)
        for name, encoded in records.items():
            path = self.photos / name.replace('__', '.')
            if path.suffix == '.JPG':
                path.write_bytes(JPEG)
            else:
                nikon = path.suffix == '.NEF'
                write_raw(path, 'NIKON CORPORATION' if nikon else 'SONY', 'NIKON Z 6_2' if nikon else 'ILCE-7M4',
                          sensor=SENSOR, jpeg=JPEG)
            if encoded is not None:
                store.save_many([(path, file_signature(path), time_ns(), PLAIN)])
                with closing(sqlite3.connect(catalog)) as db, db:
                    db.execute('UPDATE edits SET state = ? WHERE path = ?', (encoded, str(path)))
        settings = QSettings(str(self.root / 'preferences.ini'), QSettings.Format.IniFormat)
        self.w = desktop.MainWindow(settings=settings, data_dir=self.root / 'data')
        self.w.catalog = store
        self.alerts = []
        self.w._alert = lambda title, text: self.alerts.append((title, text))
        self.w.resize(1500, 950)
        self.w.show()
        self.w.browse_folder(self.photos)
        self.wait(lambda: len(self.w.photos) == len(records) and self.w.gallery_open, 'folder')

    def close_window(self):
        w = self.w
        if w is None:
            return
        w._save_catalog()
        self.wait(lambda: not w.pending_saves and not w.jobs and not w.thumbnail_running, 'saves and thumbnails')
        w.close()
        self.wait(lambda: not w.isVisible(), 'close')
        w.deleteLater()

    def shot(self, name):
        return next(shot for shot in self.w.photos if shot.path.stem == name)

    def show(self, name):
        if self.w.gallery_open:
            self.w._set_gallery(False)
        self.w.list.setCurrentRow(self.w.photos.index(self.shot(name)))
        self.settled()

    def settled(self):
        w = self.w
        self.wait(lambda: not w.jobs and not w.loading and not w.preview_running and not w.preview_timer.isActive()
                  and w.last_preview == w.preview_revision, 'idle')

    def choose(self, mode):
        self.w.lens_combo.setCurrentIndex(self.w.lens_combo.findData(mode))
        self.w.lens_combo.activated.emit(self.w.lens_combo.currentIndex())
        self.settled()

    def line(self):
        note = self.w.lens_note
        return None if note.isHidden() else note.text()

    def stored(self, name):
        self.w._save_catalog()
        self.wait(lambda: not self.w.pending_saves and not self.w.save_jobs, 'saved')
        with closing(sqlite3.connect(self.root / 'catalog.sqlite3')) as db:
            row = db.execute('SELECT state FROM edits WHERE path = ?', (str(self.shot(name).path),)).fetchone()
        return settings_in(row[0])


class Panel(Window):
    def test_the_entries_and_the_tip(self):
        self.open(a__ARW=None)
        combo, expected = self.w.lens_combo, {
            'zh-Hant': ('校正暗角與變形', '全部套用（含相機關閉的）', '只修暗角', '不校正'),
            'zh-Hans': ('校正暗角与畸变', '全部应用（含相机关闭的）', '只修暗角', '不校正'),
            'en': ('Vignetting and distortion', 'All of it (even if off)', 'Vignetting only', 'Off')}
        self.assertIsInstance(combo, QComboBox)
        self.assertEqual([combo.itemData(index) for index in range(combo.count())], ['embedded', 'always', 'vignetting', 'off'])
        for code, names in expected.items():
            self.w._select_language(code)
            self.assertEqual(tuple(combo.itemText(index) for index in range(combo.count())), names)
            tip = combo.toolTip()
            for word in ('Fujifilm', 'Sony', 'Nikon Z', 'Panasonic', 'Canon', names[1]):
                self.assertIn(word, tip)
            self.assertNotIn('X-T6', tip)
            self.assertNotIn('RAF', tip)
        for word in ('lens correction', '鏡頭校正', '镜头校正', 'distortion'):
            self.assertIn('denoise', [tool.key for tool in matching_tools(word)])

    def test_the_new_entry_is_not_cut_off_in_the_narrowest_panel(self):
        self.open(a__ARW=None)
        self.w.resize(self.w.minimumSize())
        self.show('a')
        self.w.editor_panel.setFixedWidth(self.w.editor_panel.minimumWidth())
        for key, fold in self.w.fine_folds.items():
            fold.set_expanded(key == 'detail')
        combo = self.w.lens_combo
        if combo.fontMetrics().horizontalAdvance('iiii') == combo.fontMetrics().horizontalAdvance('WWWW'):
            return              # (Qt's offscreen platform on Windows has no fonts, a box for every letter: nothing to measure)
        for code in ('zh-Hant', 'zh-Hans', 'en'):
            self.w._select_language(code)
            self.app.processEvents()
            option = QStyleOptionComboBox()
            combo.initStyleOption(option)
            room = combo.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                                QStyle.SubControl.SC_ComboBoxEditField, combo).width()
            text = combo.itemText(combo.findData('always'))
            self.assertLessEqual(combo.fontMetrics().horizontalAdvance(text), room, (code, text))

    def test_the_line_follows_the_photo_the_mode_and_the_language(self):
        self.open(a__ARW=None, bare__ARW=None, half__NEF=None, p__JPG=None, d__dng=None)
        self.show('a')
        self.assertEqual(self.line(), 'FE 35mm F1.8：已校正暗角與變形。')
        self.w._select_language('en')
        self.assertEqual(self.line(), 'FE 35mm F1.8: vignetting and distortion corrected.')
        self.choose('off')
        self.assertEqual(self.line(), 'FE 35mm F1.8: the file has vignetting and distortion data; not applied.')
        self.w._select_language('zh-Hans')
        self.assertEqual(self.line(), 'FE 35mm F1.8：文件有暗角与畸变的数据，没有应用。')
        self.w._select_language('zh-Hant')
        self.show('bare')
        self.assertEqual(self.line(), '這張照片沒有可以讀取的鏡頭資料。')
        for name in ('p', 'd'):                         # (a JPEG, a DNG)
            self.show(name)
            self.assertIsNone(self.line(), name)
        self.show('half')
        self.assertIn('相機關閉了變形校正', self.line())
        self.choose('always')
        self.assertEqual(self.line(), 'FE 35mm F1.8：已校正暗角與變形。')
        self.w._change_photo('RAW 顯影與底片轉正', raw=replace(self.w.current.raw, engine='fp32'))
        self.w._sync()
        self.assertIsNone(self.line())                  # (that engine does not correct the lens)
        self.settled()
        self.assertEqual(self.alerts, [])

    def test_older_edits_of_a_few_photos_on_a_slow_drive_do_not_hold_the_window(self):
        """A few photos are read while the window waits: not longer than `desktop.READ_WAIT`, whatever the reading of older
        records takes (one of 3.0.0 has its file opened, `frame_change.carry_over`)."""
        self.open(a__ARW=None)
        folder = self.root / 'drive'
        folder.mkdir()
        paths = [folder / f'{number}.ARW' for number in range(8)]
        for path in paths:
            path.write_bytes(b'photo ' + path.name.encode())
            self.w.catalog.save_many([(path, file_signature(path), time_ns(), PLAIN)])
        with closing(sqlite3.connect(self.w.catalog.location)) as db, db:
            db.execute('UPDATE edits SET state = ? WHERE path LIKE ?', (record('exposure'), f'{folder}%'))

        keep = frame_change.keep_lens

        def slowly(state, path, *made):
            sleep(.25)
            return keep(state, path, *made)
        with patch.object(frame_change, 'keep_lens', side_effect=slowly), \
                patch.object(self.w, '_load_source'), patch.object(self.w, '_show_quick_look'):
            began = monotonic()
            self.w.add_files([str(path) for path in paths])
            held = monotonic() - began
            self.wait(lambda: len(self.w.photos) == len(paths), 'the photos')
        self.assertLess(held, 1.)
        self.assertEqual({lens(shot) for shot in self.w.photos}, {('off', True)})
        self.assertEqual({shot.grade.exposure for shot in self.w.photos}, {.5})

    def test_an_older_edit_and_the_change_by_hand(self):
        modes = {}

        def read(path, mode='embedded', known=None):
            modes.setdefault(Path(path).stem, []).append(mode)
        with patch.object(lens_sources.lens_profile, 'read', side_effect=read):
            self.open(old__ARW=record('exposure'), new__ARW=record('plain'))
            self.show('new')
            self.assertEqual((set(modes['new']), self.w.current.edited), ({'embedded'}, False))
            self.show('old')
            self.assertEqual((set(modes['old']), self.w.lens_combo.currentData()), ({'off'}, 'off'))
            self.assertEqual(self.line(), '這張照片在 3.1 之前編輯過，維持原來的畫面，沒有校正鏡頭。')
            self.assertTrue(self.w.current.edited)
            modes.clear()
            self.choose('embedded')
            self.assertEqual(set(modes['old']), {'embedded'})       # both sides of the comparison
            self.assertEqual(self.line(), 'FE 35mm F1.8：已校正暗角與變形。')
            stored = self.stored('old')
            self.assertEqual((stored['frame'], stored['raw']['lens_correction'], 'lens_kept' in stored), (2, 'embedded', False))
            self.w._undo()
            self.settled()
            self.assertEqual(lens(self.w.current), ('off', True))
            self.assertIn('3.1 之前', self.line())
            stored = self.stored('old')
            self.assertEqual((stored['raw']['lens_correction'], stored['lens_kept']), ('off', True))
            self.w._redo()
            self.settled()
            self.assertEqual(lens(self.w.current), ('embedded', False))
            self.choose('off')                                      # chosen now
            self.assertEqual((lens(self.w.current), '沒有套用' in self.line()), (('off', False), True))

    def test_another_edit_leaves_it_kept_and_a_reset_gives_the_correction(self):
        self.open(old__ARW=record('mask'))
        self.show('old')
        self.w._change_photo('曝光', grade=replace(self.w.current.grade, exposure=.2))
        self.w._change_photo('銳利化', raw=replace(self.w.current.raw, sharpen=.7))
        stored = self.stored('old')
        self.assertEqual((stored['raw']['lens_correction'], stored['lens_kept'], stored['raw']['sharpen']), ('off', True, .7))
        self.w._reset_selected_photos()
        self.settled()
        self.assertEqual((lens(self.w.current), self.w.current.edited), (('embedded', False), False))
        self.assertNotIn('lens_kept', self.stored('old'))
        self.w._undo()
        self.settled()
        self.assertEqual(lens(self.w.current), ('off', True))

    def test_a_stored_match_is_still_shown(self):
        encoded = aged(replace(PLAIN, **paired()))
        self.open(old__ARW=encoded)
        shot = self.shot('old')
        with patch.object(self.w, '_file_digest_soon', return_value=None):
            self.assertEqual(lens(shot), ('off', True))
            self.assertIsNone(self.w._same_scene_problem(shot))
            self.assertIs(self.w._effective_match(shot), shot.match)

    def test_copy_and_paste(self):
        self.open(new__ARW=None, old__ARW=record('exposure'), placed__ARW=record('mask'))
        self.show('old')
        self.w._copy_photo_settings()                               # everything
        self.w.list.setCurrentRow(self.w.photos.index(self.shot('new')))
        self.settled()
        self.w._paste_photo_settings()
        self.settled()
        new = self.shot('new')
        self.assertEqual((new.grade.exposure, lens(new)), (.5, ('embedded', False)))
        self.w._copy_photo_settings(copy_settings.DEFAULT)          # and from a photo of today onto older ones
        self.w.list.clearSelection()
        for name in ('old', 'placed'):
            self.shot(name).entry.setSelected(True)
        self.w._paste_photo_settings()
        self.settled()
        self.assertEqual(lens(self.shot('old')), ('embedded', False))
        self.assertEqual((lens(self.shot('placed')), self.shot('placed').grade.exposure), (('off', True), .5))
        self.w._undo()
        self.assertEqual(lens(self.shot('old')), ('off', True))

    def test_the_dialog_does_not_offer_what_nobody_changed(self):
        self.open(old__ARW=record('exposure'))
        self.show('old')
        with patch.object(desktop, 'CopySettingsDialog') as dialog, \
                patch.object(desktop, 'exec_localized', return_value=desktop.QDialog.DialogCode.Rejected):
            self.w._choose_photo_settings()
        self.assertEqual(dialog.call_args.args[2], {'tone'})

    def test_a_batch_develops_each_photo_as_its_record_says(self):
        self.open(new__ARW=record('plain'), old__ARW=record('exposure'))
        with patch.object(self.w, '_file_digest', return_value='a' * 64):
            photos = {shot.path.stem: self.w._snapshot(shot) for shot in self.w.photos}
        self.assertEqual({name: photo.raw.lens_correction for name, photo in photos.items()},
                         {'new': 'embedded', 'old': 'off'})
        from tone_relay.batch import process_batch
        from tone_relay.exports import Formats
        out = self.root / 'out'
        out.mkdir()
        used = []
        with patch.object(lens_sources.lens_profile, 'read', side_effect=lambda path, mode='embedded', known=None: used.append((Path(path).stem, mode))):
            results = process_batch(list(photos.values()), destination=out, formats=Formats(raw_dng=False, tiff=True))
        self.assertEqual([result.problems for result in results], [[], []])
        self.assertEqual(sorted(set(used)), [('new', 'embedded'), ('old', 'off')])

    def test_the_develop_dialog_compares_the_same_frame(self):
        self.open(old__ARW=record('exposure'))
        self.show('old')
        from tone_relay.develop_dialog import DevelopDialog
        dialog = DevelopDialog(self.w, self.w.current, 1)
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        used = []
        lens_sources._seen.clear()                      # (what was read a moment ago is not read again)
        with patch.object(lens_sources.lens_profile, 'read', side_effect=lambda path, mode='embedded', known=None: used.append(mode)):
            dialog.preview()
            self.wait(lambda: dialog.result is not None, 'trial')
        self.assertEqual(set(used), {'off'})
        self.assertEqual(dialog.changes()[0].lens_correction, 'off')
        dialog.close()


if (RELEASED / 'tone_relay' / 'edit_state.py').is_file():       # (else not there: see the top)
    class Released(Files):
        def ask(self, code, data):
            done = subprocess.run([sys.executable, '-c', 'import sys, json\nsys.path.insert(0, sys.argv[1])\n' + code, str(RELEASED)],
                                  input=json.dumps(data), capture_output=True, text=True, cwd=self.root, timeout=300)
            self.assertEqual(done.returncode, 0, done.stderr[-2000:])
            return json.loads(done.stdout.strip().splitlines()[-1])

        def test_3_0_1_reads_what_this_version_writes(self):
            path = str(self.root / 'a.ARW')
            states = {mode: replace(PLAIN, grade=replace(PLAIN.grade, exposure=.5), optics=MASKS, crop=(.1, .1, .9, .9),
                                    strokes=(Stroke('heal', ((.3, .3),), .02, 1.),), raw=replace(LEGACY, lens_correction=mode),
                                    portrait=Retouch(method=1))         # (3.0.1 does not know the later steps)
                      for mode in ('embedded', 'always', 'vignetting', 'off')}
            states['kept'] = decode_state(record('mask'), path=Path(path))
            states['match'] = decode_state(aged(replace(PLAIN, **paired())), path=Path(path))
            for name, state in states.items():          # as records, and as the .xmp beside a photo
                photo = self.file(f'{name}.ARW')
                adobe.save_raw_sidecar(photo, state)
            answer = self.ask('''
from base64 import b64decode, b64encode
from pathlib import Path
from tone_relay import adobe, same_scene
from tone_relay.edit_state import decode_state, encode_state
data = json.load(sys.stdin)
out = {}
for name, encoded in data['records'].items():
    state = decode_state(b64decode(encoded), path=Path(data['folder']) / f'{name}.ARW')
    beside = adobe.read_photo_settings(Path(data['folder']) / f'{name}.ARW')
    out[name] = dict(lens=state.raw.lens_correction, exposure=state.grade.exposure, masks=len(state.optics.masks),
                     strokes=len(state.strokes), crop=list(state.crop), same=beside.says_the_same(state),
                     refused=same_scene.problem(state.match_p1, state.match, decode=same_scene.decode_digest(state.raw, state.negative)),
                     again=b64encode(encode_state(state)).decode())
print(json.dumps(out))
''', dict(folder=str(self.root), records={name: b64encode(encode_state(state)).decode() for name, state in states.items()}))
            # ('always' is a word 3.0.1 does not know; on these files no mode has an effect there)
            self.assertEqual({name: said['lens'] for name, said in answer.items()},
                             dict(embedded='embedded', always='vignetting', vignetting='vignetting', off='off', kept='off', match='off'))
            for name, said in answer.items():
                state = states[name]
                self.assertEqual((said['exposure'], said['masks'], said['strokes'], tuple(said['crop']), said['same'], said['refused']),
                                 (state.grade.exposure, len(state.optics.masks), len(state.strokes), state.crop, True, None), name)
                back = decode_state(b64decode(said['again']), path=Path(path))      # and what it stores comes back here
                self.assertEqual(back.raw.lens_correction, 'off')
                self.assertTrue(otherwise_equal(back, state))


if __name__ == '__main__':
    unittest.main()
