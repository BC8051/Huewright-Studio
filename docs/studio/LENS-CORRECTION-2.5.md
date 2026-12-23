# Lens corrections from the RAW file (Studio 2.5, 2026-12-23)

Branch `feature/lens-correction-2.5`, based on `feature/lr-parity-2.5` @ `91ca69c`.

## Why

The owner compared his full-size export of a night photo (X-T5, Sigma 17-40mm F1.8 DC at 17 mm, f/1.8, ISO 1250)
with Lightroom's export of the same file, both untouched. Colour was close; the frames differed in geometry by up
to 30-40 px and Lightroom's edges were brighter. Lightroom's metadata names the cause: lens profile
`Camera Settings`, embedded, distortion and vignetting applied. The develop applied neither. He asked for the known
differences to be fixed.

## What the file carries

A Fujifilm RAF stores, in the FujiIFD of its raw part, tables for the lens that took the picture. They are there
for this Sigma lens too. Each is one leading number (515.9 in all three X-T5 files read; not used), then *n* radii
and *n* values (*n* = 9 on the X-T5). The radii are evenly spaced in the squared radius: 0.354, 0.5, 0.613, 0.707,
0.791, 0.866, 0.935, 1.0, 1.061.

| tag | content | Sigma 17 mm f/1.8 | same lens, f/3.2 | X-T5 fixture |
|---|---|---|---|---|
| 0xF00B | distortion, percent | -1.20 ... -9.08 at radius 1 (-10.06 at 1.061) | the same | -0.77 ... -8.01 (-9.31) |
| 0xF010 | light reaching the radius, percent | 96.5 ... 31.8 | 98.5 ... 58.0 | 94.9 ... 74.9 |
| 0xF00F | lateral chromatic aberration, red then blue | about 1e-4 | the same | 3e-4 ... 9e-4 |

So at f/1.8 this lens leaves 32 % of the light in the corner (1.65 stops) and draws the corner 9 % nearer to the
centre than a distortion-free lens.

## What the numbers mean (measured, not taken from a description)

The frame developed without correction was straightened under three readings of the distortion table and three
candidates for the radius called 1, and compared with Lightroom's corrected rendering of the same file by phase
correlation in 117 windows of 512 px. Uncorrected, the two frames differ by 22.1 px rms, 50.3 px at most. Median
radial residual in px, by distance from the centre (0-0.3, 0.3-0.5, 0.5-0.7, 0.7-0.85, above 0.85 of half the
diagonal):

| reading of the table | radius 1 = corner of | residual by distance |
|---|---|---|
| by the true radius: sensor = true x (1 + d) | the camera's picture | +1.5 +2.7 -0.1 -15.0 -40.1 |
| by the sensor radius: true = sensor / (1 + d) | **the camera's picture** | **+0.0 +0.1 +1.0 +1.2 +0.9** |
| the same | LibRaw's frame | -0.1 -0.1 +1.2 +1.6 +2.0 |
| the same | the whole sensor | -0.8 -0.5 +1.3 +3.3 +6.7 |
| by the sensor radius: true = sensor x (1 - d) | the camera's picture | -0.8 -0.8 +1.8 +6.3 +17.2 |

The reading in bold is the one implemented. The camera's picture is 7728 x 5152 of LibRaw's 7752 x 5178 frame on
the X-T5; `lens_profile.CAMERA_FRAME` holds that ratio and is used for every body, which is not checked on another
one. The corrected picture is drawn smaller about the centre by the factor that leaves no empty edge (0.9703 for
this lens: the centre of the short sides stays where it is), which is what Lightroom's frame shows.

Vignetting: the gain is 100 / percent at the radius on the sensor. With it, the difference in L between the
develop and Lightroom no longer depends on the distance from the centre (128-px tiles, our L minus Lightroom's,
same five distance bands; `-` where there are too few tiles):

| tiles of L | off | vignetting and distortion |
|---|---|---|
| 2-8 | +1.4 +1.5 +0.4 -0.5 -0.8 | +0.6 +0.9 +0.8 +0.8 +1.0 |
| 8-25 | +1.6 +1.2 +0.4 - -10.0 | +0.4 +1.0 +1.3 - +0.4 |
| 25-70 | -1.0 -1.9 -3.0 - - | -1.4 -0.5 -0.8 - - |

