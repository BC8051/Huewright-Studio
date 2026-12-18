"""2.3.2 has no new lighting authoring; old light data must still serialize."""
from unittest import TestCase

from tone_relay.edit_state import EditSettings, decode_state, encode_state
from tone_relay.imaging import Optics
from tone_relay.relight import LightShafts, StudioLight
from tone_relay.tool_search import matching_tools


class LightingAuthoringPolicy(TestCase):
    def test_tool_search_routes_only_to_nondirectional_optics(self):
        # 2.3.2 removed directional relighting. Still removed in 2.4: AI relight and studio lamps.
        for term in ('relight', 'AI 打光'):
            with self.subTest(term=term):
                self.assertFalse(matching_tools(term))
        # 2.4 (owner-approved): Tyndall / volumetric light returns only as the Creative Rays P8 tool.
        for term in ('tyndall', '丁达尔', 'volumetric'):
            with self.subTest(term=term):
                self.assertEqual([item.key for item in matching_tools(term)], ['rays'])
        self.assertEqual([item.key for item in matching_tools('diffusion')], ['optical'])

    def test_prior_nondestructive_lamp_and_shaft_are_not_discarded(self):
        optics = Optics(relight=.2, studio_lights=(StudioLight(x=.3, y=.4, use_depth=False),),
                        light_shafts=LightShafts(amount=.3, enabled=True))
        self.assertEqual(decode_state(encode_state(EditSettings(optics=optics))).optics, optics)
