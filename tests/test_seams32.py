"""3.2 in one tree: what git did not see where the branches of the three rooms met.

Each branch had passed its own tests; every test here fails on the merge that only took both sides of each conflict."""
from dataclasses import replace
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
from PySide6.QtCore import QPointF  # noqa: E402
import tifffile  # noqa: E402

import test_compare32 as side_by_side  # noqa: E402
import test_parts_final32 as as_the_file  # noqa: E402
import test_photoshop32 as trips  # noqa: E402
import test_touchpad32 as fingers  # noqa: E402
from tone_relay import lens_move, match_region, parts_final, virtual_copies  # noqa: E402
from tone_relay.color import Color  # noqa: E402
from tone_relay.edit_state import CatalogMark, EditSettings, EditStore, file_signature  # noqa: E402
from tone_relay.imaging import Optics  # noqa: E402
from tone_relay.open_rules import Gift  # noqa: E402
from tone_relay.photo_copies import number_of, path_of  # noqa: E402
from tone_relay.raw_engine import LEGACY  # noqa: E402
from tone_relay.reshape import Reshape  # noqa: E402
from tone_relay.retouch import Retouch  # noqa: E402
from tone_relay.sky import SkyEdit  # noqa: E402

EDITED = EditSettings(grade=Color(exposure=.5))


class Records(unittest.TestCase):
    """Room 1 marks a record of a Canon or Olympus RAW as one of 3.2 (`encode_state(path=)`), or its photo loses the correction of its
    lens when it is read. Room 2 has places of its own that store records: virtual copies and snapshots."""
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()

    def test_a_virtual_copy_and_a_snapshot_keep_the_correction_of_the_lens(self):
        for name in ('a.CR3', 'a.ORF', 'a.ori'):
            path = self.folder / name
            path.write_bytes(b'x' * 40)
            copy, signature = path_of(path, 1), file_signature(path)
            store = EditStore(self.folder / f'{name}.sqlite3')
            store.save_many([(path, signature, 1, EDITED), (copy, signature, 1, EDITED)], marks=[(copy, signature, 1, CatalogMark())])
            kept = store.add_snapshot(path, signature, 's', EDITED), store.add_snapshot(copy, signature, 's', EDITED)
            again = EditStore(store.location)
            again.read_many([path])
            found = {'photo': again.read_many([path])[path], 'copy': again.copies[path][0].state,
                     'snapshot': again.snapshot_state(path, kept[0].made)[0], 'snapshot of the copy': again.snapshot_state(copy, kept[1].made)[0]}
            for where, state in found.items():
                self.assertEqual((state.raw.lens_correction, state.lens_kept), ('embedded', False), (name, where))


    def test_what_a_rule_gave_a_photo_keeps_the_correction_without_saying_for_which_file(self):
        """One record is for all photos the rule was for, a RAF and a CR3: it is read without a photo, and marks none as one of 3.1."""
        store = EditStore(self.folder / 'c.sqlite3')
        paths = [self.folder / name for name in ('a.CR3', 'a.RAF', 'a.ORF')]
        for path in paths:
            path.write_bytes(path.name.encode() * 9)
        gift = Gift(EDITED, ('r',))
        store.keep_given([store.give(path, file_signature(path), gift) for path in paths])
        again = EditStore(store.location)
        again.read_many(paths)
        for path in paths:
            state = again.states[again.given[path].name]
            self.assertEqual((state.raw.lens_correction, state.lens_kept, state.grade), ('embedded', False, EDITED.grade), path.name)
            again.save_many([(path, file_signature(path), 1, state)])           # (it becomes an edit with the first change)
        read = EditStore(store.location).read_many(paths)
        self.assertEqual([(state.raw.lens_correction, state.lens_kept) for state in read.values()], [('embedded', False)] * 3)


class Lens(unittest.TestCase):
    """Room 1 takes what lies on the photo along when the correction of the lens changes; room 3 has new things with a place."""
    SIZE, WAS, NOW = (900, 600), LEGACY, replace(LEGACY, distortion=60.)

    def test_single_persons_and_the_gaps_of_a_sky_go_along(self):
        place = (.12, .15)
        portrait = replace(Retouch(), people=((place, (('smooth', .7),)),), shape=replace(Reshape(), people=((place, (('jaw', .2),)),)))
        state = EditSettings(portrait=portrait, match_regions=match_region.at(('hair',), place),
                             optics=Optics(sky=replace(SkyEdit(), photo='ab' * 32, gaps=(place,))), raw=self.WAS)
        bend, places = lens_move.follow(state, Path(__file__), self.WAS, self.NOW, self.SIZE)
        there = bend.point(place)
        self.assertGreater(np.hypot(*(np.subtract(there, place) * self.SIZE)), 1.5)
        self.assertEqual(set(places), {'optics', 'portrait', 'match_regions'})
        for name, at in (('retouch', places['portrait'].people[0][0]), ('shape', places['portrait'].shape.people[0][0]),
                         ('match', match_region.who(places['match_regions'])), ('sky', places['optics'].sky.gaps[0])):
            np.testing.assert_allclose(at, there, atol=1e-3, err_msg=name)

    def test_nothing_with_a_place_is_not_touched(self):
        state = EditSettings(portrait=replace(Retouch(), smooth=.35, eye_veins=.2), match_regions=('hair',), raw=self.WAS)
        self.assertEqual(lens_move.follow(state, Path(__file__), self.WAS, self.NOW, self.SIZE)[1], {})

    def test_a_sky_brought_along_in_the_same_step_says_where_it_is_by_itself(self):
        plain = Optics()
        self.assertNotEqual(lens_move.places(plain), lens_move.places(replace(plain, sky=replace(plain.sky, gaps=((.1, .1),)))))


