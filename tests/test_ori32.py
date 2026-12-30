"""3.2 (1-2): the .ORI of an Olympus or OM camera could not be opened.

With a high resolution shot these cameras write two files of one name: `P1010001.ORF`, put together from eight or more
frames, and `P1010001.ORI`, the first frame alone. Both are ORF inside. Adobe's programs do not open an .ORI, so
`P1010001.xmp` is the .ORF's in every program; the .ORI keeps its settings in `P1010001.ORI.xmp`, whichever of the two is
edited first and whether or not the other one is there."""
import hashlib
import os
from pathlib import Path
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tone_relay import adobe, batch, exports, imaging, sidecar
from tone_relay.edit_state import CatalogMark
from tone_relay.sidecar import find
import test_beside31 as beside_window
from test_sidecar31 import LIGHTROOM, Folder, edited

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
SAMPLES = os.environ.get('TR_RAW_NEW')
ORF = Path(SAMPLES) / 'OM-3.ORF' if SAMPLES else None


class Beside(Folder):
    def pair(self, *names):
        return [self.photo(name) for name in names or ('P1.ORF', 'P1.ORI')]

    def test_it_is_a_photo(self):
        orf, ori = self.pair()
        for path in (orf, ori, self.photo('P2.ori')):
            self.assertTrue(imaging.is_photo(path), path.name)
            self.assertIn(path.suffix.lower(), imaging.RAW_EXTS)

    def test_each_has_its_file_whichever_is_first(self):
        for first in (0, 1):
            with self.subTest(first=first):
                pair = self.pair(f'P{first}.ORF', f'P{first}.ORI')
                for photo in pair if first == 0 else pair[::-1]:
                    exposure = .3 if photo is pair[0] else .9
                    self.save(photo, edited(exposure=exposure), CatalogMark(2 if photo is pair[0] else 5))
                self.assertEqual([find(photo).file.name for photo in pair], [f'P{first}.xmp', f'P{first}.ORI.xmp'])
                self.assertEqual([find(photo).contents.state.grade.exposure for photo in pair], [.3, .9])
                self.assertEqual([find(photo).contents.rating for photo in pair], [2, 5])
                self.assertEqual([adobe.read_photo_settings(photo).grade.exposure for photo in pair], [.3, .9])

    def test_the_ori_alone_and_the_orf_comes_later(self):
        """A card copied in two steps. Lightroom would show the ORI's settings on the ORF, and so would 3.1.0, which
        does not know that an .ORI is a photo."""
        ori = self.photo('P1.ORI')
        self.save(ori, edited(exposure=.9), CatalogMark(5))
        self.assertNotIn('P1.xmp', self.files())
        orf = self.photo('P1.ORF')
        self.assertIsNone(find(orf))
        self.assertIsNone(adobe.read_photo_settings(orf))
        self.save(orf, edited(exposure=.3))
        self.assertEqual([find(photo).contents.state.grade.exposure for photo in (orf, ori)], [.3, .9])

    def test_the_orf_alone_and_the_ori_comes_later_or_stays_behind(self):
        orf = self.photo('P1.ORF')
        self.save(orf, edited(exposure=.3), CatalogMark(2))
        ori = self.photo('P1.ORI')
        self.assertIsNone(find(ori))
        orf.rename(self.top / 'P1.ORF')                             # (the ORF is taken away, its file is left)
        self.assertIsNone(find(ori))
        self.assertIsNone(adobe.read_photo_settings(ori))
        self.save(ori, edited(exposure=.9))
        (self.top / 'P1.ORF').rename(orf)
        self.assertEqual([find(photo).contents.state.grade.exposure for photo in (orf, ori)], [.3, .9])
        self.assertEqual(find(orf).contents.rating, 2)

    def test_lightrooms_file_is_the_orfs(self):
        """Also one that does not say which photo it was written for."""
        orf, ori = self.pair()
        for packet in (LIGHTROOM.replace(b'DSCF0001.RAF', b'P1.ORF'), LIGHTROOM.replace(b' crs:RawFileName="DSCF0001.RAF"', b'')):
            (self.folder / 'P1.xmp').write_bytes(packet)
            self.assertEqual(find(orf).contents.rating, 4)
            self.assertIsNone(find(ori))
            self.assertIsNone(adobe.read_photo_settings(ori))
        self.assertIsNotNone(adobe.read_photo_settings(orf))
        self.save(orf, edited(exposure=.3), over=sidecar.file_signature(self.folder / 'P1.xmp'))
        self.assertIsNotNone(adobe.later_sidecar_settings(orf, 0))
        self.assertIsNone(adobe.later_sidecar_settings(ori, 0))

    def test_the_file_goes_where_its_photo_goes(self):
        orf, ori = self.pair()
        self.save(orf, edited(exposure=.3))
        self.save(ori, edited(exposure=.9))
        self.assertEqual([path.name for path in sidecar.companions(ori)], ['P1.ORI.xmp'])
        self.assertEqual([path.name for path in sidecar.companions(orf)], ['P1.xmp'])

    def test_the_command_for_adobes_settings_leaves_it_out(self):
        _, ori = self.pair()
        self.assertFalse(adobe.is_camera_raw(ori))
        with self.assertRaises(ValueError):
            adobe.save_raw_sidecar(ori, edited())
        self.assertNotIn('P1.xmp', self.files())

    def test_both_in_one_export_have_names_of_their_own(self):
        reserved = set()
        entries = [SimpleNamespace(source=photo) for photo in self.pair()]
        names = [batch._claim_stem(entry, '_x', reserved, ('.jpg',)) for entry in entries]
        self.assertEqual(len(set(names)), 2)

    def test_the_converter_is_given_a_file_with_the_ending_it_knows(self):
        orf, ori = self.pair()
        ori.write_bytes(b'the single frame')
        seen = []

        def convert(command, dest):
            given = next(Path(part) for part in command if part.lower().endswith(('.orf', '.ori')))
            seen.append((given.name, given.read_bytes()))
            dest.write_bytes(b'dng')
            return exports.CFA, next(iter(exports.RAW_COMPRESSION)), None
        out = self.top / 'out'
        out.mkdir()
        with patch.object(exports, 'find_dnglab', lambda: 'dnglab'), patch.object(exports, 'find_adobe', lambda: None), \
                patch.object(exports, '_run_converter', convert), patch.object(exports, '_verify_sensor', lambda *_: None), \
                patch.object(exports, '_of_the_sensor', lambda _: True):
            exports._camera_raw_copy(orf, out / 'a.dng', False)
            exports._camera_raw_copy(ori, out / 'b.dng', False)
        self.assertEqual(seen, [('P1.ORF', b'not read here'), ('P1.orf', b'the single frame')])
        self.assertEqual(sorted(path.name for path in out.iterdir()), ['a.dng', 'b.dng'])
        self.assertEqual(self.files(), ['DSCF0001.RAF', 'P1.ORF', 'P1.ORI'])


