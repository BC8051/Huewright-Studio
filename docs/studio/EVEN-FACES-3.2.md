# A set of photos made even by the faces (3.2, orders 4-3)

Branch `wip/3.2-batch`, from `integration/3.1` @ `5ee92b5`. Owner's order: "複製設定貼到多張時，多一個選項「依每張的臉微調」". Off unless
chosen; with it off a paste is the one of 3.1.0.

## What it does

貼上時依每張的臉微調 is a tick in the window of Ctrl+C and in the menu 照片 (also the menu of a photo), remembered (`copy/even_faces`).
With it on, Ctrl+V or Ctrl+Shift+V pastes as ever, and then each photo is rendered with the pasted settings, the skin of its main face
is read, and exposure and white balance are moved until it reads as the face of the photo the settings came from. Then it says how many
were corrected, got the brightness only, have no face, or differ too much; the names and numbers are behind the button for details (one
photo: a line in the status bar).

`tone_relay/even_faces.py`: `read`, `correct`, `even` are plain functions, `EvenFaces` is the window's part. `desktop.py` has the
connections only, `copy_settings.py` the tick.

## Rules

- **What is compared** is what the user sees: `PreviewRenderer` with the photo's own settings at the preview's 1560 px, so masks, lamps, glow, a
  film look and a reference match on the face count as they are. Left out, because they cost a network run or minutes and make no face
  lighter or darker: lens blur, the two AI noise reductions, grain, reshaping.
- **Which face**: the one 只看眼睛 calls the main one, for the source and the targets alike: a place set by hand (眼睛在這裡), else the
  camera's focus point, else the largest, one near the edge counted less. A face outside of the crop does not count. Nobody is
  recognised. A main face the contour model is not sure of is "no face"; no other face is taken in its place.
- **Which skin**: inside the contour, shrunk to .86, without eyes, brows, lips and nostrils; then the pixels of one colour (hair, glasses,
  a gloss fall out); of these the mean of the lightnesses between the 35th and the 80th percent, in OKLab: the shadow side lies below, highlights
  above.
- **Which sliders**: 曝光度 and, for a photo without a Kelvin slider, 暖度偏移 and 色調. A RAW with a colour temperature that can be set gets its **色溫**
  and 色調: that is the slider the window shows for it (`_sync` hides the warmth there), a warmth would be an edit the user cannot see, and the
  Kelvin works on the sensor's values, before the tone curve. The numbers are what the sliders can show (.01 stops, 1, 10 K).
- **One step**: the correction becomes part of the entry the paste made. One undo takes back both, redo gives both.
- **A stop** keeps the photos that were finished corrected; the others have the pasted settings. The same undo takes all of it back.
- A photo that got other settings while the set was worked on keeps them and is counted.
- The program is busy as during 批次追色: the same small window with a bar and a button to stop.
- The source without a face: said in the window of Ctrl+C before anything is copied, and pasted plainly.

## Limits, and why

| limit | value | reason |
| --- | --- | --- |
| exposure | 1.5 stops either way | a face farther off stood in other light (against the sun, in the shade behind the others), or it is not the same thing. Beyond it **nothing** is changed: half a correction looks like a whole one and hides that somebody must look |
| exposure when the skins may differ | .7 stops | paint is lighter or darker than skin as well |
| white balance | 65 mired; ±75 warmth, ±40 tint | from 5500 K that is 4050 K or 8550 K: a camera's own choice within one scene does not move farther. Beyond it the correction goes **up to the limit** and says so: here the rest of the photo has confirmed that it is the light |
| end of the slider | ±5 stops | nothing is changed, said |
| blown out | 35 % of the face at the end of the range | no colour is left to bring back |

After the correction the photo is rendered and read again (up to three times); what is not within .02 then is not applied.

## Paint, masks, make-up

No rule says what colour skin has. Two faces are compared, and the question is whether the difference is the light's or the skin's. The
**rest of the photo** is the witness (`cause`): white balance moves everything, paint moves the face. The colours beside the face, as stops of red
over green and green over blue, are laid over each other (a change of light is one shift for all of them).

- The surroundings are alike to .92 or more: one place. Either the face has moved with them (light: corrected) or it has not (paint, make-up,
  another person). Twelve other photos (pictures of `scikit-image`, public RAW samples) against their own parts: .91 to 1.00; against each other: .89 at most, .63 in
  the middle.
- .85 to .92: they may confirm what the face says, not contradict it.
- Below: no witness. A small difference (.30 stops along the way the light's colour goes, .15 across it) counts as light; more is
  "cannot be told": brightness only, within .7 stops.
- With another skin the brightness is **not** taken from the face: a face painted white would have made its photo a stop too dark. How much light
  the photo lacks is read from the same colours beside the face.
- The same paint in all photos of a set is like skin: corrected in full.
- Less than 60 % of the face in one colour (patterns, half a mask, a hand): compared with a face that is like that too, brightness only; else left.
- A black and white picture, a photo with its own same-scene match (a new develop would switch that off) and a converted negative get the
  brightness only.

## Measured

`python benchmarks/even_faces32/measure.py made`: photos made in linear light from the portrait that comes with the program (NASA, public
domain), other framings and mirrored, saved as JPEG or as a Bayer DNG with a Sony's colour matrix. Lightness is OKLab's (0 to 1), read from a new rendering
with the corrected settings.

| set | largest difference in lightness | red - green | yellow - blue |
| --- | --- | --- | --- |
| 6 JPEG, -1.0 to +.55 stops, 4500 to 6800 K | .252 → .002 | .011 → .000 | .043 → .001 |
| 5 JPEG, exposures only, -1.0 to +.6 | .259 → .001 | .007 → .000 | .010 → .000 |
| 5 JPEG, 4200 to 7500 K only | .004 → .001 | .019 → .000 | .067 → .001 |
| 5 RAW, -1.0 to +.4 stops, the camera's white balance off by up to 900 K, or lamp light | .225 → .003 | .016 → .002 | .045 → .010 |

The RAW came back to 5370 and 5640 K where 5550 K was right. Painted white, blue, green, red and .4 stops darker: +.37 stops, no colour. 1.4 stops
under: beyond the limit (its slider would need 1.55), left and named.

Time on two shared processors: JPEG of 24 MP .5 s a photo, with glow, vignette and clarity .9 s, with retouching 1.3 s; a RAW takes its preview develop, twice
or three times when its Kelvin changes.

## Not measured, and known

- **One real face.** No other clear portrait with a free licence was at hand without fetching photos of people. The rules use no colour of
  skin, but how the witness and the limits do on real sets is open: `measure.py <folder>` prints the same table for the owner's own.
- The warmth of a JPEG is not a white balance in the strict sense: it works most on the middle tones. On a very light face it has to go farther than
  the rest of the photo needs.
- Faces of people with different skin are brought to one brightness: that is what is asked for, within the limits. Who does not want it for a
  group of different people leaves the tick off.
- With the 色溫 slider moved later the program drops an old warmth of the photo (as before).

## Tests

`tests/test_even_faces32.py` (27), from `tests/`: `python -m unittest test_even_faces32`. Taking it back: revert the commit; settings that were
corrected are ordinary slider values and stay.
