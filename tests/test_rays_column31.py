"""頂部光柱 without white dots (3.1): where a near-parallel beam began, a few pixels met the lamp by chance and became full white,
in the preview and in the file, others in each. New lights are gathered exactly (`Light.beam_rule` 2); a light that a photo has
already keeps its picture. docs/studio/INTEGRATION-3.1.md, second part."""
import json
import unittest

import cv2
import numpy as np

from tone_relay import creative_rays as rays


def picture(h=600, w=900):
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    grey = 18000. + 6000. * np.sin(x / 90.) + 4000. * np.cos(y / 70.)
    return np.dstack([grey, grey * .97, grey * .92]).astype(np.uint16)


PICTURE = picture()


def column(look='natural', rule=2, **fields):
    return rays.set_light(rays.new_edit('top_column', look), 0, beam_rule=rule, **fields)


def lit(edit, quality='final'):
    rays.clear_cache()
    return rays.render(PICTURE, PICTURE, edit, quality=quality, keep=False).astype(np.float32) / 257.


def dots(light):
    """Pixels brighter than their neighbourhood by more than 8 of 255."""
    light = light.mean(-1)
    return int((light - cv2.medianBlur(light, 5) > 8).sum())


class Column(unittest.TestCase):
    def test_a_new_column_begins_without_dots(self):
        self.assertGreater(dots(lit(column(rule=1))), 50)                     # (as in 3.0.1: the test sees them)
        for look, fields in (('natural', {}), ('dramatic', {'x': .5, 'y': .1}), ('natural', {'x': .5, 'y': .4, 'direction': 35.}),
                             ('natural', {'spread': 60., 'source_size': .27, 'x': .6}), ('natural', {'divergence': .02}),
                             ('dramatic', {'divergence': .45})):
            for quality in ('drag_lo', 'preview', 'final'):
                with self.subTest(look=look, quality=quality, **fields):
                    self.assertEqual(dots(lit(column(look, **fields), quality)), 0)

    def test_the_preview_and_the_file_show_the_same_beam(self):
        def apart(rule):
            return np.abs(lit(column(rule=rule), 'preview') - lit(column(rule=rule))).max()
        self.assertLess(apart(2), 6.)
        self.assertGreater(apart(1), 25.)

    def test_the_light_is_still_a_column_and_comes_up_softly(self):
        plain = PICTURE.astype(np.float32) / 257.
        added = (lit(column(x=.5, y=.3)) - plain).mean(-1)
        self.assertLess(np.abs(added[:60]).max(), 1.)                         # nothing above the lamp
        along = added[:, 430:470].mean(1)
        self.assertGreater(along[330:].min(), 6.)
        self.assertLess(np.abs(np.diff(along)).max(), 1.5)
        self.assertLess(added[400, :200].max(), .3 * along[400])

    def test_the_other_lights_are_as_they_were(self):
        for mode in rays.MODES:
            if mode != 'top_column':
                with self.subTest(mode=mode):
                    new = rays.new_edit(mode)
                    old = rays.set_light(new, 0, beam_rule=1)
                    np.testing.assert_array_equal(lit(new, 'preview'), lit(old, 'preview'))


class Records(unittest.TestCase):
    def rules(self, edit):
        return [light.beam_rule for light in edit.parsed().lights]

    def test_a_light_that_a_photo_has_keeps_its_picture_and_new_ones_get_the_new_rule(self):
        old = rays.RaysEdit(True, rays.default_scene('top_column').to_json())          # what 3.0.1 wrote
        self.assertNotIn('beam_rule', old.scene)
        back = rays.decode_rays(rays.encode_rays(old))
        self.assertEqual((self.rules(back), back.scene), ([1], old.scene))
        self.assertEqual(self.rules(rays.set_light(old, 0, x=.7, density=2.)), [1])
        self.assertEqual(self.rules(rays.duplicate_light(old, 0)), [1, 1])
        self.assertEqual(self.rules(rays.add_light(old)), [1, 2])
        self.assertEqual(self.rules(rays.change_mode(old, 0, 'top_column')), [2])
        self.assertEqual(self.rules(rays.new_edit('stage')), [2])

    def test_earlier_versions_still_read_the_light(self):
        edit = rays.new_edit('top_column')
        record = json.loads(edit.scene)
        self.assertNotIn('beam_rule', json.dumps(record['scene']))
        self.assertEqual(record['more']['lights'], [{'beam_rule': 2}])
        self.assertEqual(self.rules(rays.decode_rays(rays.encode_rays(edit))), [2])
        for damaged in (0, 7, -1):                                                      # (kept within what the engine knows)
            record['more']['lights'] = [{'beam_rule': damaged}]
            read = rays.decode_rays(rays.encode_rays(rays.RaysEdit(True, json.dumps(record))))
            self.assertIn(self.rules(read)[0], (1, 2))


if __name__ == '__main__':
    unittest.main()