class Parts(as_the_file.Window):
    """A match on parts at the quality of the file (room 3) for a virtual copy (room 2): the file is read, not the copy's path."""
    locals().update(dict.fromkeys(name for name in dir(as_the_file.Window) if name.startswith('test')))

    def test_a_copy_reads_its_file(self):
        w = self.w
        w.settings.setValue(virtual_copies.TOLD, True)
        w._load_reference(self.folder / 'reference.tif', paths=(), weights=())
        self.wait(lambda: not w.reference_loading, 'reference')
        w.key_actions['virtual_copy'].trigger()
        self.wait(lambda: w.current is not None and number_of(w.current.path) == 1, 'copy')
        self.settled()
        read, larger, drawn = [], parts_final.larger_frame, parts_final.as_the_file
        with patch.object(parts_final, 'larger_frame', lambda photo, path, *more: read.append(path) or larger(photo, path, *more)), \
                patch.object(parts_final, 'as_the_file', lambda *all_: read.append(all_[5]) or drawn(*all_)):
            w.match_button.click()
            self.settled()
            w.region_row.group.button(3).click()
            self.settled()
            self.wait(lambda: w.parts_shown == (w.current, w.preview_revision), 'the picture as in the file')
        self.assertEqual((set(read), len(read) >= 2), ({self.folder / 'a.tif'}, True))


class Trip(trips.Trip):
    """Photoshop (room 1) with virtual copies and albums (room 2)."""
    locals().update(dict.fromkeys(name for name in dir(trips.Trip) if name.startswith('test')))         # (its tests are run where they stand)

    def setUp(self):
        super().setUp()
        self.settings.setValue(virtual_copies.TOLD, True)

    def shown(self):
        return [(shot.file.name, number_of(shot.path)) for shot in self.w.photos]

    def test_a_copy_goes_to_photoshop_and_its_file_stands_behind_the_photo_and_its_copies(self):
        self.open(2)
        w = self.w
        first = w.current.path
        w.key_actions['virtual_copy'].trigger()
        self.until(lambda: len(w.photos) == 3 and not w.jobs, 'copy')
        self.opened(path_of(first, 1))
        self.edited_in('swap')
        path = self.photos / 'IMG_0-編輯.tif'
        self.until(lambda: path in w.display_paths, 'back')
        order = [('IMG_0.jpg', 0), ('IMG_0.jpg', 1), ('IMG_0-編輯.tif', 0), ('IMG_1.jpg', 0)]
        self.assertEqual(self.shown(), order)
        self.until(lambda: not w.jobs, 'rest')
        w.browse_folder(self.photos)
        self.until(lambda: not w.jobs and len(w.photos) == 4, 'read again')
        self.assertEqual(self.shown(), order)

    def test_a_file_that_comes_back_while_an_album_is_open_does_not_join_the_photos_that_were_added(self):
        self.open(2)
        w = self.w
        first = w.current.path
        album = w.catalog.add_album('A')
        w.catalog.put_in_album(album.id, [(first, file_signature(first))])
        w._open_album(album)
        self.until(lambda: w.album is not None and len(w.photos) == 1 and not w.jobs, 'album')
        before = dict(w.imported_paths)
        path = self.photos / 'IMG_0-編輯.tif'
        tifffile.imwrite(path, np.zeros((60, 90, 3), np.uint16), photometric='rgb')
        w._bring_back(path, first)
        self.until(lambda: not w.jobs, 'back')
        self.assertEqual(dict(w.imported_paths), before)


class Fingers(side_by_side.Window):
    """Side by side (room 2) with two fingers on a touchpad (room 3)."""
    locals().update(dict.fromkeys(name for name in dir(side_by_side.Window) if name.startswith('test')))
    def pair(self):
        for name in 'ab':
            self.photo(name, side=1400)
        self.open(2)
        self.choose(0, 1)
        self.w.key_actions['side_by_side'].trigger()
        self.idle()
        return self.compare

    def test_a_slide_moves_both_and_a_pinch_zooms(self):
        c = self.pair()
        view, whole = c.view, c.view.scale(0)
        at = QPointF(view.rect().center()) - QPointF(view.width() / 4, 0)
        fingers.spread(view, .1, at=at)
        self.assertEqual(view.scale(0), whole)                      # (not far enough for a step)
        fingers.spread(view, .15, .15, at=at)
        self.assertGreater(view.scale(0), whole)
        self.assertEqual(view.scale(0), view.scale(1))
        self.idle()
        before = [pane.centre for pane in c.panes]
        self.assertTrue(fingers.slide(view, 30, 20))
        for pane, was in zip(c.panes, before):
            self.assertLess(pane.centre[0], was[0])
            self.assertLess(pane.centre[1], was[1])
        zoomed = view.scale(0)
        fingers.spread(view, -.15, -.15, -.15, -.15, at=at)
        self.assertLess(view.scale(0), zoomed)


if __name__ == '__main__':
    unittest.main()
