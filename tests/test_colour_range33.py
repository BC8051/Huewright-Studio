"""3.3: a selection by colour, 顏色範圍 (colour_range.py): a kind of mask that names its colour and range."""
from dataclasses import replace
import json
import unittest
import zlib

import numpy as np

from tone_relay import ai_masks, colour_range as C, copy_settings, frame_change, people_select
from tone_relay.ai_masks import AI_MASK_LABELS
from tone_relay.edit_state import EditSettings, decode_state, encode_state, feature_levels
from tone_relay.imaging import LightMask, MaskPart, Optics, render_mask_requests

RED, GREEN, GREY = (.8, .15, .12), (.15, .6, .2), (.5, .5, .5)


def photo():
    """1600 x 1000, four stripes: red, the same red in the shade, green, grey."""
    image = np.zeros((1000, 1600, 3), np.float32)
    for index, colour in enumerate((RED, tuple(v * .55 for v in RED), GREEN, GREY)):
        image[:, index * 400:(index + 1) * 400] = colour
    return np.round(image * 65535).astype(np.uint16)


def record(state):
    return json.loads(zlib.decompress(encode_state(state)))['settings']


class Kind(unittest.TestCase):
    def test_a_kind_names_the_colour_and_the_range(self):
        kind = C.kind_of((.81234, .3, 1.7), .356)
        self.assertEqual(kind, 'colour@0.8123,0.3000,1.0000/0.36')
        self.assertEqual(C.parse(kind), ((.8123, .3, 1.), .36))
        self.assertEqual(C.kind_of(RED), 'colour@0.8000,0.1500,0.1200/0.35')
        self.assertEqual(C.with_range(C.kind_of(RED), .8), C.kind_of(RED, .8))
        self.assertEqual(C.with_range('sky', .8), 'sky')
        self.assertEqual(C.clean('colour@.5,.25,1/.5'), 'colour@0.5000,0.2500,1.0000/0.50')

    def test_what_makes_no_sense_is_no_kind(self):
        for kind in ('colour', 'colour@', 'colour@.5,.5/.3', 'colour@.5,.5,.5', 'colour@a,b,c/.3', 'colour@.5,.5,2/.3',
                     'colour@.5,.5,.5/7', 'colour@nan,.5,.5/.3', 'colour@.5,.5,.5,.5/.3', 'person@.5,.5/whole', None, 3,
                     'colour@' + '0' * 80):
            self.assertIsNone(C.parse(kind), kind)
        self.assertIsNone(C.clean('colour@1,2,3/1'))

    def test_it_is_a_selection_without_being_listed(self):
        kind = C.kind_of(RED)
        self.assertIn(kind, AI_MASK_LABELS)
        self.assertEqual(AI_MASK_LABELS[kind], '顏色範圍')
        self.assertEqual(AI_MASK_LABELS.get(kind), '顏色範圍')
        self.assertNotIn(kind, list(AI_MASK_LABELS))
        self.assertFalse(people_select.is_kind(kind))
        self.assertEqual(AI_MASK_LABELS[people_select.kind_of((.5, .5))], people_select.LABEL)
        mask = C.mask_for(RED, .5)
        self.assertEqual((mask.kind, mask.feather, mask.exposure, mask.is_ai), (C.kind_of(RED, .5), 0., 0., True))
        part = C.part_for(GREEN, mode='subtract')
        self.assertEqual((part.kind, part.mode, part.feather, part.is_ai), (C.kind_of(GREEN), 'subtract', 0., True))


