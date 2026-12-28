"""Exercise the 2.3 shaft renderer, older edits and the panel's real Qt signals."""
from dataclasses import asdict, replace
from importlib.util import find_spec
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from tone_relay import relight
from tone_relay.relight import (
    LightShafts, SHAFT_PRESETS, StudioLight, apply_studio_light, decode_studio_lighting,
    studio_active, studio_fields, studio_needs_subject,
)


def lighting(shafts, *lights):
    return SimpleNamespace(light_shafts=shafts, studio_lights=lights, light_model=1, light_ambient=0.)


class ShaftTests(unittest.TestCase):
    def setUp(self):
        self.depth = np.zeros((108, 160), np.float32)
        self.subject = self.depth.copy()
        self.subject[60:79, 66:83] = 1.
        self.shafts = LightShafts(amount=.65)

    def planes(self, shafts):
        return studio_fields(self.depth, lighting(shafts), subject=self.subject)

    def test_presets_visible_distinct_and_subject_held_out(self):
        results = set()
        for title, shafts in SHAFT_PRESETS:
            with self.subTest(title=title):
                alpha = self.planes(shafts)[3]
                self.assertTrue(np.isfinite(alpha).all())
                self.assertGreater(float(alpha.max()), .04)
                self.assertGreater(np.count_nonzero(alpha > .02), 32)
                self.assertEqual(float(alpha[self.subject == 1.].max()), 0.)
                results.add(alpha.tobytes())
        self.assertEqual(len(results), 7)

    def test_controls_change_pixels_and_seed_is_reproducible(self):
        self.depth[33:51, 54:74] = .65
        rgb = np.full((*self.depth.shape, 3), .2, np.float32)
        def rendered(shafts):
            return apply_studio_light(rgb, self.planes(shafts), shafts)
        default = rendered(self.shafts)
        for key, value in dict(x=.56, y=.4, length=.37, azimuth=47, count=8, spread=.26,
                               width=.21, spacing=.34, softness=.91, density=.88, haze=.55,
                               particles=.78, seed=11, occlusion=.1, depth_fade=.1, anisotropy=.18,
                               amount=.23, parallel=True, temperature=4200, color=(1., .1, .4)).items():
            with self.subTest(key=key):
                changed = rendered(replace(self.shafts, **{key: value}))
                self.assertGreater(float(np.max(np.abs(default - changed))), 1.e-4)
        np.testing.assert_array_equal(rendered(self.shafts), default)

    def test_blocker_at_entry_does_not_erase_entire_beam(self):
        self.depth[13:27, 54:68] = 1.
        old = self.planes(replace(self.shafts, legacy=True))[3]
        new = self.planes(self.shafts)[3]
        self.assertEqual(old.max(), 0.)
        self.assertGreater(new.max(), .1)
        self.assertEqual(new[20, 60], 0.)

    def test_near_scope_works_even_on_binary_depth(self):
        self.depth[:, 52:69] = 1.
        alpha = self.planes(replace(self.shafts, scope='near'))[3]
        self.assertGreater(alpha.max(), .005)
        self.assertEqual(alpha[self.depth == 0].max(), 0.)

    def test_disabled_and_off_canvas_settings_round_trip_without_processing(self):
        lamp = StudioLight(x=-.8, y=1.2, scope='subject', enabled=False)
        shafts = replace(self.shafts, enabled=False, x=1.3, y=-.5, parallel=True, seed=717)
        edit = {'studio_lights': [asdict(lamp)], 'light_shafts': asdict(shafts)}
        lights, decoded = decode_studio_lighting(edit)
        self.assertEqual(lights, (lamp,))
        self.assertEqual(decoded, shafts)
        config = lighting(decoded, *lights)
        self.assertFalse(studio_active(config))
        self.assertFalse(studio_needs_subject(config))
        fields = studio_fields(self.depth, config)
        self.assertEqual(float(fields[3].max()), 0.)
        self.assertEqual(float(fields[0].max()), 1.)
        self.assertGreater(studio_fields(self.depth, lighting(
            shafts, replace(lamp, enabled=True, scope='all')))[0].max(), 1.)

    def test_real_edit_store_codec_preserves_all_controls_and_off_canvas_legacy_light(self):
        from tone_relay.edit_state import EditSettings, decode_state, encode_state
        from tone_relay.imaging import Optics, render_mask_requests
        optics = Optics(relight_x=-.3, relight_y=1.1,
                        studio_lights=(StudioLight(x=1.35, y=-.3, enabled=False),),
                        light_shafts=replace(SHAFT_PRESETS[1][1], x=-.15, color=(.3, .9, .8)))
        decoded = decode_state(encode_state(EditSettings(optics=optics))).optics
        self.assertEqual(decoded, optics)
        self.assertFalse(render_mask_requests(decoded))
        protected = replace(decoded, light_shafts=replace(decoded.light_shafts, protect_subject=True))
        self.assertEqual([mask.kind for mask in render_mask_requests(protected)], ['subject'])
        off = replace(decoded, light_shafts=replace(decoded.light_shafts, enabled=False))
        self.assertFalse(render_mask_requests(off))

    def test_only_old_active_edits_keep_legacy_beams(self):
        for value in (0., .55):
            _, decoded = decode_studio_lighting({'light_shafts': {'amount': value}})
            self.assertEqual(decoded.legacy, bool(value))
        self.assertTrue(decode_studio_lighting({'light_shafts': asdict(decoded)})[1].legacy)
        self.assertFalse(decode_studio_lighting({'light_shafts': asdict(self.shafts)})[1].legacy)

    def test_cached_surface_only_reuses_the_same_immutable_depth_plane(self):
        self.depth.setflags(write=False)
        with patch.object(relight, '_surface', wraps=relight._surface) as surface:
            for x in (.2, .4, .8):
                studio_fields(self.depth, lighting(LightShafts(), StudioLight(x=x)))
            self.assertEqual(surface.call_count, 1)
            other = self.depth.copy()
            settings = lighting(LightShafts(), StudioLight())
            studio_fields(other, settings)
            other[40:, :] = 1.
            studio_fields(other, settings)
            self.assertEqual(surface.call_count, 3)


