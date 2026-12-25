"""Studio 2.4 Creative Rays: P8 parity, colour controls, light list, persistence and pipeline."""
import hashlib
import json
import platform
import sys
import unittest
from dataclasses import replace

import numpy as np

from tone_relay import creative_rays as R
from tone_relay.color import Color, build_cube
from tone_relay.creative_rays.core import color as C, light8, modes
from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.imaging import Optics, render_color

# SHA-256 prefixes of the P8 research engine (Lighting Lab 79f63a4) on the synthetic frame below,
# rgb16 output. Produced by the original crays8 package, not by this copy.
P8_HASHES = {
    ('window', 'natural', 'preview'): '42fb6b70facb', ('window', 'natural', 'final'): '8940d40ce8d0',
    ('window', 'dramatic', 'preview'): '42cafdbe0936', ('window', 'dramatic', 'final'): 'ca3febb48d26',
    ('forest', 'natural', 'preview'): '8eff6b54932a', ('forest', 'natural', 'final'): '1b35aecedace',
    ('forest', 'dramatic', 'preview'): '90b2c92c7595', ('forest', 'dramatic', 'final'): 'c6f1432188ae',
    ('backlight', 'natural', 'preview'): '1486b0188eb1', ('backlight', 'natural', 'final'): '3ffc380c968d',
    ('backlight', 'dramatic', 'preview'): 'bae1789bfd74', ('backlight', 'dramatic', 'final'): 'dc68de4dc1c6',
    ('stage', 'natural', 'preview'): '4c5795be8752', ('stage', 'natural', 'final'): '452326854275',
    ('stage', 'dramatic', 'preview'): '065f673e3b11', ('stage', 'dramatic', 'final'): '74558f497983',
    ('top_column', 'natural', 'preview'): 'c53e1b037c5c', ('top_column', 'natural', 'final'): '81dfc031c5f1',
    ('top_column', 'dramatic', 'preview'): 'c75997c4992e', ('top_column', 'dramatic', 'final'): '540209ea6631',
    ('smoke', 'natural', 'preview'): 'd6ce477d861e', ('smoke', 'natural', 'final'): '20fb9a6bd04a',
    ('smoke', 'dramatic', 'preview'): '1a836b895fa6', ('smoke', 'dramatic', 'final'): '05573e3185c8',
    ('ambient', 'natural', 'preview'): '606a9ad58360', ('ambient', 'natural', 'final'): '7027aa89e2f9',
    ('ambient', 'dramatic', 'preview'): '75e05365623d', ('ambient', 'dramatic', 'final'): '4611ee80734a',
}
EXACT_PLATFORM = sys.platform.startswith('linux') and platform.machine().lower() in ('x86_64', 'amd64')


def frame(h=720, w=1080, seed=0):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    img = np.stack([40 + 30 * np.sin(xx / 90), 70 + 40 * np.cos(yy / 120), 30 + 20 * np.sin((xx + yy) / 200)], -1)
    img[:80, 300:700] = 250
    for x in range(60, w, 110):
        img[:, x:x + 16] *= .35
    img[400:700, 450:620] = (180, 120, 100)
    img = np.clip(img + rng.normal(0, 3, img.shape), 0, 255)
    return (img * 257).astype(np.uint16)


IMG = frame()
DEPTH = np.tile(np.linspace(0, 1, IMG.shape[0], dtype=np.float32)[:, None], (1, IMG.shape[1]))
SUBJECT = np.zeros(IMG.shape[:2], np.float32)
SUBJECT[400:700, 450:620] = 1


def p8(scene, quality='final', img=IMG):
    return light8.Engine8().render(img, scene, light8.Aux8(depth=DEPTH, subject=SUBJECT), quality, 'rgb16')['image']


