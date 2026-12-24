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

## Lateral chromatic aberration: the table in the file is not used

The file's table does not describe what the files show. Red against green along the radius, measured by phase
correlation on LibRaw's linear interpolation (200 windows, daylight photo, the Sigma): +0.6 px near the centre to
+1.7 px towards the edge. The table times the radius: +0.06 to +0.42 px. On the fixture (another lens) red agrees
near the centre (0.73 against 0.74 px) and falls behind outwards (1.2 against 2.3 px); blue does not agree. The
measurement itself is biased by the interpolation of the sparse red and blue sites, by an unknown amount. Lightroom's
rendering of the night photo shows red displaced inwards by 0.7-1.2 px, the other way. A correction therefore needs
its own estimate from the picture (2.5: left for later; the red and cyan edges on high-contrast borders remained).

### 2.8 (2026-12-24): measured on the frame and taken out

`lens_profile.find_fringes` measures the displacement on the frame as LibRaw interpolated it (before the cleaning
steps, so that none of their settings changes what is measured). `lens_profile.apply` resamples the frame as
before and then adds what the camera's red and blue, read where the lens drew them, differ from that; the develop
has the same amount taken off all three channels that this adds to the luminance, so the luminance of the frame
is the one without the step, pixel for pixel, and only the colour moves (the steps before it that promise to keep
the luminance still do at the end of the develop). Only with the mode `embedded`; `TONERELAY_LENS_CA=0` turns it
off; no stored setting. `raw_develop.last_fringes()` tells what the last develop on the thread took out.

How it is measured: 7 x 11 windows (256 px in a frame of 5000 px and more, 128 px from 2000 px, none below), the
fine detail of red and blue against green's by phase correlation in the camera's own channels, the part along the
radius fitted with (a + b rho^2) times the radius. A plane is corrected only if at least 30 windows count, 8 of
them beyond 0.6 of the half diagonal, in three quarters of the frame; if their spread around the line is at most
0.4 px and nothing moves across the radius (0.25 px); if two halves of the windows give the same line; if the line
is at least 0.3 px somewhere (0.15 px in a 128-px window) and, cut to 3 px, still explains the windows; and if
measuring the windows again with the plane resampled leaves less than half. What that second measurement leaves
corrects the line once (the correlation reads a displacement between two whole pixels towards the nearer one).

What the frames show (three daylight photos, two lenses, X-T5; an independent set of 9 x 13 windows on the result):

- The half-size develop shows one displacement whatever the detail's size: red 0.7 to 0.9 of its pixels at the
  median, which is 1.6 to 2 times what the full-size frame shows as a share of the frame.
- The full-size develop shows less the coarser the detail: red 0.8 px in detail of 1.5 to 8 px, 0.6 px at 2.5 to
  12 px, 0.4 px at 4 to 16 px (LibRaw's X-Trans interpolation takes red and blue detail from green). Taking out all
  that the finest band reads left the outer half displaced the other way by up to 0.44 px, so a full-size frame
  gets 0.7 of it (`FRINGE_SHARE`).
- Median displacement of red before and after, in the three bands. Full size: 0.76 / 0.62 / 0.46 -> 0.17 / 0.13 /
  0.19 px, 0.84 / 0.64 / 0.39 -> 0.22 / 0.17 / 0.15 px, fixture 0.77 / 0.57 / 0.36 -> 0.20 / 0.16 / 0.16 px; no
  part of the frame further out than 0.23 px either way afterwards. Half size: 0.88 -> 0.11, 0.76 -> 0.16, fixture
  0.68 -> 0.14 px.
- Blue was corrected in one of the six frames (0.11 -> 0.07 px); elsewhere its windows did not agree and it stays
  (up to 0.6 px in the corners of the fixture's half-size frame).
- The night photo (ISO 1250) supports no line (15 windows of 117 count in the full-size frame) and is not
  touched. In its coarser detail red lies within 0.1 px of green: the fringes seen there are not of this kind.

The displacements above are those of the camera's planes with red and blue replaced (`Fringes.luma` None); the
develop's result has the same colour differences and the luminance of the frame without the step: on the three
half-size frames it differs by more than 1.5 of 65535 at 0.003 to 0.045 % of the pixels, every one of them with
a channel at black or white.

Cost here (two threads, 40 megapixels): 0.7 to 0.8 s for the measurement and 0.8 s (one plane) to 1.2 s (both)
more in the lens step, 1.55 to 1.9 s in all; 0.3 s in all for the half-size frame. A frame that supports no line
costs the first measurement only (0.2 to 0.5 s; 0.06 to 0.15 s at half size). Stage `fringes` in the timing line.

Not verified: other cameras (a Bayer sensor's full-size frame may need the whole line, and gets 0.7 of it), other
lenses than these two, how the result looks on a calibrated display, the speed on the owner's machines. The
preview and the full-size develop are each corrected by what they show, so they do not use the same numbers. A
file whose frame supports a line at one size and not at the other is corrected at one size only (not seen on
the four files measured).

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