@unittest.skipUnless(find_spec('PySide6'), 'Qt unavailable')
class PanelTests(unittest.TestCase):
    def test_lamp_and_shaft_gestures_update_the_same_edit_record(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        from tone_relay.studio_controls import StudioControls
        from tone_relay.i18n import localize, set_language
        app = QApplication.instance() or QApplication([])
        panel = StudioControls()
        self.addCleanup(panel.close)
        settings = lighting(LightShafts())
        edits = []
        def receive(title, knob, changes):
            edits.append(title)
            vars(settings).update(changes)
            panel.display(settings)
        panel.changed.connect(receive)
        panel.show()
        app.processEvents()
        self.addCleanup(set_language, 'zh-Hant')
        set_language('en')
        localize(panel)
        self.assertIn('Tyndall', panel.tabText(1))
        empty_height = panel.heightForWidth(301)
        self.assertFalse(panel.remove_light.isVisible())
        panel.add_light.click()
        self.assertEqual(panel.light_selection.currentText(), 'Light 1')
        app.processEvents()
        self.assertTrue(panel.remove_light.isVisible())
        self.assertLess(empty_height, panel.heightForWidth(301))
        self.assertFalse(panel.tint.icon().isNull())
        set_language('zh-Hans')
        localize(panel)
        self.assertIn('丁达尔', panel.tabText(1))
        set_language('zh-Hant')
        localize(panel)
        self.assertEqual(panel.light_selection.currentText(), '光源 1')
        panel.duplicate_light.click()
        left, right = settings.studio_lights
        self.assertNotEqual(left.x, right.x)
        panel.light_enabled.click()
        self.assertFalse(settings.studio_lights[1].enabled)
        panel.light_knobs['x'][0].slider.setValue(-31)
        self.assertEqual(settings.studio_lights[1].x, -.31)
        panel.remove_light.click()
        self.assertEqual(settings.studio_lights, (left,))
        panel.setCurrentIndex(1)
        self.assertTrue(panel.show_guides.isVisible())
        self.assertFalse(panel.shaft_enabled.isChecked())
        panel.shaft_enabled.click()
        self.assertTrue(settings.light_shafts.active)
        panel.shaft_preset.setCurrentIndex(1)
        count = len(edits)
        panel.apply_preset.click()
        self.assertEqual(len(edits), count + 1)
        self.assertEqual(settings.light_shafts, SHAFT_PRESETS[1][1])
        panel.advanced.click()
        panel.shaft_knobs['seed'][0].box.setValue(198)
        self.assertEqual(settings.light_shafts.seed, 198)
        panel.shaft_knobs['seed'][0].slider.reset_requested.emit()
        self.assertEqual(settings.light_shafts.seed, LightShafts().seed)
        panel.shaft_enabled.click()
        self.assertFalse(settings.light_shafts.active)
        self.assertEqual(settings.light_shafts, replace(SHAFT_PRESETS[1][1], enabled=False))


if __name__ == '__main__':
    unittest.main()
