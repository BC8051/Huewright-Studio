"""3.3: a thing of the photo as a selection, 物件 (object_select.py): the kind, the model's contract, the cache, records.

The network is stood in for: what it is asked and what is done with its answer is what is tested. The real MobileSAM was
run on photographs outside the repository (docs/studio/OBJECT-3.3.md).
"""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

import numpy as np

from tone_relay import ai_masks, copy_settings, frame_change, lens_move, object_select as O
from tone_relay.ai_masks import AI_MASK_LABELS
from tone_relay.edit_state import FEATURES, EditSettings, decode_state, encode_state, feature_levels
from tone_relay.imaging import LightMask, Optics, render_mask_requests
from tone_relay.model_store import FULL_PACKAGE_MODELS, OBJECT, QUALITY_PROFILES, REGISTRY, ModelStore

BOX = O.box_kind((.25, .2), (.5, .8))
STROKE = O.stroke_kind([(.6, .3), (.7, .5), (.8, .7)])
FILES = Path('encoder.onnx'), Path('decoder.onnx')


def photo():
    """1600 x 1000: a dark wall with a light thing on it (columns 400-800, rows 200-800)."""
    image = np.full((1000, 1600, 3), 5000, np.uint16)
    image[200:800, 400:800] = 50000
    return image


def record(state):
    return json.loads(zlib.decompress(encode_state(state)))['settings']


class Decoder:
    """SAM's decoder: answers a box with what is inside it, points with a disc round each; four masks, the first the surest."""

    def __init__(self):
        self.asked = []

    def run(self, names, feed):
        self.asked.append(feed)
        h, w = (int(v) for v in feed['orig_im_size'])
        rows, columns = np.mgrid[:h, :w]
        scale = w / 1024
        mask = np.zeros((h, w), bool)
        coords, labels = feed['point_coords'][0] * scale, feed['point_labels'][0]
        if 2 in labels:
            (x0, y0), (x1, y1) = coords[labels == 2][0], coords[labels == 3][0]
            mask |= (columns >= x0) & (columns < x1) & (rows >= y0) & (rows < y1)
        for x, y in coords[labels == 1]:
            mask |= np.hypot(columns - x, rows - y) < .06 * w
        logits = np.where(mask, 9., -9.).astype(np.float32)
        return np.stack([logits, -logits, logits * 0 - 9, logits * 0 - 9])[None], np.array([[.9, .2, .1, .1]], np.float32), None


class Encoder:
    def __init__(self):
        self.asked = []

    def run(self, names, feed):
        self.asked.append(feed['input_image'])
        return [np.zeros((1, 256, 64, 64), np.float32)]


class Given(unittest.TestCase):
    """The model installed, its two networks stood in for."""

    def setUp(self):
        self.encoder, self.decoder = Encoder(), Decoder()
        for name, value in (('model_files', lambda: FILES), ('_open', lambda files: (self.encoder, self.decoder))):
            patcher = patch.object(O, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)


class Kind(unittest.TestCase):
    def test_a_rectangle_and_a_stroke(self):
        self.assertEqual(O.box_kind((.5, .8), (.25, .2)), 'object@box:0.2500,0.2000,0.5000,0.8000')        # (dragged any way)
        self.assertEqual(BOX, 'object@box:0.2500,0.2000,0.5000,0.8000')
        self.assertEqual(O.parse(BOX), ('box', (.25, .2, .5, .8)))
        self.assertEqual(STROKE, 'object@pts:0.6000,0.3000;0.7000,0.5000;0.8000,0.7000')
        self.assertEqual(O.parse(STROKE), ('pts', ((.6, .3), (.7, .5), (.8, .7))))
        self.assertEqual(O.box_kind((-1, .2), (7, .8)), 'object@box:0.0000,0.2000,1.0000,0.8000')
        self.assertIsNone(O.stroke_kind([]))

    def test_a_long_stroke_keeps_points_evenly_along_it(self):
        points = [(.1 + .008 * index, .5) for index in range(101)]          # from .1 to .9
        kind = O.stroke_kind(points)
        how, kept = O.parse(kind)
        self.assertEqual((how, len(kept)), ('pts', O.MOST))
        self.assertEqual((kept[0], kept[-1]), ((.1, .5), (.9, .5)))
        np.testing.assert_allclose(np.diff([x for x, _ in kept]), .8 / (O.MOST - 1), atol=.009)
        self.assertLessEqual(len(kind), 220)
        self.assertEqual(O.stroke_kind([(.3, .3)] * 50), 'object@pts:0.3000,0.3000')      # (a click is one point)

    def test_what_makes_no_sense_is_no_kind(self):
        for kind in ('object', 'object@', 'object@box:.1,.2,.3', 'object@box:.5,.2,.1,.8', 'object@box:a,b,c,d', 'object@pts:',
                     'object@pts:.1', 'object@pts:.1,.2,.3', 'object@pts:2,.5', 'object@pts:nan,.5', 'object@ring:.1,.2',
                     'object@pts:' + ';'.join(['.1,.1'] * 9), 'person@.5,.5/whole', None, 5, 'object@pts:' + '0' * 300):
            self.assertIsNone(O.parse(kind), kind)
            self.assertIsNone(O.clean(kind))
        self.assertEqual(O.clean('object@box:.1,.2,.3,.4'), 'object@box:0.1000,0.2000,0.3000,0.4000')
        self.assertEqual(O.clean('object@pts:.1,.2;.3,.4'), 'object@pts:0.1000,0.2000;0.3000,0.4000')

    def test_it_is_an_ai_selection_without_being_listed(self):
        for kind in (BOX, STROKE):
            self.assertIn(kind, AI_MASK_LABELS)
            self.assertEqual(AI_MASK_LABELS[kind], 'AI 物件')
            self.assertNotIn(kind, list(AI_MASK_LABELS))
        mask = O.mask_for(BOX)
        self.assertEqual((mask.kind, mask.feather, mask.exposure, mask.is_ai), (BOX, 0., 0., True))
        part = O.part_for(STROKE, 'subtract')
        self.assertEqual((part.kind, part.mode, part.feather, part.is_ai), (STROKE, 'subtract', 0., True))