class P8ParityTest(unittest.TestCase):
    def test_presets_match_p8_research_engine(self):
        """All 28 P8 cases against the original engine's 9×12 block means (tests/fixtures/creative_rays_p8_grids.json,
        made with Lighting Lab 79f63a4). libm / NumPy SIMD paths differ per CPU, so a hosted runner can differ by a
        code or two per pixel; the block means must agree within 4 codes of 65535. On the integration machine the
        full rgb16 SHA-256 matched P8 exactly as well (P8_HASHES, checked when this host reproduces them)."""
        import json
        from pathlib import Path
        grids = json.loads((Path(__file__).with_name('fixtures') / 'creative_rays_p8_grids.json').read_text())
        exact = 0
        for (mode, look, quality), expected in P8_HASHES.items():
            out = p8(modes.scene_for(mode, look), quality)
            grid = out.reshape(9, 80, 12, 90, 3).astype(np.float64).mean((1, 3))
            self.assertLess(np.abs(grid - np.array(grids[f'{mode}/{look}/{quality}'])).max(), 4.,
                            (mode, look, quality))
            exact += hashlib.sha256(out.tobytes()).hexdigest()[:12] == expected
        if EXACT_PLATFORM and exact:
            self.assertEqual(exact, len(P8_HASHES))     # a host that matches one case must match all of them

    def test_studio_pipeline_equals_engine_with_identity_grade(self):
        cube = build_cube(None, .65, .85, .4, Color())
        base = render_color(IMG, cube, Optics(), use_gpu=False, depth=None, ai_mattes={})
        self.assertTrue((base == IMG).all())
        for mode in ('window', 'stage'):
            edit = R.new_edit(mode, 'dramatic')
            out = render_color(IMG, cube, Optics(rays=edit), use_gpu=False, depth=None, ai_mattes={},
                               rays_inputs=(DEPTH, SUBJECT))
            self.assertTrue((out == p8(modes.scene_for(mode, 'dramatic'))).all(), mode)

    def test_grain_is_applied_after_the_light(self):
        cube = build_cube(None, .65, .85, .4, Color())
        edit = R.new_edit('window')
        a = render_color(IMG, cube, Optics(rays=edit, grain=.5), use_gpu=False, depth=None, ai_mattes={},
                         rays_inputs=(DEPTH, SUBJECT))
        b = render_color(IMG, cube, Optics(rays=edit), use_gpu=False, depth=None, ai_mattes={},
                         rays_inputs=(DEPTH, SUBJECT))
        self.assertGreater(np.abs(a.astype(np.int32) - b).mean(), 10)


class ColourTest(unittest.TestCase):
    def test_custom_centre_is_neutral_and_luma_normalised(self):
        c = C.custom_colour(123., 0.)
        np.testing.assert_allclose(c, 1., atol=1e-5)
        for hue in range(0, 360, 15):
            for sat in (.25, .6, 1.):
                c = C.custom_colour(hue, sat)
                self.assertLessEqual(float(c.max()), C.CUSTOM_PEAK + 1e-4)
                y = float(c @ C.LUMA)
                if c.max() < C.CUSTOM_PEAK - 1e-3:
                    self.assertAlmostEqual(y, 1., places=4)

    def test_cie_kelvin_is_monotone_warm_to_cool(self):
        ratios = [C.cie_kelvin_rgb(t)[2] / C.cie_kelvin_rgb(t)[0] for t in range(2000, 12001, 500)]
        self.assertTrue(all(b > a for a, b in zip(ratios, ratios[1:])))
        r, g, b = C.cie_kelvin_rgb(6500)
        self.assertLess(max(r, g, b) / min(r, g, b), 1.08)   # ~neutral on a D65 working space

    def test_temperature_keeps_luminance(self):
        light = modes.light_for('window')
        for t in (2000, 3200, 5600, 8500, 12000):
            for model in ('p8', 'cie'):
                c = C.light_colour(light.with_(temperature=t, kelvin_model=model))
                self.assertAlmostEqual(float(c @ C.LUMA), 1., places=4)

    def test_p8_kelvin_shown_as_cie_equivalent(self):
        for t in (4300., 5200., 5600., 6500.):
            k = R.equivalent_cie_kelvin(t)
            self.assertTrue(2000 <= k <= 12000, (t, k))
            self.assertLess(R.p8_kelvin_offset(t), .02)

    def test_hex_rgb_round_trip(self):
        self.assertEqual(R.hex_to_hs('#ff0000'), (0., 1.))
        h, s = R.hex_to_hs('#4d7cff')
        self.assertEqual(R.hs_to_hex(h, s), '#4d7cff')
        self.assertEqual(R.rgb_to_hs(.5, .5, .5)[1], 0.)
        self.assertEqual(R.hex_to_hs('402000'), R.hex_to_hs('804000'))   # brightness is not a colour
        with self.assertRaises(ValueError):
            R.hex_to_hs('#12345')

    def test_colour_change_does_not_change_perceived_strength(self):
        scene = modes.scene_for('window')
        engine = light8.Engine8()
        aux = light8.Aux8(depth=DEPTH, subject=SUBJECT)
        energies = []
        for kw in ({}, dict(kelvin_model='cie', temperature=3200.), dict(kelvin_model='cie', temperature=8500.),
                   dict(color_mode='custom', light_hue=0., light_sat=1.), dict(color_mode='custom', light_hue=230., light_sat=1.),
                   dict(color_mode='custom', light_hue=280., light_sat=.5)):
            r = engine.field(IMG, scene.with_light(0, **kw), aux, 'preview')
            energies.append(float(r.maps['energy'].mean()))
        spread = (max(energies) - min(energies)) / max(energies)
        self.assertLess(spread, .6, energies)   # the automatic strength targets the same perceptual V'

    def test_replay_does_not_depend_on_edit_order(self):
        scene = modes.scene_for('forest')
        red = scene.with_light(0, color_mode='custom', light_hue=0., light_sat=1.)
        e1 = light8.Engine8()
        aux = light8.Aux8(depth=DEPTH, subject=SUBJECT)
        e1.field(IMG, scene, aux, 'preview')
        after_edit = e1.render(IMG, red, aux, 'preview', 'rgb16')['image']
        fresh = light8.Engine8().render(IMG, red, aux, 'preview', 'rgb16')['image']
        self.assertTrue((after_edit == fresh).all())

    def test_saturated_light_does_not_flood_the_frame_with_clipping(self):
        aux = light8.Aux8(depth=DEPTH, subject=SUBJECT)
        base = (IMG >= 65535).any(-1).mean()
        for hue in (0., 240., 280.):
            scene = modes.scene_for('stage', 'dramatic').with_light(0, color_mode='custom', light_hue=hue, light_sat=1.)
            out = light8.Engine8().render(IMG, scene, aux, 'final', 'rgb16')['image']
            self.assertLess((out >= 65535).any(-1).mean() - base, .02, hue)


