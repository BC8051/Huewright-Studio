# 藍柔, 橘柔, 綠柔: soft filters with a colour (2027-01-01)

Branch `wip/3.2-mist-a`, from the skeleton `e2f4661`; the panel is from `wip/3.2-mist-b`. Code: `tone_relay/colour_mist.py`, three more modes of
光學擴散 (`mist_blue`, `mist_orange`, `mist_green`) and one field, `Optics.diffusion_ring` (彩色光環, 0 to 1, default 0).

This is an imitation of three glass filters that Kenko sells (NOSTALTONE Blue, Orange, Green). It was fitted to pictures that the maker shows with and
without each of them. It is not the maker's product and contains no data of the maker; it is not said to equal the glass, and the program does not name it.

## What the filters do, and how it is done

| | Colour | Softness | Black beside bright | Reflection |
| --- | --- | --- | --- | --- |
| 藍柔 | little, seen in sky and shadows | strong | lifted, a little blue | orange to yellow |
| 橘柔 | strong, warm | very weak | stays | green to cyan |
| 綠柔 | pale green all over, blue sky towards cyan | weak, more against the light | lifted a little | pink |

- **The light before the curve.** A filter sits before the lens. The picture's light is taken back through a general curve of a camera, mixed there and
  brought forward again. Mixed in the finished picture, blacks were two to three times as milky as in the measured ones.
- **Moved, not added.** A part of the light (30 % blue, 6 % orange, 8 % green) goes astray, by four blurs with a sigma of 1.2, 5, 15 and 45 % of the longer
  side; it is missing where it came from. A grey keeps its brightness (the glass takes about a third of a stop; that is the exposure's business).
- **Strength 50 is one filter**, 100 is two. **Radius 35** is the spread that was measured; more is what a longer lens does.

How bright a clipped place was is not in the picture, and the halo depends on it. Three rules, none with a hard limit:

1. A saturated colour (blue sky, yellow petal) counts as bright as it looks. In the first attempt a clipped blue channel was a blue lamp, and a meadow under
   a blue sky turned violet. The same holds for the light that goes straight through: the last part of a channel (from .82) is pressed together in a
   colour, 1 counting as .93, and drawn apart again afterwards; the less, the closer to white. Without that a blue of 255 stayed 255 behind
   orange glass, and the sky turned lavender. White and grey are not touched.
2. Clipped white counts a little more; in orange and green several times, the less the larger the white area is.
3. A lamp is small and clipped, and either the surroundings are dark or the lens itself has left a glow around it that is as bright as they are. The glow
   is read from the *darkest* place within 2 % (less the darkest within 6 %): light that reaches even there is the lens's. It gives the strength and the
   colour of the lamp. Paper, a dress and a window have an edge and no glow. What lamps have beyond white has a halo of its own (12 % at a
   sigma of 2 %, 22 % at 5 %, 66 % at 10 %): with the spread of the rest it was an even fog, and the far corners of a night were grey.

**The ring.** One, around a single strong round source. Measured on the maker's pictures: the radius follows the focal length (11 % of the longer side
at 28 mm, 26 % at 60, 37 % at 80; here 12.5 % at 擴散半徑 35, 26 % at 69, 50 % at 100); the centre lies .42 and .53 of the way from the sun to the middle of
the picture (here .4); red, green and blue have their own radius (-.8, -.15, +.45 % of the longer side); the outer edge is sharp, the inner soft; the
side towards the sun is brighter, 3 to 1; a small disc lies at 1.7 times the way from the sun to the middle. It is light before the curve too, so it is seen
over dark things and hardly over white. Its strength goes to 0 when the source is weak, large, long, or not alone: a street with several lamps, a window, a
wall and a white sky have none. Nothing is calculated while the slider is at 0.

## Measured

Pictures: screenshots of the maker's pages, kept outside the repository; nothing made from them is in it.
<https://kenkoglobal.com/lp/nostaltone/>, <https://kenkoglobal.com/product/nostaltone_blue>, <https://kenkoglobal.com/product/nostaltone_orange>,
<https://kenkoglobal.com/product/nostaltone_green/>. The two pictures of a pair were aligned, blurred with 6 px, and compared where the real one is not clipped.
How far off, code values of 255, red green blue, after one factor for the brightness of the whole picture:

| Picture, filter | no filter | skeleton | now |
| --- | --- | --- | --- |
| windmill, blue | 9.4 11.5 16.7 | 3.6 3.8 4.2 | 3.5 3.6 4.1 |
| windmill, orange | 12.6 2.3 22.1 | 2.9 2.1 4.4 | 2.9 2.1 4.1 |
| windmill, green | 7.0 16.3 3.0 | 3.2 3.0 4.9 | 3.2 3.0 4.7 |
| slope under a blue sky, blue | 14.7 14.3 24.4 | 6.1 7.0 29.3 | 5.0 4.9 5.9 |
| street at night, blue | 22.1 23.4 35.0 | 14.7 16.7 18.9 | 9.3 8.2 10.0 |
| sunset, blue | 19.2 12.9 7.7 | 18.3 12.9 6.8 | 15.3 10.5 6.5 |
| autumn wood, orange | 6.5 6.1 10.4 | 7.4 4.8 5.1 | 6.4 4.8 5.2 |
| sun behind a tree, orange | 11.4 8.1 12.4 | 8.9 7.8 12.5 | 7.2 6.5 10.8 |
| sunflower, green | 32.5 24.0 21.3 | 17.1 11.7 25.5 | 15.4 14.8 22.5 |
| cherry blossom, green | 19.5 17.0 16.5 | 16.6 12.9 15.6 | 16.6 12.7 14.8 |

