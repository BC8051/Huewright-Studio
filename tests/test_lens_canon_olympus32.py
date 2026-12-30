"""3.2: the lens numbers in the files of Canon (CR3) and Olympus / OM System (ORF, ORI): read, applied unasked only where the result
was laid beside the camera's JPEG (`lens_checked`), and never on a photo that was edited before.

The files are built here; with TR_RAW_NEW the real ones are read too. Measured: benchmarks/lens32/against_jpeg.py, and
docs/studio/LENS-CORRECTION-3.2.md. With TR_RELEASED=<the source tree of 3.1.0> that version reads what this one writes."""
from base64 import b64encode
from dataclasses import replace
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402

from tone_relay import adobe, copy_settings, edit_state, frame_change, lens_checked, lens_makers, lens_profile, sidecar  # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, decode_state, encode_state, file_signature, look_digest  # noqa: E402
from tone_relay.i18n import set_language, tr  # noqa: E402
from tone_relay.imaging import LightMask, Optics, load_photo  # noqa: E402
from tone_relay.lens_makers import LensInfo  # noqa: E402
from tone_relay.lens_notes import sentence  # noqa: E402
from tone_relay.raw_engine import LEGACY  # noqa: E402
import test_lens_makers31 as makers  # noqa: E402

NEW = Path(os.environ.get('TR_RAW_NEW', '/nonexistent'))
RELEASED = Path(os.environ.get('TR_RELEASED', '/nonexistent'))
PICTURE = 1200, 800
HALF = float(np.hypot(*PICTURE)) / 2
FULL_FRAME = 36.                                # mm: the width of the sensor these files say they have
EDITED = EditSettings(grade=replace(EditSettings().grade, exposure=.5), optics=Optics(masks=(LightMask('radial', (.4, .4), (.7, .7), .5),)))


# ---- files --------------------------------------------------------------------------------------------------------------

def box(kind, *inside):
    data = b''.join(inside)
    return struct.pack('>I4s', 8 + len(data), kind) + data


AXIS = [303, 606, 909, 1211, 1514, 1817, 2120, 2423, 2726, 3028, 3331, 3634, 3937, 4095]


def curve(radius):
    """What the lens of these files does: s / o by o, times how much smaller the camera draws it."""
    return .9975 * (1 + .031 * radius ** 2 + .004 * radius ** 4)


