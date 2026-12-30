import sys; sys.path.insert(0,'/home/claude/work/qa-pixels')
from dataclasses import replace
from tone_relay import look_thumbnail, eye_look, sky, scene_effects, one_person
from tone_relay.edit_state import *
from tone_relay.retouch import Retouch, has_retouch
from tone_relay.reshape import Reshape
from tone_relay.imaging import Optics
from tone_relay.raw_engine import LEGACY
P=(.5,.5)
for n,s in dict(people=EditSettings(portrait=replace(Retouch(),people=((P,(('smooth',.7),)),))),
  shape_people=EditSettings(portrait=replace(Retouch(),shape=replace(Reshape(),people=((P,(('jaw',.3),)),)))),
  face_form=EditSettings(portrait=replace(Retouch(),face_form=.5)), veins=EditSettings(portrait=replace(Retouch(),eye_veins=.5)),
  **{k:EditSettings(portrait=replace(Retouch(),**{k:.5})) for k in eye_look.AMOUNTS},
  v2people=EditSettings(portrait=replace(Retouch(),v2=replace(Retouch().v2,people=((P,(('skin_smooth',.5),)),)))),
  sky=EditSettings(optics=Optics(sky=sky.SkyEdit('ab'*32))), fx=EditSettings(optics=Optics(scene_effects=scene_effects.start('snow'))),
  vign=EditSettings(raw=replace(LEGACY,vignetting=30.)), lens=EditSettings(raw=replace(LEGACY,lens_profile='lensfun:a|b'))).items():
    r=decode_state(encode_state(s)); print(n, look_thumbnail.plan(r)[1] or 'drawn', r.portrait.in_use, has_retouch(r.portrait,()), look_digest(r)!=look_digest(EditSettings()))
