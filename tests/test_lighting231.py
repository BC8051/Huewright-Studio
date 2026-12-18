"""Procedural light shaft regression tests for render, edit, and export entry points."""
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
import tifffile

from tone_relay.color import build_cube
from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.exports import Formats, export_photo
from tone_relay.imaging import Optics, load_photo, render_color, scale_map
from tone_relay.preview import PreviewRenderer
from tone_relay.relight import LightShafts, decode_studio_lighting, procedural_shaft_field, shaft_grid, SHAFT_PRESETS
from tone_relay.retouch import Retouch


class ProceduralShafts(unittest.TestCase):
    def setUp(self):
        self.shafts = LightShafts(amount=.65, x=-.06, y=.24, azimuth=21, count=4, haze=.23)
        self.optics = Optics(light_shafts=self.shafts)
        self.shape = (366, 542)
        self.source = np.random.default_rng(7).integers(10496, 34800, (*self.shape, 3), dtype=np.uint16)

    def test_offline_and_reextract_render_and_export(self):
        with TemporaryDirectory() as folder, patch('tone_relay.imaging.depth_map') as depth, \
                patch('tone_relay.ai_masks.subject_probability') as subject:
            source = Path(folder) / 'source.png'
            Image.fromarray((self.source >> 8).astype(np.uint8)).save(source)
            pixels = load_photo(source).image
            live = PreviewRenderer(live=True)
            settled = PreviewRenderer(scopes=False)
            opts = (self.optics, Retouch(), (), None)
            proxy = live.render(pixels, (None,), *opts)[0]
            self.assertFalse(np.array_equal(proxy, live.working))
            output = settled.render(pixels, (None,), *opts)[0]
            self.assertFalse(np.array_equal(output, pixels))
            edit = decode_state(encode_state(EditSettings(optics=self.optics)))
            self.assertEqual(edit.optics, self.optics)
            exported, = export_photo(source, folder, 'edited', Formats(tiff=True), build_cube(), self.optics, state=edit)
            np.testing.assert_array_equal(tifffile.imread(exported), output)
            depth.assert_not_called()
            subject.assert_not_called()

    def test_no_change_from_disabled_zero_strength_or_zero_density(self):
        for settings in (dict(enabled=False), dict(amount=0.), dict(density=0.)):
            with self.subTest(settings=settings):
                optics = replace(self.optics, light_shafts=replace(self.shafts, **settings))
                self.assertIs(render_color(self.source, build_cube(), optics, use_gpu=False), self.source)

    def test_optional_assists_allow_rendering_when_models_cannot_run(self):
        optics = replace(self.optics, light_shafts=replace(self.shafts, use_depth=True, protect_subject=True))
        renderer = PreviewRenderer(scopes=False)
        with patch('tone_relay.imaging.depth_ready', return_value=False), \
                patch('tone_relay.imaging.depth_map') as depth, \
                patch('tone_relay.ai_masks.subject_probability', side_effect=ValueError('missing')), \
                self.assertLogs('tone_relay.imaging', 'WARNING'):
            assisted, *_, masks = renderer.render(self.source, (None,), optics, Retouch(), (), None)
            depth.assert_not_called()
        self.assertNotIn('_relight_depth', masks)
        self.assertNotIn('subject', masks)
        np.testing.assert_array_equal(assisted, render_color(self.source, build_cube(), self.optics, use_gpu=False))

    def test_manual_mask_can_protect_and_recover_part_of_a_beam(self):
        base = procedural_shaft_field(self.shafts, self.shape)
        y, x = np.unravel_index(np.argmax(base), self.shape)
        mask = dict(mask_x=(x + .5) / self.shape[1], mask_y=(y + .5) / self.shape[0])
        shield = replace(self.shafts, mask_mode='protect', **mask)
        self.assertGreater(base[y, x], .08)
        self.assertEqual(procedural_shaft_field(shield, self.shape)[y, x], 0.)
        matte = np.zeros(self.shape, np.float32)
        matte[max(0, y-16):y+17, max(0, x-16):x+17] = 1.
        self.assertEqual(procedural_shaft_field(self.shafts, self.shape, subject=matte)[y, x], 0.)
        restore = replace(shield, mask_mode='restore')
        self.assertGreater(procedural_shaft_field(restore, self.shape, subject=matte)[y, x], .08)

    def test_field_is_tile_consistent_and_seed_is_scoped(self):
        shape = (1297, 1921)
        grid = shaft_grid(shape)
        field = procedural_shaft_field(self.shafts, grid)
        np.testing.assert_array_equal(field, procedural_shaft_field(self.shafts, grid))
        changed = procedural_shaft_field(replace(self.shafts, seed=61), grid)
        self.assertGreater(np.max(np.abs(changed - field)), .01)
        map_image = Image.fromarray(field)
        whole = scale_map(map_image, shape, 0, shape[0])
        rows = list(range(0, shape[0], 96)) + [shape[0]]
        tiled = np.concatenate([scale_map(map_image, shape, a, b) for a, b in zip(rows, rows[1:])])
        np.testing.assert_allclose(whole, tiled, atol=1e-6, rtol=0.)
        large = np.full((*shape, 3), 18000, np.uint16)
        single = render_color(large, build_cube(), self.optics, use_gpu=False, workers=1)
        tiled = render_color(large, build_cube(), self.optics, use_gpu=False, workers=4)
        np.testing.assert_array_equal(single, tiled)

    def test_window_profile_limits_rays_to_the_aperture_front(self):
        shafts = replace(SHAFT_PRESETS[1][1], x=.47, y=.5, azimuth=42)
        actual = procedural_shaft_field(shafts, self.shape)
        x = int(self.shape[1] * shafts.x)
        self.assertEqual(actual[:, :x].max(), 0.)
        self.assertGreater(actual[:, x:].max(), .053)
        uniform_entrance = procedural_shaft_field(replace(shafts, window_aperture=False), self.shape)
        self.assertGreater(uniform_entrance[:, :x].max(), .02)

    def test_an_older_edit_replays_the_old_engine_even_when_disabled(self):
        record = asdict(replace(self.shafts, enabled=False, scope='background'))
        record.pop('engine')
        _, old = decode_studio_lighting({'light_shafts': record})
        self.assertEqual(old.engine, 'studio23')
        self.assertFalse(old.procedural)
        restored = decode_state(encode_state(EditSettings(optics=Optics(light_shafts=old))))
        self.assertEqual(restored.optics.light_shafts, old)
        record.pop('legacy')
        _, older = decode_studio_lighting({'light_shafts': record})
        self.assertTrue(older.legacy)