class Model(Given):
    def test_the_photo_as_the_encoder_takes_it(self):
        frame, size = O.frame_for(photo())
        self.assertEqual((frame.shape, frame.dtype, size), ((640, 1024, 3), np.float32, (1024, 640)))
        self.assertAlmostEqual(float(frame[320, 384, 0]), 50000 / 65535 * 255, places=2)       # (0..255, not normalised)
        tall, size = O.frame_for(np.zeros((1600, 800, 3), np.uint8) + 255)
        self.assertEqual((tall.shape, size, float(tall.max())), ((1024, 512, 3), (512, 1024), 255.))

    def test_what_the_decoder_is_asked(self):
        coords, labels = O.prompt(BOX, (1024, 640))
        np.testing.assert_allclose(coords, [[[256, 128], [512, 512]]])
        np.testing.assert_array_equal(labels, [[2, 3]])
        coords, labels = O.prompt(STROKE, (1024, 640))
        np.testing.assert_allclose(coords[0, :3], [[614.4, 192], [716.8, 320], [819.2, 448]], rtol=1e-5)
        np.testing.assert_array_equal(labels, [[1, 1, 1, -1]])          # (and the point that stands in for no box)
        self.assertEqual((coords.dtype, labels.dtype, coords.shape), (np.float32, np.float32, (1, 4, 2)))
        O.select(np.zeros((1, 256, 64, 64), np.float32), (1024, 640), BOX, (100, 160), FILES)
        feed = self.decoder.asked[-1]
        self.assertEqual(set(feed), {'image_embeddings', 'point_coords', 'point_labels', 'mask_input', 'has_mask_input', 'orig_im_size'})
        self.assertEqual(float(feed['has_mask_input'][0]), 0.)
        np.testing.assert_array_equal(feed['orig_im_size'], [100, 160])

    def test_the_surest_answer_is_taken_and_a_wrong_one_refused(self):
        found = O.select(np.zeros((1, 256, 64, 64), np.float32), (1024, 640), BOX, (100, 160), FILES)
        self.assertEqual((found.shape, found.dtype), ((100, 160), np.float32))
        self.assertGreater(float(found[50, 60]), .99)
        self.assertLess(float(found[50, 120]), .01)
        with patch.object(self.decoder, 'run', lambda names, feed: (np.full((1, 4, 100, 160), np.nan, np.float32), np.ones((1, 4), np.float32), None)):
            with self.assertRaises(ValueError):
                O.select(np.zeros((1, 256, 64, 64), np.float32), (1024, 640), BOX, (100, 160), FILES)
        with patch.object(self.encoder, 'run', lambda names, feed: [np.zeros((1, 256, 32, 32), np.float32)]):
            with self.assertRaises(ValueError):
                O.embed(photo(), FILES)


