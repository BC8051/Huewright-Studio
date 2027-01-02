"""The deep test of 3.3, what is computed and what is stored (docs/studio/QA-RECORDS-3.3.md): one test for each repair."""
import json
import unittest
import zlib

from tone_relay import edit_state
from tone_relay.color import Color
from tone_relay.imaging import LightMask, Optics


def damaged(state, change):
    """The record of `state` with `change(settings)` done to what is stored."""
    whole = json.loads(zlib.decompress(edit_state.encode_state(state)))
    change(whole['settings'])
    return zlib.compress(json.dumps(whole).encode())


class AKindThatIsNoText(unittest.TestCase):
    """Until 3.2.0 a mask whose kind was damaged was left out. With the kinds of 3.3 (a person, a colour, an object) a kind
    that is a list or a table ended the reading of the whole photo (TypeError: unhashable), which then counted as unread."""
    STATE = edit_state.EditSettings(grade=Color(exposure=.7), optics=Optics(masks=(
        LightMask('linear', (.1, .1), (.5, .5), exposure=.4), LightMask('subject', (.5, .5), (.75, .5), exposure=-.3, operation='union', operand='sky'))))

    def test_the_mask_is_left_out_and_the_photo_is_read(self):
        for odd in ([], {}, ['person@0.5,0.5/whole'], {'kind': 'sky'}, 5, None, True, 1.5):
            with self.subTest(kind=odd):
                state = edit_state.decode_state(damaged(self.STATE, lambda data: data['optics']['masks'][0].update(kind=odd)))
                self.assertEqual(state.grade.exposure, .7)
                self.assertEqual([mask.kind for mask in state.optics.masks], ['subject'])

    def test_an_operand_that_is_no_text_is_none(self):
        for odd in ([], {}, ['sky'], 5, None):
            with self.subTest(operand=odd):
                state = edit_state.decode_state(damaged(self.STATE, lambda data: data['optics']['masks'][1].update(operand=odd)))
                self.assertEqual(state.grade.exposure, .7)
                self.assertEqual([(mask.kind, mask.operand) for mask in state.optics.masks], [('linear', ''), ('subject', '')])

    def test_a_component_whose_kind_is_no_text_is_left_out(self):
        part = {'kind': ['radial'], 'mode': 'add'}
        state = edit_state.decode_state(damaged(self.STATE, lambda data: data['optics']['masks'][0].update(parts=[part, {'kind': 'radial', 'mode': 'add'}])))
        self.assertEqual([part.kind for part in state.optics.masks[0].parts], ['radial'])

    def test_what_was_right_is_read_as_before(self):
        state = edit_state.decode_state(edit_state.encode_state(self.STATE))
        self.assertEqual(state.optics.masks, self.STATE.optics.masks)
        record = edit_state.encode_state(state)         # (what was read once is written the same ever after)
        self.assertEqual(edit_state.encode_state(edit_state.decode_state(record)), record)


if __name__ == '__main__':
    unittest.main()
