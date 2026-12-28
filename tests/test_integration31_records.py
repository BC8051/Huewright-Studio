"""3.1, the three features together: what is stored, copied and handed on (integration test, area A).

A photo names the retouching steps it was made with (`Retouch.method`), the version of its lamps (`Optics.light_model`) and
whether its lens stays uncorrected for the sake of older edits (`EditSettings.lens_kept`). No way of copying may change a part
of a photo that was not copied.
"""
from dataclasses import replace
import unittest
from unittest.mock import patch

import test_shortcuts25 as keys

from tone_relay import copy_settings, look_thumbnail
from tone_relay.color import Color
from tone_relay.edit_state import EditSettings
from tone_relay.reshape import Reshape
from tone_relay.retouch import METHOD, Retouch, Stroke

HEAL = Stroke('heal', ((.5, .5),), .02, 1.)
OLD_SPOTS = EditSettings(portrait=Retouch(method=1), strokes=(HEAL,))      # a photo of 3.0.1 with its dust healed, as it is read
NEW_SPOTS = EditSettings(strokes=(HEAL,))


def paste(source, target, groups=copy_settings.DEFAULT):
    return replace(target, **copy_settings.chosen(source, target, groups))


class Method(unittest.TestCase):
    """The strokes are not among what is copied unless the user asks for them: they keep the steps they were drawn with."""

    def test_a_source_without_retouching_leaves_the_healed_spots_as_they_are(self):
        for portrait in (Retouch(), Retouch(shape=Reshape(waist=.2))):
            source = EditSettings(grade=Color(exposure=.5), portrait=portrait)
            made = paste(source, OLD_SPOTS)
            self.assertEqual((made.portrait, made.strokes, made.grade.exposure), (replace(portrait, method=1), (HEAL,), .5))

    def test_healed_spots_that_were_not_copied_hand_no_method_on(self):
        source = replace(OLD_SPOTS, grade=Color(exposure=.5))
        self.assertEqual(paste(source, EditSettings()).portrait, Retouch())         # (its next retouch has the steps of today)
        self.assertEqual(paste(source, NEW_SPOTS).portrait.method, METHOD)

    def test_a_retouch_and_copied_spots_take_their_method_along(self):
        source = EditSettings(portrait=Retouch(acne=.5, method=1))
        self.assertEqual(paste(source, EditSettings()).portrait, source.portrait)
        for source, target in ((OLD_SPOTS, EditSettings()), (OLD_SPOTS, NEW_SPOTS), (NEW_SPOTS, OLD_SPOTS)):
            made = paste(source, target, copy_settings.IDS)
            self.assertEqual((made.portrait, made.strokes), (source.portrait, source.strokes))
        idle = EditSettings(portrait=Retouch(method=1))                             # (its sliders were set back to 0)
        self.assertEqual(paste(idle, OLD_SPOTS, copy_settings.IDS).portrait, Retouch())


class Thumbnails(unittest.TestCase):
    def test_the_spots_are_drawn_with_the_method_of_the_photo(self):
        import numpy as np
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from tone_relay import preview
        drawn = []

        def render(self, source, color, optics, portrait, *_, **__):
            drawn.append(portrait)
            return (np.zeros((40, 60, 3), np.uint16),)
        with TemporaryDirectory() as folder, patch.object(preview.PreviewRenderer, 'render', render):
            path = keys.photo(Path(folder) / 'a.jpg')
            for state in (OLD_SPOTS, NEW_SPOTS):
                look_thumbnail.render(path, state)
        self.assertEqual([portrait.method for portrait in drawn], [1, METHOD])


class Window(keys.Window):
    def setUp(self):
        super().setUp()
        self.detections = []
        self.w._request_detection = lambda *_, **__: self.detections.append(self.w.current.path.name)

    def give(self, row, state):
        for name, value in state.changes().items():
            setattr(self.w.photos[row], name, value)

    def test_a_photo_with_healed_spots_alone_is_not_searched_for_faces(self):
        """(3.0.1 did not; a photo of that version names method 1, which is no retouch by itself.)"""
        self.give(1, OLD_SPOTS)
        self.show(1)
        self.w._show_photo(self.w.current)
        self.settled()
        self.assertEqual(self.detections, [])
        self.give(1, replace(OLD_SPOTS, portrait=Retouch(smooth=.3, method=1)))
        self.w._show_photo(self.w.current)
        self.settled()
        self.assertEqual(set(self.detections), {'photo1.jpg'})

    def test_the_batch_offers_no_retouch_where_there_is_none(self):
        self.give(0, OLD_SPOTS)
        self.show(0)
        asked = []
        with patch.object(self.w, '_ask_export', side_effect=lambda *_, **values: asked.append(values['stylize_portraits'])):
            self.w._export_batch()
            self.give(0, replace(OLD_SPOTS, portrait=Retouch(smooth=.3, method=1)))
            self.w._export_batch()
        self.assertEqual(asked, [False, True])

    def test_a_batch_with_the_retouch_of_this_photo_and_the_spots_of_the_others(self):
        self.give(1, OLD_SPOTS)
        shape = Retouch(shape=Reshape(waist=.2))
        shot = self.w.photos[1]
        self.assertEqual(self.w._snapshot(shot, shape).portrait, replace(shape, method=1))
        self.assertEqual(self.w._snapshot(self.w.photos[2], shape).portrait, shape)

    def test_a_batch_says_that_the_lens_was_kept(self):
        """(It is written into the DNG with the RAW data; settings copied from that file would switch off the correction
        of other photos.)"""
        from tone_relay import batch
        for shot, kept in zip(self.w.photos, (True, False)):
            shot.raw, shot.lens_kept = replace(shot.raw, lens_correction='off'), kept
        states = []
        with patch.object(batch, 'export_groups', side_effect=lambda *args, **_: states.append(args[8])):
            from tone_relay.exports import Formats
            batch.process_batch([self.w._snapshot(shot) for shot in self.w.photos[:2]], destination=self.folder,
                                formats=Formats(tiff=True))
        self.assertEqual([(state.raw.lens_correction, state.lens_kept) for state in states], [('off', True), ('off', False)])