Colour difference to Lightroom on the same tiles (dE00): median 0.53 -> 0.44, mean 1.06 -> 0.63, 90th percentile
2.31 -> 1.16.

Lightroom's eight exports of 2026-12-22 were made with the lens profile off (`LensProfileEnable` 0): their geometry
equals the uncorrected develop (2.0 px rms, a constant offset), so they say nothing about this step.

## Lateral chromatic aberration: not done

The file's table does not describe what the files show. Red against green along the radius, measured by phase
correlation on LibRaw's linear interpolation (200 windows, daylight photo, the Sigma): +0.6 px near the centre to
+1.7 px towards the edge. The table times the radius: +0.06 to +0.42 px. On the fixture (another lens) red agrees
near the centre (0.73 against 0.74 px) and falls behind outwards (1.2 against 2.3 px); blue does not agree. The
measurement itself is biased by the interpolation of the sparse red and blue sites, by an unknown amount. Lightroom's
rendering of the night photo shows red displaced inwards by 0.7-1.2 px, the other way. A correction therefore needs
its own estimate from the picture and is left for later; the red and cyan edges on high-contrast borders remain.

## What the develop does

`lens_profile.read(path, mode)` reads the tables (None for another kind of file, a damaged one, tables outside
plausible ranges, or `TONERELAY_LENS_CORR=0`). `raw_develop.develop_camera_raw(..., lens=tables)` applies them to the
linear 16-bit frame after the cleaning steps and before the tone curve is fitted to the camera's preview (which the
camera has corrected in the same way): the gain, in 16-bit fixed point (1/8192 steps; a float gain took 1.9 s of a
40-megapixel frame in OpenCV, this takes 0.1 s), limited to three stops and to white; then one bicubic resampling
in stripes on the develop's threads. Stage `lens` in the timing line. Here (two threads, 40 megapixels): 0.86 s for
both, 0.11 s for the vignetting alone.

`RawOptions.lens_correction`: `embedded` (default), `vignetting` (no pixel moves), `off` (the pixels of
2.5.0-dev.1). Detail panel: 鏡頭校正, below the look. Legacy camera-RAW develop only; FP32 and Native F do not have
it, like the other steps of this panel.

## Earlier records

Correcting distortion moves the picture by up to 3 % under anything that was placed on it. A record saved without
the setting gets `vignetting` when it holds masks, strokes, studio lights, light shafts, a sampled film base, or
non-default Lens Blur, Creative Rays or portrait settings; otherwise `embedded`. A record that names the setting
keeps it. A stored same-scene colour match holds only on the frame it was fitted to: the digest leaves the setting
out while it is `off`, as it does for the former look.

## Tests

`tests/test_lens_correction25.py` (26): reading a RAF made by the test (modes, one table missing, flat tables,
implausible values, other and damaged files); a barrel frame made by the test comes back straight (measured 398
and 6.0 of 65535 against limits 700 and 15; uncorrected 17769 and 371; with the rejected reading 10749 and 97); no
empty edge for landscape, portrait and half size; a pincushion table keeps the corners; a flat field comes back
within 1.2 %; in place for vignetting alone; the gain stops at white and at three stops; threads give the same
pixels; half size within 40 dB of the reduced full size; the option, its field order, earlier records, the digest;
on the X-T5 fixture: off is the develop without the step, the size stays, the corners get light back, the picture
moves as the table says within 1.5 px, vignetting alone moves nothing. `tests/test_noise_sliders25.py`: the
selector, the develop dialog keeps it, off and back. `tests/test_raw_clean25.py`: the digest of earlier records.

## Not verified

- Any body other than the X-T5, any Fujifilm file whose tables have another count, GFX and Bayer bodies.
- The owner's M4 (time of the stage) and Windows hardware.
- Lenses with distortion that is not monotone (the scale rule handles barrel and pincushion; moustache distortion
  is not tested).
- The analysis caches of Lens Blur and colour matching across a change of the setting (they are keyed by the RAW
  options, which now include it; not exercised by a test).
- Highlights at the edge that the gain takes past white are clipped; Lightroom may keep more.