class Selection(unittest.TestCase):
    def test_the_colour_that_was_clicked_is_sampled(self):
        image = photo()
        np.testing.assert_allclose(C.sample(image, (.125, .5)), RED, atol=1e-4)
        np.testing.assert_allclose(C.sample(image, (.625, .5)), GREEN, atol=1e-4)
        image[500, 200] = 65535                                         # one speck does not decide
        np.testing.assert_allclose(C.sample(image, (200 / 1599, 500 / 999)), RED, atol=1e-4)
        np.testing.assert_allclose(C.sample(image, (0., 0.)), RED, atol=1e-4)      # (at the corner)
        self.assertEqual(len(C.sample(image, (7., -3.))), 3)

    def test_what_has_the_colour_is_selected_in_the_light_and_in_the_shade(self):
        matte = C.matte(photo(), C.kind_of(RED))
        self.assertEqual((matte.shape, matte.dtype), ((960, 1536), np.float32))
        red, shade, green, grey = (float(matte[480, x]) for x in (190, 570, 960, 1340))
        self.assertGreater(red, .99)
        self.assertGreater(shade, .5)                                   # (a red dress in the shade is the same dress)
        self.assertLess(green, .01)
        self.assertLess(grey, .01)

    def test_the_range_takes_more_or_less(self):
        narrow, wide = (C.matte(photo(), C.kind_of(RED, amount)) for amount in (0., 1.))
        self.assertGreater(float(narrow[480, 190]), .99)
        self.assertLess(float(narrow[480, 570]), .01)                   # (at the narrowest: the very colour)
        self.assertGreater(float(wide[480, 570]), .99)
        self.assertLess(float(wide[480, 960]), .01)
        self.assertGreaterEqual(float((wide - narrow).min()), 0.)

    def test_a_grey_selects_greys_by_their_lightness(self):
        image = photo()
        image[:, :400] = 8000                                           # a dark grey
        matte = C.matte(image, C.kind_of(GREY, .2))
        self.assertGreater(float(matte[480, 1340]), .99)
        self.assertLess(float(matte[480, 190]), .01)
        self.assertLess(float(matte[480, 960]), .01)

    def test_a_small_frame_is_not_enlarged_and_other_kinds_are_none(self):
        self.assertEqual(C.matte(photo()[:100, :160], C.kind_of(RED)).shape, (100, 160))
        self.assertIsNone(C.matte(photo(), 'sky'))

    def test_resolved_with_the_other_selections_without_a_model(self):
        image, cache = photo(), {}
        mask = C.mask_for(RED)
        mattes = ai_masks.resolve_ai_mattes(image, (mask,), cache)
        np.testing.assert_array_equal(mattes[mask.kind], C.matte(image, mask.kind))
        self.assertIs(ai_masks.resolve_ai_mattes(image, (mask,), cache)[mask.kind], mattes[mask.kind])       # (kept)
        exported = ai_masks.resolve_ai_mattes(image, (mask,), None, require_active=True)
        np.testing.assert_array_equal(exported[mask.kind], mattes[mask.kind])    # (the file has what the window has)
        self.assertNotIn('_failed', mattes)

    def test_in_a_mask_with_parts(self):
        mask = LightMask('linear', (0., 0.), (1., 0.), exposure=.5, feather=1., parts=(C.part_for(RED, mode='intersect'),))
        self.assertEqual({request.kind for request in render_mask_requests(Optics(masks=(mask,)))}, {'linear', C.kind_of(RED)})
        mattes = ai_masks.resolve_ai_mattes(photo(), render_mask_requests(Optics(masks=(mask,))), {})
        primary, operand = mask.matte_inputs(mattes)
        cover = mask.coverage((100, 160), matte=primary, operand=operand)
        self.assertGreater(float(cover[50, 5]), .5)
        self.assertLess(float(cover[50, 100]), .01)                     # (green: not in the intersection)


class Records(unittest.TestCase):
    def state(self):
        return replace(EditSettings(), optics=Optics(masks=(
            replace(C.mask_for(RED, .4), exposure=.5),
            LightMask('sky', (.5, .5), (.75, .5), exposure=.2, feather=0., parts=(C.part_for(GREEN, .2, 'subtract'),)))))

    def test_a_record_keeps_it_and_has_no_new_field(self):
        state = self.state()
        self.assertEqual(decode_state(encode_state(state)).optics.masks, state.optics.masks)
        stored = record(state)['optics']['masks'][0]
        self.assertEqual(stored['kind'], 'colour@0.8000,0.1500,0.1200/0.40')
        plain = record(replace(EditSettings(), optics=Optics(masks=(LightMask('sky', (.5, .5), (.75, .5), exposure=.5, feather=0.),))))
        self.assertEqual(set(stored), set(plain['optics']['masks'][0]))
        self.assertEqual(feature_levels(state)['masks'], 4)
        self.assertNotIn('colour@', json.dumps(record(EditSettings())))

    def test_a_kind_that_makes_no_sense_is_left_out(self):
        data = json.loads(zlib.decompress(encode_state(self.state())))
        data['settings']['optics']['masks'][0]['kind'] = 'colour@9,9,9/1'
        data['settings']['optics']['masks'][1]['parts'][0]['kind'] = 'colour@red'
        read = decode_state(zlib.compress(json.dumps(data).encode())).optics.masks
        self.assertEqual([mask.kind for mask in read], ['sky'])
        self.assertEqual(read[0].parts, ())

    def test_it_stays_as_it_is_on_another_frame_and_is_pasted_with_the_masks(self):
        state = self.state()
        moved = frame_change.moved(state, frame_change.Change((1000, 1000), (800, 1000)))
        self.assertEqual([mask.kind for mask in moved.optics.masks], [mask.kind for mask in state.optics.masks])
        self.assertEqual(copy_settings.chosen(state, EditSettings(), {'masks'})['optics'].masks, state.optics.masks)


if __name__ == '__main__':
    unittest.main()