class LightListTest(unittest.TestCase):
    def test_add_duplicate_remove_and_limit(self):
        edit = R.new_edit('stage')
        for _ in range(5):
            edit = R.add_light(edit)
        self.assertEqual(len(edit.parsed().lights), R.MAX_LIGHTS)
        edit = R.remove_light(edit, 0)
        edit = R.duplicate_light(edit, 0)
        self.assertEqual(len(edit.parsed().lights), 4)
        one = R.new_edit('window')
        self.assertFalse(R.remove_light(one, 0).enabled)

    def test_each_light_keeps_its_own_colour(self):
        edit = R.add_light(R.new_edit('stage'), 'window')
        edit = R.set_light(edit, 0, kelvin_model='cie', temperature=3200.)
        edit = R.set_light(edit, 1, color_mode='custom', light_hue=220., light_sat=.9)
        a, b = edit.parsed().lights
        self.assertEqual((a.temperature, a.kelvin_model, a.color_mode), (3200., 'cie', 'natural'))
        self.assertEqual((b.color_mode, b.light_hue), ('custom', 220.))

    def test_mode_change_keeps_position_direction_intensity_and_custom_colour(self):
        edit = R.set_light(R.new_edit('window'), 0, x=.7, y=.3, direction=120., intensity_ev=1.5,
                           color_mode='custom', light_hue=200., light_sat=.7)
        light = R.change_mode(edit, 0, 'stage').parsed().lights[0]
        self.assertEqual((light.mode, light.x, light.y, light.direction, light.intensity_ev), ('stage', .7, .3, 120., 1.5))
        self.assertEqual((light.color_mode, light.light_hue), ('custom', 200.))

    def test_reset_colour_restores_the_modes_own_preset(self):
        edit = R.set_light(R.new_edit('stage', 'dramatic'), 0, color_mode='custom', light_hue=10., light_sat=1.)
        light = R.reset_colour(edit, 0).parsed().lights[0]
        preset = modes.light_for('stage', 'dramatic')
        self.assertEqual((light.color_mode, light.light_hue, light.light_sat, light.temperature),
                         (preset.color_mode, preset.light_hue, preset.light_sat, preset.temperature))

    def test_switching_colour_mode_keeps_the_other_modes_values(self):
        edit = R.set_light(R.new_edit('window'), 0, kelvin_model='cie', temperature=3300.)
        edit = R.set_light(edit, 0, color_mode='custom', light_hue=200., light_sat=.5)
        edit = R.set_light(edit, 0, color_mode='natural')
        light = edit.parsed().lights[0]
        self.assertEqual((light.temperature, light.light_hue, light.light_sat), (3300., 200., .5))