class TheFile(Folder):
    def test_it_is_developed_as_the_orf_it_is(self):
        """No .ORI was at hand: the test file is a CC0 .ORF under the other ending, which is what the cameras write."""
        orf, ori = self.folder / 'P1.ORF', self.folder / 'P1.ORI'
        for path in (orf, ori):
            shutil.copyfile(ORF, path)
        sums = []
        for path in (orf, ori):
            photo = imaging.load_photo(path, 1200)
            quick = imaging.quick_preview(path, 400)
            sums.append((photo.is_raw, photo.image.shape, hashlib.sha256(photo.image.tobytes()).hexdigest(),
                         None if quick is None else hashlib.sha256(repr(quick).encode()).hexdigest() and True))
        self.assertTrue(sums[0][0])
        self.assertEqual(*sums)


class TheWindow(beside_window.Window):
    def open(self, w):
        w.browse_folder(self.folder, root=True)
        self.wait(lambda: len(w.photos) == 2, 'the folder is open')
        self.quiet(w)

    def test_a_folder_with_both_edited_closed_and_opened_elsewhere(self):
        from tone_relay import desktop
        for name in ('P1.ORF', 'P1.ORI'):
            shutil.copyfile(ORF, self.folder / name)
        self.assertIn('*.ori', desktop.IMAGE_GLOBS)
        w = self.window()
        self.edit(w, 'P1.ORI', .9)
        self.assertEqual(self.names(), ['P1.ORI.xmp'])
        self.edit(w, 'P1.ORF', .3)
        self.assertEqual(self.names(), ['P1.ORI.xmp', 'P1.xmp'])
        self.close(w)
        for computer in ('here', 'another'):                    # (the catalog, and only the files beside the photos)
            w = self.window(computer)
            self.assertEqual({shot.path.name: beside_window.exposure(shot) for shot in w.photos}, {'P1.ORF': .3, 'P1.ORI': .9})
            self.close(w)
        self.assertEqual((self.said, self.asked), ([], []))


if ORF is None or not ORF.is_file():     # TR_RAW_NEW with OM-3.ORF: qa-28.yml runs these two where it is
    del TheFile, TheWindow              # not there, rather than skipped: a skipped test counts as one that did not pass


if __name__ == '__main__':
    unittest.main()