class Selection(Given):
    def test_the_thing_with_the_photos_own_edge(self):
        matte = O.matte(photo(), O.box_kind((.247, .197), (.503, .803)), {})       # the model's answer: a few px wider than the thing
        self.assertEqual((matte.shape, matte.dtype), ((960, 1536), np.float32))
        self.assertGreater(float(matte[480, 576]), .99)
        self.assertGreater(float(matte[480, 388]), .9)                  # (the thing begins at column 384 of the matte)
        self.assertLess(float(matte[480, 381]), .7)                     # (the answer began at 379: drawn in to the thing's own edge)
        self.assertEqual(float(matte[480, 1200]), 0.)
        self.assertEqual(float(matte[20, 20]), 0.)

    def test_the_photo_is_looked_at_once_for_all_its_things(self):
        image, cache = photo(), {}
        mattes = ai_masks.resolve_ai_mattes(image, (O.mask_for(BOX), O.mask_for(STROKE)), cache)
        self.assertEqual(set(mattes), {BOX, STROKE})
        self.assertEqual((len(self.encoder.asked), len(self.decoder.asked)), (1, 2))
        self.assertGreater(float(mattes[STROKE][480, 1075]), .9)        # (round the middle point of the stroke)
        again = ai_masks.resolve_ai_mattes(image, (O.mask_for(BOX),), cache)
        self.assertIs(again[BOX], mattes[BOX])
        ai_masks.resolve_ai_mattes(image, (O.mask_for(O.box_kind((.1, .1), (.3, .3))),), cache)
        self.assertEqual((len(self.encoder.asked), len(self.decoder.asked)), (1, 3))
        with patch.object(O, 'model_files', lambda: (Path('other.onnx'), Path('decoder.onnx'))):       # another model: looked at again
            ai_masks.resolve_ai_mattes(image, (O.mask_for(O.box_kind((.1, .1), (.4, .4))),), cache)
        self.assertEqual(len(self.encoder.asked), 2)

    def test_the_window_and_the_file_have_the_same(self):
        image = photo()
        shown = ai_masks.resolve_ai_mattes(image, (O.mask_for(BOX),), {})[BOX]
        written = ai_masks.resolve_ai_mattes(image, (O.mask_for(BOX),), None, require_active=True)[BOX]
        np.testing.assert_array_equal(shown, written)

    def test_in_a_mask_with_parts(self):
        mask = LightMask('linear', (0., 0.), (1., 0.), exposure=.5, feather=1., parts=(O.part_for(BOX, 'intersect'),))
        self.assertEqual({request.kind for request in render_mask_requests(Optics(masks=(mask,)))}, {'linear', BOX})
        mattes = ai_masks.resolve_ai_mattes(photo(), render_mask_requests(Optics(masks=(mask,))), {})
        cover = mask.coverage((100, 160), matte=mask.matte_inputs(mattes)[0], operand=mask.matte_inputs(mattes)[1])
        self.assertGreater(float(cover[50, 60]), .2)
        self.assertLess(float(cover[50, 120]), .01)

    def test_nothing_found_is_nothing(self):
        with patch.object(self.decoder, 'run', lambda names, feed: (np.full((1, 4, 960, 1536), -9., np.float32), np.ones((1, 4), np.float32), None)):
            self.assertFalse(O.matte(photo(), BOX, {}).any())
        self.assertIsNone(O.matte(photo(), 'sky', {}))


class WithoutTheModel(unittest.TestCase):
    def test_the_photo_is_shown_and_says_what_to_install_and_an_export_stops(self):
        with patch.object(O, 'model_files', lambda: None):
            self.assertFalse(O.available())
            masks = (O.mask_for(BOX), LightMask('bright_range', (0., 0.), (1., 1.)))
            mattes = ai_masks.resolve_ai_mattes(photo(), masks, {})
            self.assertNotIn(BOX, mattes)
            self.assertIn('bright_range', mattes)                       # (the other masks are there)
            self.assertEqual(mattes['_failed'], {BOX: O.NEEDS})
            with self.assertRaises(ValueError) as error:
                ai_masks.resolve_ai_mattes(photo(), masks, {}, require_active=True)
            self.assertEqual(str(error.exception), O.NEEDS)

    def test_a_model_that_cannot_run_is_named(self):
        def broken(files):
            raise MemoryError()
        with patch.object(O, 'model_files', lambda: FILES), patch.object(O, '_open', broken):
            mattes = ai_masks.resolve_ai_mattes(photo(), (O.mask_for(BOX),), {})
            self.assertEqual(mattes['_failed'], {BOX: O.FAILED})
            with self.assertRaises(ValueError) as error:
                ai_masks.resolve_ai_mattes(photo(), (O.mask_for(BOX),), {}, require_active=True)
            self.assertEqual(str(error.exception), O.FAILED)

    def test_the_model_is_offered_by_the_library_and_in_no_package(self):
        self.assertIn(OBJECT, REGISTRY)
        self.assertNotIn(OBJECT, FULL_PACKAGE_MODELS)
        self.assertFalse(any(OBJECT in models for models in QUALITY_PROFILES.values()))
        self.assertIsNone(OBJECT.bundled)
        self.assertEqual((OBJECT.license, len(OBJECT.files), OBJECT.size), ('Apache-2.0', 2, 28157093 + 16496559))
        self.assertTrue(all('/resolve/0d3b403339b4674a82493d5e97964dd78089ddc8/' in file.url for file in OBJECT.files))
        with TemporaryDirectory() as folder:
            manager = ModelStore(folder)
            self.assertFalse(manager.installed(OBJECT))
            self.assertIsNone(manager.active('object'))
            self.assertIsNone(manager.model_path('object'))
            self.assertFalse(manager.lost(OBJECT))                      # (never here: not lost)
            with patch('tone_relay.model_store.store', lambda: manager):
                self.assertIsNone(O.model_files())
        licence = (Path(O.__file__).with_name('assets') / 'LICENSE-MobileSAM.txt').read_text(encoding='utf-8')
        self.assertIn('Apache License', licence)
        self.assertIn('0d3b403339b4674a82493d5e97964dd78089ddc8', licence)