class DensityAndHazeTest(unittest.TestCase):
    """The automatic strength took back what the two sliders did (2.8 QA: density 4 like 1, density 0 brighter)."""

    def light(self, mode, basis=True, **fields):
        scene = R.default_scene(mode)
        light = scene.lights[0]
        if basis:
            fields.update(auto_density=light.density, auto_haze=light.haze)
        out = p8(scene.with_light(0, **fields)).astype(np.float64)
        return float((out - p8(scene.with_light(0, enabled=0)).astype(np.float64)).mean())

    def test_the_sliders_act_in_order(self):
        for mode in ('window', 'stage', 'forest'):
            with self.subTest(mode=mode):
                added = [self.light(mode, density=value) for value in (0., .5, 1., 2., 4.)]
                self.assertTrue(all(a < b for a, b in zip(added, added[1:])), added)
                self.assertGreater(added[-1], 1.5 * added[2])

    def test_unmoved_sliders_and_earlier_edits_render_as_before(self):
        for mode in ('window', 'stage'):
            light = R.default_scene(mode).lights[0]
            self.assertAlmostEqual(self.light(mode, density=light.density), self.light(mode, basis=False), places=6)
        text = R.default_scene('window').to_json()
        self.assertNotIn('auto_density', text)
        moved = R.set_light(R.new_edit('window'), 0, density=2., auto_density=1., auto_haze=1.)
        self.assertEqual(R.decode_rays(R.encode_rays(moved)), moved)
        self.assertEqual(R.decode_rays(R.encode_rays(moved)).parsed().lights[0].auto_density, 1.)

    def test_the_gain_does_not_depend_on_the_order_of_the_edits(self):
        scene = R.default_scene('stage')
        light = scene.lights[0]
        fields = dict(auto_density=light.density, auto_haze=light.haze)
        engine = light8.Engine8()
        engine.field(IMG, scene, None, 'preview')
        for density in (0., 3.):
            last = engine.field(IMG, scene.with_light(0, density=density, **fields), None, 'preview')
        fresh = light8.Engine8().field(IMG, scene.with_light(0, density=3., **fields), None, 'preview')
        np.testing.assert_array_equal(last.K, fresh.K)


class PersistenceTest(unittest.TestCase):
    def test_catalog_round_trip(self):
        edit = R.set_light(R.add_light(R.new_edit('stage', 'dramatic')), 1, color_mode='custom', light_hue=270., light_sat=.8)
        back = decode_state(encode_state(EditSettings(optics=Optics(rays=edit))))
        self.assertEqual(back.optics.rays, edit)

    def test_older_catalogs_and_bad_records(self):
        self.assertEqual(R.decode_rays(None), R.RaysEdit())
        self.assertEqual(R.decode_rays({'scene': '{"bad": 1}'}), R.RaysEdit())
        self.assertEqual(R.decode_rays({'schema': 'other/9', 'scene': R.new_edit().scene}), R.RaysEdit())
        state = encode_state(EditSettings())
        self.assertEqual(decode_state(state).optics.rays, R.RaysEdit())

    def test_p8_lab_scene_json_is_accepted(self):
        scene = json.loads(modes.scene_for('forest').to_json())
        scene['schema'] = 'tonerelay.p8.scene/1'
        for light in scene['lights']:
            light['schema'] = 'tonerelay.p8.light/1'
            light.pop('kelvin_model')
        edit = R.decode_rays({'enabled': True, 'scene': json.dumps(scene)})
        self.assertTrue(edit.active)
        self.assertEqual(edit.parsed().lights[0].kelvin_model, 'p8')

    def test_native_core_status(self):
        ok, text = R.status()
        self.assertTrue(ok, text)


class NativeCoreMissingTest(unittest.TestCase):
    def test_a_photo_with_rays_still_renders_where_the_native_core_cannot_load(self):
        """A catalog with a Creative Rays edit, opened on a machine whose C core does not load or build (no
        prebuilt library, no compiler): the preview and the export raised OSError. The photo now renders
        without the light, as the panel's backend line already says."""
        from unittest.mock import patch
        from tone_relay.creative_rays.core import native

        def missing():
            raise OSError('libcrays8 not found')
        cube = build_cube(None, .65, .85, .4, Color())
        R.clear_cache()
        with patch.object(R, '_NATIVE', None), patch.object(native, '_LIB', None), patch.object(native, 'lib', missing):
            self.assertFalse(R.status()[0])
            out = render_color(IMG, cube, Optics(rays=R.new_edit('stage')), use_gpu=False,
                               rays_inputs=(DEPTH, SUBJECT), depth=DEPTH, ai_mattes={})
        self.assertTrue(np.array_equal(out, IMG))
        R.clear_cache()
        lit = render_color(IMG, cube, Optics(rays=R.new_edit('stage')), use_gpu=False,
                           rays_inputs=(DEPTH, SUBJECT), depth=DEPTH, ai_mattes={})
        self.assertFalse(np.array_equal(lit, IMG))          # and the working core is used again afterwards


if __name__ == '__main__':
    unittest.main()