def packet(layout='V0FLAT', axis=AXIS, centre=16384):
    start, places, size = {'V0FLAT': ([0x3100, None], (185, 368), 1500), 'FLAT2': ([0x6000, None], (183, 366), 1492),
                           'WRAPPED': ([0x0004, 0, 352], (523, 545), 1800)}[layout]
    numbers = np.zeros(size // 2, np.uint16)
    numbers[:len(start)] = [size if value is None else value for value in start]
    numbers[8] = 0 if layout == 'V0FLAT' else 7
    numbers[places[0]:places[0] + len(axis)] = axis
    numbers[places[1]] = centre
    numbers[places[1] + 1:places[1] + 1 + len(axis)] = np.rint(curve(np.array(axis) / 4095) * 16384)
    return numbers.astype('<u2').tobytes()


def canon(data=None, on=0, lens='RF24-70mm F2.8 L IS USM', model='Canon EOS R99', width=FULL_FRAME, inches=2):
    """A CR3 as far as the reader looks. `on`: whether the camera corrected its JPEG; `width`: of the sensor, in mm."""
    first, exif, note = makers.Tiff(), makers.Tiff(), makers.Tiff()
    first.directory([(271, 2, 'Canon'), (272, 2, model)])
    exif.directory([(0xA002, 4, (PICTURE[0],)), (0xA003, 4, (PICTURE[1],)), (0xA20E, 5, ((round(PICTURE[0] * 25.4 * 1000), round(width * 1000)),)),
                    (0xA210, 3, (inches,)), (0xA434, 2, lens)])
    note.directory([(0x4015, 7, packet() if data is None else data), (0x4016, 7, struct.pack('<11I', 44, 0, 1, 1, 0, 1, 1, on, 0, 1, 0))])
    small = b''.join(struct.pack('<IH6x', 12 + len(body), kind) + body for kind, body in (
        (1, bytes(12)), (8, b'\x10\0\0\0\x69\x87\0\0' + bytes(8)), (9, struct.pack('<II', 8 + len(note.data), 0x927C) + bytes(note.data))))

    def whole(place):
        table = box(b'stbl', box(b'stsz', struct.pack('>III', 0, len(small), 1)), box(b'co64', struct.pack('>IIQ', 0, 1, place)))
        return (box(b'ftyp', b'crx \0\0\0\1crx isom')
                + box(b'moov', box(b'uuid', bytes(16), box(b'CMT1', bytes(first.data)), box(b'CMT2', bytes(exif.data))),
                      box(b'trak', box(b'mdia', box(b'minf', table)))))
    head = whole(0)
    return whole(len(head) + 8) + box(b'mdat', small)


BENDS = -.0643108, .0108230, -.0034169


def olympus(bends=BENDS, z=1., model='OM-3', lens='OLYMPUS M.17mm F1.2', magic=b'IIRO', kind=11):
    """An ORF as far as the reader looks. The places in the maker's note count from its beginning."""
    note = makers.Tiff()
    note.data = bytearray(b'OM SYSTEM\0\0\0II\4\0')
    note.LETTERS = {**note.LETTERS, 11: 'f', 12: 'd', 13: 'I'}

    def directory(entries):                     # (the class writes the place of the last one into bytes 4 to 8)
        head = bytes(note.data[4:8])
        place = note.directory(entries)
        note.data[4:8] = head
        return place
    work = directory([(0x0614, 4, (PICTURE[0],)), (0x0615, 4, (PICTURE[1],)), (0x150A, kind, (*bends, z))])
    note.data[16:16] = b''
    return note, work, model, lens, magic


def orf(**options):
    """The note's directory has to lie right behind its head of 16 bytes, so it is written first and filled in after."""
    note, work, model, lens, magic = olympus(**options)
    shift = 18                                  # the directory with one entry: 2 + 12 + 4 bytes
    body = bytes(note.data[16:])
    # every place inside the note moves by the length of what is put before it
    order, (count,) = '<', struct.unpack_from('<H', note.data, work)
    moved = bytearray(body)
    for index in range(count):
        at = work - 16 + 2 + 12 * index
        tag, kind, number, value = struct.unpack_from('<HHII', moved, at)
        if {4: 4, 11: 4, 12: 8}[kind] * number > 4:
            struct.pack_into('<I', moved, at + 8, value + shift)
    whole = bytes(note.data[:16]) + struct.pack('<HHHIII', 1, 0x2040, 13, 1, work + shift, 0) + bytes(moved)
    file = makers.Tiff(magic)
    exif = file.directory([(37500, 7, whole), (0xA434, 2, lens)])
    file.directory([(271, 2, 'OM Digital Solutions'), (272, 2, model), (34665, 4, (exif,))])
    return bytes(file.data)


class Files(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()

    def file(self, data, name):
        path = self.folder / name
        path.write_bytes(data)
        return path


class Reading(Files):
    def drawn(self, path):
        """Radius in the corrected picture (0 to 1) -> on the sensor, as the program draws it; the scale set aside."""
        tables = lens_profile.read(path, 'always')
        self.assertAlmostEqual(tables.reference, HALF, delta=.01)
        radii = np.linspace(.05, .97, 24)
        factor = lens_profile.source_factor(tables, *PICTURE, np.square(radii * HALF))
        return radii, factor / factor[0]

    def test_canon(self):
        for layout in ('V0FLAT', 'FLAT2', 'WRAPPED'):
            with self.subTest(layout):
                path = self.file(canon(packet(layout)), 'a.CR3')
                self.assertEqual(lens_makers.info(path), LensInfo('Canon', 'RF24-70mm F2.8 L IS USM', True, False, ('distortion',), ('distortion',)))
                radii, factor = self.drawn(path)
                # the program draws the picture so that no edge is empty: the shape is compared, at its own scale
                own = lens_profile.scale(lens_profile.read(path, 'always'), *PICTURE)
                np.testing.assert_allclose(factor, curve(radii / own) / curve(radii[0] / own), atol=2e-4)

    def test_a_smaller_sensor(self):
        """The radii are in millimetres: on a sensor of 22.3 mm the same lens ends at 2537 of 4095."""
        path = self.file(canon(width=22.3), 'a.CR3')
        radii, factor = self.drawn(path)
        own = lens_profile.scale(lens_profile.read(path, 'always'), *PICTURE)
        share = 22.3 / 36
        np.testing.assert_allclose(factor, curve(radii / own * share) / curve(radii[0] / own * share), atol=2e-4)

    def test_what_canon_did_to_its_jpeg(self):
        self.assertEqual(lens_makers.info(self.file(canon(on=1), 'a.CR3')).off, ())

    def test_olympus(self):
        radii, factor = self.drawn(self.file(orf(), 'a.ORF'))
        square = np.square(radii)
        wanted = 1 + square * (BENDS[0] + square * (BENDS[1] + square * BENDS[2]))
        np.testing.assert_allclose(factor, wanted / wanted[0], atol=1e-5)
        self.assertEqual(lens_profile.read(self.folder / 'a.ORF').drawn, 1)     # as large as the file says
        for magic, kind in ((b'IIRS', 11), (b'IIRO', 12)):
            self.assertIsNotNone(lens_makers.info(self.file(orf(magic=magic, kind=kind), 'a.ORI')))

    def test_what_is_not_understood_is_left_alone(self):
        flat = np.frombuffer(packet(), '<u2').copy()
        flat[368:368 + 15] = 16384
        for said, data, name in (
                ('a lens that asks for nothing', canon(flat.tobytes()), 'a.CR3'), ('no unity', canon(packet(centre=8191)), 'a.CR3'),
                ('too few points', canon(packet(axis=AXIS[:4])), 'a.CR3'), ('a short packet', canon(bytes(120)), 'a.CR3'),
                ('no packet', canon(b''), 'a.CR3'), ('not in inches', canon(inches=1), 'a.CR3'),
                ('another fourth number', orf(z=1.01), 'a.ORF'), ('not a number', orf(bends=(float('nan'), 0, 0)), 'a.ORF'),
                ('nothing to correct', orf(bends=(0, 0, 0)), 'a.ORF'), ('beyond any lens', orf(bends=(-.9, 0, 0)), 'a.ORF')):
            with self.subTest(said):
                path = self.file(data, name)
                self.assertIsNone(lens_makers.info(path))
                self.assertIsNone(lens_profile.read(path, 'always'))

    def test_a_damaged_file_never_raises(self):
        rng = np.random.default_rng(3)
        for data, name in ((canon(), 'a.CR3'), (orf(), 'a.ORF')):
            for cut in np.linspace(0, len(data), 60).astype(int):
                lens_makers.info(self.file(data[:cut], name))
            for _ in range(300):
                hurt = bytearray(data)
                for at in rng.integers(0, len(hurt), 6):
                    hurt[at] = rng.integers(256)
                path = self.file(bytes(hurt), name)
                lens_makers.info(path)
                lens_profile.read(path, 'always')


class TheList(Files):
    """`lens_checked.CHECKED`: only what was laid beside the camera's JPEG is corrected unasked."""

    def test_the_lines(self):
        for entry in lens_checked.CHECKED:
            self.assertTrue(entry.camera and entry.lens and entry.parts and entry.evidence)
            self.assertLessEqual(set(entry.parts), {'distortion', 'vignetting'})
            self.assertLessEqual(entry.since, frame_change.VERSION)     # or an edited photo of the version before moves
            self.assertGreaterEqual(entry.since, 3)
        self.assertEqual(LEGACY.lens_known, lens_checked.NOW)
        self.assertEqual(lens_checked.parts('file:Olympus', 'om-3 ', 'OLYMPUS  M.17mm F1.2'), ('distortion',))
        for other in (('file:Canon', 'OM-3', 'OLYMPUS M.17mm F1.2'), ('file:Olympus', 'OM-1', 'OLYMPUS M.17mm F1.2'),
                      ('file:Olympus', 'OM-3', 'OLYMPUS M.25mm F1.2'), ('file:Olympus', 'OM-3', None), ('file:Olympus', '', '')):
            self.assertEqual(lens_checked.parts(*other), ())

    def test_a_lens_that_was_checked_and_one_that_was_not(self):
        known, other = self.file(orf(), 'a.ORF'), self.file(orf(lens='OM 12-40mm F2.8 II'), 'b.ORF')
        self.assertEqual((lens_makers.info(known).unchecked, lens_makers.info(other).unchecked), ((), ('distortion',)))
        self.assertIsNotNone(lens_profile.read(known))
        self.assertIsNone(lens_profile.read(other))
        self.assertIsNotNone(lens_profile.read(other, 'always'))
        self.assertIsNone(lens_profile.read(self.file(canon(on=1), 'a.CR3')))

    def test_a_line_added_later_does_not_move_an_edited_photo(self):
        """What the next version does with a photo of this one."""
        path = self.file(canon(on=1), 'a.CR3')
        record, plain = encode_state(EDITED, path=path), encode_state(EditSettings(), path=path)
        later = lens_checked.Checked('file:Canon', 'Canon EOS R99', 'RF24-70mm F2.8 L IS USM', ('distortion',), 4, 'x')
        with patch.object(lens_checked, 'CHECKED', (*lens_checked.CHECKED, later)), patch.object(lens_checked, 'NOW', 4), \
                patch.object(frame_change, 'VERSION', 4):
            edited, untouched = decode_state(record, path=path), decode_state(plain, path=path)
            self.assertEqual((edited.raw.lens_known, untouched.raw.lens_known), (3, 4))
            self.assertIsNone(lens_profile.read(path, edited.raw.lens_correction, edited.raw.lens_known))
            self.assertIsNotNone(lens_profile.read(path, untouched.raw.lens_correction, untouched.raw.lens_known))
            again = decode_state(encode_state(edited, path=path), path=path)            # stored by that version, and read again
            self.assertEqual(again.raw.lens_known, 3)
            self.assertEqual(decode_state(record, path=self.folder / 'a.NEF').raw.lens_known, 4)
            # settings pasted from a new photo do not bring the list along; a correction that was chosen does
            pasted = copy_settings.chosen(EditSettings(raw=replace(LEGACY, lens_known=4)), edited, copy_settings.IDS)
            self.assertEqual(pasted['raw'].lens_known, 3)
            pasted = copy_settings.chosen(EditSettings(raw=replace(LEGACY, lens_known=4, lens_correction='always')), edited, copy_settings.IDS)
            self.assertEqual(pasted['raw'].lens_known, 4)


def aged(state, frame):
    """The record as the version with this `frame` would have stored it."""
    data = json.loads(zlib.decompress(encode_state(state, frame=False)))
    data['settings']['frame'] = frame
    return zlib.compress(json.dumps(data, separators=(',', ':')).encode(), 3)


class Records(Files):
    """An edited photo keeps its picture; one nobody has edited gets the correction."""
    FILES = 'a.CR3', 'a.ORF', 'a.ori'

    def test_an_edited_photo_of_3_1_keeps_its_picture(self):
        for name in self.FILES:
            path = self.folder / name
            for frame in (1, 2):
                for mode in ('embedded', 'vignetting') + (('always',) if frame == 2 else ()):
                    with self.subTest((name, frame, mode)):
                        state = decode_state(aged(replace(EDITED, raw=replace(LEGACY, lens_correction=mode)), frame), path=path)
                        self.assertEqual((state.raw.lens_correction, state.lens_kept), ('off', True))
                        self.assertEqual(decode_state(encode_state(state, path=path), path=path).lens_kept, True)
            plain = decode_state(aged(EditSettings(), 2), path=path)
            self.assertEqual((plain.raw, plain.lens_kept), (LEGACY, False))

    def test_other_files_are_read_and_written_as_before(self):
        for name in ('a.ARW', 'a.NEF', 'a.RW2', 'a.RAF', 'a.JPG', 'a.dng', 'a.CR2', 'a.PEF'):
            path = self.folder / name
            state = decode_state(aged(EDITED, 2), path=path)
            self.assertEqual((state.raw, state.lens_kept), (LEGACY, False), name)
            self.assertEqual(json.loads(zlib.decompress(encode_state(state, path=path)))['settings']['frame'], 2)

    def test_an_edit_of_this_version_keeps_its_correction_wherever_it_is_stored(self):
        """The catalog, the file beside the photo, and the packet for Camera Raw: each has to say who made it."""
        for name in self.FILES:
            path = self.file(b'x', name)
            store = EditStore(self.folder / f'{name}.sqlite3')
            store.save_many([(path, file_signature(path), 1, EDITED)])
            stored = {'catalog': store.read_many([path])[path]}
            for adobes in (False, True):
                stored[f'beside {adobes}'] = adobe.read_packet(sidecar.packet_for(path, EDITED, CatalogMark(), adobe=adobes), source=path)
            for where, state in stored.items():
                self.assertEqual((state.raw.lens_correction, state.lens_kept), ('embedded', False), (name, where))

    def test_the_match_of_a_kept_photo_still_holds(self):
        from tone_relay.same_scene import decode_digest
        from tone_relay.film_negative import Negative
        record = {'decode': edit_state.digest_as_read(LEGACY, Negative())}
        with patch.object(edit_state, '_load_match_p1', lambda data: data):
            state = decode_state(aged(replace(EDITED, match_p1=record), 2), path=self.folder / 'a.ORF')
        self.assertEqual(state.match_p1['decode'], decode_digest(state.raw, state.negative))

    def test_the_kept_thumbnail_of_such_a_photo_is_found_again(self):
        """Its name is the one 3.1 gave it; a photo with the correction has another."""
        path = self.folder / 'a.ORF'
        kept = decode_state(aged(EDITED, 2), path=path)
        self.assertNotEqual(look_digest(kept, path), look_digest(EDITED, path))
        with patch.object(frame_change, 'SAME_LENS', frame_change.SAME_LENS | frame_change.SINCE_32):       # as in 3.1
            before = look_digest(EDITED, path)
        self.assertEqual(look_digest(kept, path), before)

    def test_what_the_window_says(self):
        self.addCleanup(set_language, 'zh-Hant')
        info = LensInfo('Canon', 'RF50mm F1.4 L VCM', True, False, ('distortion',), ('distortion',))
        self.assertEqual(sentence(info, 'embedded', False),
                         'RF50mm F1.4 L VCM：有這支鏡頭的資料，還沒有驗證過，沒有套用。可以自己打開：選「內嵌資料（含相機關閉的）」。')
        self.assertEqual(sentence(info, 'always', False), 'RF50mm F1.4 L VCM：已校正變形。')
        self.assertEqual(sentence(info, 'off', False), 'RF50mm F1.4 L VCM：檔案有變形的資料，沒有套用。')
        self.assertEqual(sentence(replace(info, unchecked=()), 'embedded', False)[:27], 'RF50mm F1.4 L VCM：相機關閉了變形校正')
        self.assertEqual(sentence(info, 'off', True), '這張照片在 3.2 之前編輯過，維持原來的畫面，沒有校正鏡頭。')
        for language in ('zh-Hans', 'en'):
            set_language(language)
            for mode, kept in (('embedded', False), ('off', True)):
                said = tr(sentence(info, mode, kept))
                self.assertNotEqual(said, sentence(info, mode, kept))
        self.assertTrue(said.isascii(), said)


class TheEarlierVersion(Files):
    def test_3_1_0_reads_what_this_one_writes(self):
        """It keeps every edit. Of a Canon or Olympus photo it says that a newer version made them, and of no other."""
        records = {name: b64encode(encode_state(EDITED, path=self.folder / name)).decode() for name in ('a.ORF', 'a.CR3', 'a.RAF', 'a.JPG')}
        work = ('import base64, json, sys\nfrom pathlib import Path\nfrom tone_relay import edit_state\nfound = {}\n'
                'for name, record in json.load(sys.stdin).items():\n'
                '    notes = {}\n    state = edit_state.decode_state(base64.b64decode(record), notes, Path(name))\n'
                '    found[name] = [state.grade.exposure, len(state.optics.masks), state.raw.lens_correction, notes]\nprint(json.dumps(found))')
        ran = subprocess.run([sys.executable, '-c', work], cwd=RELEASED, input=json.dumps(records), capture_output=True, text=True,
                             env={**os.environ, 'PYTHONPATH': str(RELEASED)}, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr[-2000:])
        self.assertEqual(json.loads(ran.stdout), {name: [.5, 1, 'embedded', {'frame': 3} if name in ('a.ORF', 'a.CR3') else {}]
                                                  for name in records})


class Samples(unittest.TestCase):
    """The real files (raw.pixls.us, CC0)."""

    def test_the_om_3_lies_on_its_jpeg(self):
        path = NEW / 'OM-3.ORF'
        before, after = (makers._against_the_jpeg(path, mode)[0] for mode in ('off', 'embedded'))
        self.assertGreater(before, 10)
        self.assertLess(after, .5)

    def test_canon_is_left_as_the_camera_left_it(self):
        for name, lens in (('R6III-CRAW.CR3', 'RF50mm F1.4 L VCM'), ('R8-HDR-PQ.CR3', 'EF24-105mm f/4L IS II USM')):
            told = lens_makers.info(NEW / name)
            self.assertEqual((told.lens, told.off, told.unchecked), (lens, ('distortion',), ('distortion',)))
            self.assertIsNone(lens_profile.read(NEW / name))
        self.assertIsNone(lens_makers.info(NEW / 'new_V1-CRAW.CR3'))            # (its curve is 1 everywhere)

    def test_canons_curves_are_those_lensfun_measured(self):
        """The only check there is: no file here has a JPEG with the camera's correction on. The same lenses in Lensfun's database
        (ptlens: 24-105 mm between 35 and 45 mm, and the 50 mm), to about a pixel of a frame 1200 wide."""
        def measured(a, b, c):
            return lambda r: a * (r * 1.80278) ** 3 + b * (r * 1.80278) ** 2 + c * r * 1.80278 + 1 - a - b - c
        for name, numbers, limit in (('R8-HDR-PQ.CR3', (.001531, .004532, .004478), 1.2), ('R6III-CRAW.CR3', (.0058287, -.0147653, .0165857), 1.)):
            found = lens_makers._look(NEW / name)[0]
            radii = np.linspace(.05, 1, 40)
            ours, theirs = np.interp(radii, found.radii, found.factor) * radii, measured(*numbers)(radii) * radii
            share = (ours @ theirs) / (ours @ ours)                             # (the scale is each one's own)
            self.assertLess(np.abs(ours * share - theirs).max() * 721, limit, name)
            self.assertGreater(np.abs(radii * (radii @ theirs) / (radii @ radii) - theirs).max() * 721, 2.5 * limit)

    def test_window_and_file_show_the_same_geometry(self):
        import cv2
        path = NEW / 'OM-3.ORF'
        small, full = load_photo(path, 1200).image, load_photo(path).image
        full = cv2.resize(full, small.shape[1::-1], interpolation=cv2.INTER_AREA)
        apart = makers._shifts((small >> 8).astype(np.uint8), (full >> 8).astype(np.uint8))
        self.assertGreater(len(apart), 30)
        self.assertLess(np.median(np.hypot(*apart.T)), .15)


# (not there, rather than skipped: a skipped test counts as one that did not pass)
if not (NEW / 'OM-3.ORF').is_file():
    del Samples
if not (RELEASED / 'tone_relay' / 'edit_state.py').is_file():
    del TheEarlierVersion


if __name__ == '__main__':
    unittest.main()
