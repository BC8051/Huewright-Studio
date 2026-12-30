"""3.3: which retouching steps a photo gets is kept with its settings (`Retouch.method`).

A photo retouched with 3.0.1 or before has a record without the field. It must keep every pixel until the user
asks for the new steps; a photo that is retouched from now on gets them at once.
"""
from dataclasses import asdict, replace
import json
import unittest
import zlib

import test_shortcuts25 as keys

from tone_relay import copy_settings
from tone_relay.edit_state import EditSettings, decode_state, encode_state, look_digest, newer_features
from tone_relay.reshape import Reshape
from tone_relay.retouch import METHOD, Retouch, Stroke, has_retouch

HEAL = Stroke('heal', ((.5, .5),), .01, 1.)
DODGE = Stroke('dodge', ((.5, .5),), .01, 1.)


def record(state):
    return json.loads(zlib.decompress(encode_state(state)))['settings']


def former(state):
    """The same settings as 3.0.1 wrote them: without the field and without its feature level."""
    settings = record(state)
    settings['portrait'].pop('method', None)
    settings.get('features', {}).pop('portrait', None)
    if not settings.get('features', True):
        del settings['features']
    return zlib.compress(json.dumps({'version': 1, 'settings': settings}, separators=(',', ':')).encode(), 3)


class Records(unittest.TestCase):
    def test_a_record_without_the_field_keeps_the_former_steps(self):
        for portrait, strokes in ((Retouch(acne=.6), ()), (Retouch(flyaway=.4), ()), (Retouch(smooth=.3), ()),
                                  (Retouch(), (HEAL,)), (Retouch(shape=Reshape(waist=.2), redeye=.5), ())):
            state = decode_state(former(EditSettings(portrait=portrait, strokes=strokes)))
            self.assertEqual(state.portrait, replace(portrait, method=1))
            # ... and is written back without it, so the name of its kept thumbnail holds and it stays that way.
            self.assertNotIn('method', record(state)['portrait'])
            self.assertNotIn('features', record(state))
            self.assertEqual(decode_state(encode_state(state)).portrait, state.portrait)

    def test_what_the_steps_do_not_touch_is_encoded_as_before(self):
        for state in (EditSettings(), EditSettings(portrait=Retouch(shape=Reshape(waist=.2))), EditSettings(strokes=(DODGE,))):
            self.assertEqual(encode_state(state), former(state))
            self.assertEqual(decode_state(former(state)).portrait, state.portrait)
            self.assertNotIn('method', record(state)['portrait'])

    def test_a_new_edit_names_its_method_and_an_earlier_build_is_told(self):
        for state in (EditSettings(portrait=Retouch(acne=.6)), EditSettings(strokes=(HEAL,))):
            self.assertEqual(record(state)['portrait']['method'], METHOD)
            self.assertEqual(record(state)['features'], {'portrait': METHOD})
            self.assertEqual(decode_state(encode_state(state)).portrait, state.portrait)
            self.assertEqual(newer_features(record(state)), {})
            self.assertEqual(look_digest(state), look_digest(decode_state(encode_state(state))))

    def test_a_method_of_a_later_build_or_nonsense(self):
        for value, expected in ((METHOD + 3, METHOD), (1, 1), (0, 1), (True, 1), ('2', 1), (None, 1), (1.5, 1)):
            settings = record(EditSettings(portrait=Retouch(acne=.6)))
            settings['portrait']['method'] = value
            packed = zlib.compress(json.dumps({'version': 1, 'settings': settings}).encode())
            self.assertEqual(decode_state(packed).portrait.method, expected, value)

    def test_the_method_alone_is_no_edit(self):
        idle = Retouch(method=1)
        self.assertFalse(idle.in_use)
        self.assertFalse(has_retouch(idle, ()))
        self.assertNotIn('portrait', copy_settings.modified(EditSettings(portrait=idle)))
        self.assertIn('portrait', copy_settings.modified(EditSettings(portrait=replace(idle, acne=.1))))

    def test_copied_settings_take_their_method_along(self):
        source, target = EditSettings(portrait=Retouch(acne=.5, method=1)), EditSettings()
        self.assertEqual(copy_settings.chosen(source, target, {'portrait'})['portrait'].method, 1)

    def test_every_other_field_is_a_number(self):
        self.assertEqual({name for name, value in asdict(Retouch()).items() if not isinstance(value, float)},
                         {'shape', 'v2', 'method', 'people'})


class Panel(keys.Window):
    """The window: a photo keeps its method while its sliders move; the button is the only way to the new one."""

    def setUp(self):
        super().setUp()
        self.show(0)
        self.w._request_detection = lambda *_, **__: None       # (no model runs here)

    def set(self, **values):
        self.w.current.portrait = Retouch(**values)
        self.w._sync()
        self.app.processEvents()

    def test_a_slider_keeps_the_method_of_the_photo(self):
        self.set(acne=.6, method=1)
        for value in (30, 0, 45):                               # (also through 0)
            self.w.retouch_knobs['acne'].slider.setValue(value)
            self.settled()
            self.assertEqual(self.w.current.portrait.method, 1)
        self.assertAlmostEqual(self.w.current.portrait.acne, .45)

    def test_the_button_renews_the_photo_and_can_be_undone(self):
        self.set(acne=.6, method=1)
        self.assertFalse(self.w.method_note.isHidden() or self.w.method_renew.isHidden())
        self.w.method_renew.click()
        self.settled()
        self.assertEqual(self.w.current.portrait, Retouch(acne=.6))
        self.assertTrue(self.w.method_note.isHidden() and self.w.method_renew.isHidden())
        self.w._undo()
        self.assertEqual(self.w.current.portrait, Retouch(acne=.6, method=1))
        self.assertFalse(self.w.method_renew.isHidden())

    def test_no_note_where_the_picture_would_not_change(self):
        for values in ({}, {'method': 1}, {'method': 1, 'shape': Reshape(waist=.3)}, {'acne': .5}):
            self.set(**values)
            self.assertTrue(self.w.method_note.isHidden(), values)

    def test_faces_without_skin_are_counted_in_the_status(self):
        import numpy as np
        from tone_relay.i18n import tr
        from tone_relay.retouch import Analysis
        analysis = Analysis(np.zeros((3, 15), np.float32), None)
        self.w.current.analysis = analysis
        self.w._change_page(2)
        for bare, expected in ((0, '已建立人物遮罩 · 3 張臉'),
                               (2, '已建立人物遮罩 · 3 張臉，其中 2 張太小或被遮住，膚質滑桿不會作用')):
            analysis.found['small faces'] = 1560, (None, bare)
            self.w._sync()
            self.assertEqual(self.w.face_status.text(), tr(expected))

    def test_the_natural_portrait_leaves_red_eyes_alone(self):
        self.w._portrait_preset()
        self.assertEqual((self.w.current.portrait.redeye, self.w.current.portrait.acne), (0., .63))
        self.set(redeye=.4)
        self.w._portrait_preset()
        self.assertEqual(self.w.current.portrait.redeye, .4)


for _name in [name for name in dir(keys.Window) if name.startswith('test_')]:
    setattr(Panel, _name, None)                     # the shortcut tests run in their own module


if __name__ == '__main__':
    unittest.main()