The windmill is the best of them: one camera position, all three filters. The others were taken one after the other by hand, with other exposures.

Darkest 2 % of the windmill: none 35 37 29; blue 64 70 70, ours 61 66 65; orange 41 43 26, ours 45 42 23; green 36 50 37, ours 35 53 36.

A blue sky, code values: windmill 199 217 242, with the real orange glass 210 218 225, ours 208 216 228. A RAW photo whose sky has a clipped blue (212 228 255):
ours 221 228 240 (243 to 247 and lavender in the brighter parts before the rule for the direct light), green 199 232 247.

The night without any factor, the light added around the street lamp (code values, real | ours):

| Distance, % of the longer side | real | ours |
| --- | --- | --- |
| 2 to 3 | 93 106 97 | 102 106 107 |
| 4 to 6 | 80 89 79 | 70 75 82 |
| 8 to 10 | 58 60 60 | 48 50 58 |
| 13 to 16 | 46 46 56 | 35 36 49 |
| 25 to 30 | 25 23 38 | 24 23 38 |

2nd, 10th and 50th percentile of the night: real 5 2 17, 8 5 29, 43 34 73; ours 5 2 20, 8 5 31, 45 36 73 (without a filter 0 0 0, 2 1 3, 13 7 27).

Made pictures (`benchmarks/colour_mist32.py scenes`), 5th percentile of the light x 1000, none | blue | orange | green: bright room with a clipped window
9 | 55 | 20 | 39 (the skeleton had 125 with blue; the version of 黑柔擴散 that was given up for its milkiness 115), dark room with a window 9 | 13 | 12 | 18,
white page on a dark table 7 | 21 | 13 | 26, white sky over a meadow 65 | 163 | 92 | 138. None of them has a lamp by rule 3, nor a ring.

**One picture at every size.** Preview (1560 px) against a file of 4000 px: .002 to .006 of 255 on average, 99 % within .07. A part of the frame has the same bits as
the whole, also without AVX-512. No step above one level of 8 bits along the veil of a lamp at 6000 px, and no crease in 16 bits. Crop, turn and
perspective come after the rendering: they cut and turn the ring with the picture. All maps come from the frame as it is at that point, with a new sky, petals,
lens blur, lamps and a reference match on parts of a person; `maps_source` (the window's copy for the other effects) is not used.

**Speed** (Linux, 2 cores, no GPU), a render against 黑柔擴散 of the same strength: 1560 px 1.4 to 2
times (190 to 400 ms against 150 to 200; the maps take 90 to 270 ms at any size); 12 MP 1.1 times, 24 MP 1.0 to 1.15. Where most of the frame is a blue sky at its end 1.5
to 1.7 times at 12 MP and up to 1.5 at 24. Without AVX-512 1.8, 1.4 and 1.1 to 1.3 times, measured before the rule for the direct light.

**Old edits.** 54 records with all effects, film looks, masks and lamps, each in both versions of glow, drawn by 3.2.0 before the filters
(`de951ef`) and by this branch at `fdb2a56` (since then only `colour_mist.py` has changed, which they do not enter), in separate processes: 482 pictures (preview, drag, thumbnail, 100 % view, a part of it, TIFF), 108 records and 108 names of
thumbnails, 0 different (SHA-256). Lamps with depth and shafts of light were left out: the depth model is not on the machine.

## Known, not solved

- Not known: the maker's data, how the glass behaves at other apertures and on other cameras, the curves of the cameras. All numbers are from web pictures of one
  maker, most of them from one camera brand, of which the exposure is not given.
- The halo of a sun in front of a bright background (the tree) is about half as strong as the real one 4 to 8 % away from it. A large sun that is cut by
  the edge of the picture (the wood) counts as a bright area: no halo of its own, no ring.
- The sunset is 1/2 to 1 stop darker in the picture with the filter. So its corners are darker than ours, and how much of it is the filter cannot be told.
- White that an edit has laid lower than 1 (the tree: 233 of 255) turns cream under 橘柔; the real sky there stays white.
- A lit shop in a red wall gets too red a halo. A small bright thing with a glow in the dark counts as a lamp, whatever it is.
- 綠柔 against the light: the sunflower's shadows are less green-blue than in the real picture, whose sun is outside the frame.
- The ring of 藍柔 at 100 is clearer than in the maker's sunset. For 綠柔 the maker speaks of pinkish ghosts and not of a ring; ours has the shape of the other
  two in that colour. Further ghosts (the wood and the sunflower have two discs in other places) are not imitated.
- Banding: 8-bit files are written without dither, as before.
- Not tested: physical Mac and Windows, GPU.

## Reproduce, take back

    cd tests && PYTHONPATH=.. python -m unittest test_colour_mist32 test_colour_mist_panel32
    python benchmarks/colour_mist32.py scenes | halo | sizes | speed

A record names the filters by `features: {colour_mist: 1}`; an earlier build then draws 黑柔擴散 and says that something is newer. Pictures and records without these
modes are as before. Rollback: revert the branch.