class Records(unittest.TestCase):
    def state(self):
        return replace(EditSettings(), optics=Optics(masks=(
            replace(O.mask_for(BOX), exposure=.5),
            LightMask('sky', (.5, .5), (.75, .5), exposure=.2, feather=0., parts=(O.part_for(STROKE, 'subtract'),)),
            LightMask('subject', (.5, .5), (.75, .5), exposure=.2, feather=0., operation='subtract', operand=BOX))))

    def test_a_record_keeps_it_and_has_no_new_field(self):
        state = self.state()
        self.assertEqual(decode_state(encode_state(state)).optics.masks, state.optics.masks)
        stored = record(state)['optics']['masks'][0]
        self.assertEqual(stored['kind'], BOX)
        plain = record(replace(EditSettings(), optics=Optics(masks=(LightMask('sky', (.5, .5), (.75, .5), exposure=.5, feather=0.),))))
        self.assertEqual(set(stored), set(plain['optics']['masks'][0]))
        self.assertEqual((feature_levels(state)['masks'], FEATURES['masks']), (4, 4))
        self.assertNotIn('object@', json.dumps(record(EditSettings())))

    def test_a_kind_that_makes_no_sense_is_left_out(self):
        data = json.loads(zlib.decompress(encode_state(self.state())))
        masks = data['settings']['optics']['masks']
        masks[0]['kind'] = 'object@box:.9,.9,.1,.1'
        masks[1]['parts'][0]['kind'] = 'object@pts:'
        masks[2]['operand'] = 'object@box'
        read = decode_state(zlib.compress(json.dumps(data).encode())).optics.masks
        self.assertEqual([mask.kind for mask in read], ['sky', 'subject'])
        self.assertEqual((read[0].parts, read[1].operand), ((), ''))

    def test_the_places_go_along_to_another_frame(self):
        moved = frame_change.moved(self.state(), frame_change.Change((1000, 1000), (800, 1000))).optics.masks
        self.assertEqual(moved[0].kind, O.box_kind((.3125, .2), (.625, .8)))
        self.assertEqual(moved[1].parts[0].kind, O.stroke_kind([(.75, .3), (.875, .5), (1., .7)]))
        self.assertEqual(moved[2].operand, moved[0].kind)

    def test_the_places_follow_a_change_of_the_lens_correction(self):
        radii = lens_move._RADII
        bend = lens_move.Bend((1000, 1000), (1000, 1000), before=tuple(radii), after=tuple(radii * (1 + .08 * radii * radii)))
        state = replace(EditSettings(), optics=Optics(masks=(O.mask_for(O.box_kind((.1, .1), (.5, .5))),)))
        kind = lens_move.moved(state, bend)['optics'].masks[0].kind
        how, (x0, y0, x1, y1) = O.parse(kind)
        expected = bend.point((.1, .1))
        self.assertNotAlmostEqual(expected[0], .1, places=3)
        np.testing.assert_allclose((x0, y0, x1, y1), (*expected, .5, .5), atol=1e-4)      # (the corner moves, the centre stays)

    def test_pasted_with_the_masks_it_means_the_same_places(self):
        state = self.state()
        self.assertEqual(copy_settings.chosen(state, EditSettings(), {'masks'})['optics'].masks, state.optics.masks)


if __name__ == '__main__':
    unittest.main()
