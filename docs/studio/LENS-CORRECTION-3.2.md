# Lens corrections in 3.2: Canon, Olympus, sliders, `.lcp` files, Lensfun

Branch `wip/3.2-lens`. Builds on LENS-CORRECTION-3.1.md, whose rules hold: an edited photo keeps its picture, the files of the
makers of 3.1 keep every pixel, and nothing is applied that was not laid beside the camera's JPEG.

## The list of checked lenses

`tone_relay/lens_checked.py`. The makers of 3.1 were checked on dozens of files each. Of Canon and Olympus there are five files, so
a correction counts per camera and lens: what is on the list is applied unasked, everything else is read, named in the window
(「有這支鏡頭的資料，還沒有驗證過」) and applied only when it is asked for.

To add a line: `python benchmarks/lens32/against_jpeg.py <RAW files>`; it prints the lines of those that pass. The file needs a JPEG
of the camera with the camera's own correction switched **on**, and a lens that bends something. After a release the line needs the
next number of `frame_change.VERSION`, so that photos edited before it keep the list they knew (`RawOptions.lens_known`).

The tool gives for the makers of 3.1 what 3.1 found (pixels of a frame 1200 wide, outer tiles, nothing fitted):

| file | before | after | light of the edges, `k` |
| --- | --- | --- | --- |
| OM-3, M.17mm F1.2 | 13.96 | **0.12** (nine in ten 0.20, scale -0.01 %) | |
| S1 II, 24-60 | 20.63 | 0.07 | |
| Z50 II, 16-50 | 7.15 | 0.14 | 0.95 |
| X-E5, 23 mm | 2.23 | 0.12 | 0.90 |
| X-T5, 18 mm | 5.30 | 0.39 | 0.95 |
| X-T30 III, Tamron 17-70 | 11.46 | 1.09 | 1.00 |
| A7 V, off in the camera | 0.09 | (4.40) | |
| R6 Mark III, off in the camera | 0.10 | (2.40) | |

## Olympus and OM System

`ImageProcessing` (0x2040), 0x150A: four floats a, b, c, z. s = o z (1 + a (o z)^2 + b (o z)^4 + c (o z)^6), radius 1 at the corner
of the camera's picture (0x0614 x 0x0615). On the only file at hand z is 1; a file with another z is not used. The size of the
drawn picture is as the file says (scale left: -0.01 %).

Not used:

- 0x0801, sixteen numbers from 8192 up, which look like the light the lens loses (0.5 stops at the corner). The JPEG shows 0.05 of it:
  the camera's shading compensation was off.
- 0x150C, two polynomials that are probably the lateral chromatic aberration. The program measures that on the frame
  (`lens_profile.find_fringes`); for these cameras it is not switched on, because nothing was measured on their frames.

## Canon CR3

ExifTool 13.71 knows the packet 0x4015 in the track of timed data (CTMD, records 7 to 9, 0x927C): an axis of radii, a curve
s / o x 16384 and a curve of the light x 8192, at places that depend on how the packet is built (three kinds, told apart as ExifTool
does; two were seen in files here). The plan of 2026-12-28 said that Canon's files have nothing that can be read: that is wrong for CR3.
Found here:

- **The axis is in millimetres on the sensor**, 4095 for 21.63 mm. The full frame ends at 4095, the V1's sensor (18.4 mm) at 2096;
  the RF 50 mm F1.4 L VCM goes on to 4543. The reader takes the size of the sensor from EXIF (FocalPlaneXResolution).
- **The first number of the curve (16384) is no part of it**: the next ones go on to 0.9976 (24-105 mm) at the centre.
- **No file here can prove it.** Two have the correction switched off in the camera, and the V1's curve is 1 everywhere (its JPEG lies on
  the uncorrected frame, 0.12 px). The same lenses in Lensfun's database, measured by other people on other copies: 1.1 px of 22.6
  (24-105 mm at 42 mm, between their 35 and 45 mm) and 0.95 of 10.6 (50 mm). So the reading is sound, and how large the camera draws
  the picture is not known. **Nothing of Canon is on the list.** Switched on by hand, the picture is drawn as large as leaves no empty edge.
- **The curve of the light is not offered.** All three cameras had their peripheral illumination correction on. The R6 Mark III's JPEG shows
  0.35 times what the curve says, the V1's five times (0.5 stops at the corner where the curve says 0.1).
- CR2 (one file, 70D): the packet holds no curve.

## Records

`frame` 3 stands only in the records of `.cr3`, `.orf` and `.ori` files (`frame_change.version_for`). 3.1.0 says of settings with a `frame`
it does not know that a newer version made them, so all other records keep 2. An edited record of 3.1 for one of these files is read as
`off` with `lens_kept`, as 3.1 did it for Sony. Every place that writes a record has to say for which photo:
`encode_state(state, path=...)` (the catalog, `sidecar.py`, `adobe.editable_packet`).

## Sliders for any photo

`RawOptions.distortion` (Lightroom's manual Distortion, 2.5) was there already, in 裁切與幾何; it is shown at 鏡頭校正 as well, one
setting under two sliders. New: `vignetting` (-100 to 100) and `vignetting_midpoint` (`lens_manual.py`), a factor in linear light, two
stops at the corner for 100. Both work on the loaded frame of any photo (`imaging.load_photo`), after the distortion, and are not stored
at 0.

The frame is a finished picture, so the lift gives way near white: a pixel's largest channel is taken for light that was held back
already. Outer part of the frame (beyond 0.6 of half the diagonal), 手動暗角 60:

| photo | at the limit before | with a plain factor | as it is |
| --- | --- | --- | --- |
| 70D, sky and snow | 0.0 % | 30.9 % | 0.0 % |
| X-T5 | 12.2 % | 30.7 % | 12.4 % |
| R6 Mark III | 5.9 % | 9.7 % | 6.1 % |
| V1, clouds | 0.0 % | 1.4 % | 0.0 % |

A held slider draws on the settled preview (`Held`, 10 ms of processor time at 1560 x 1040; mean 0.9 of 255 from the frame that is
loaded when it is let go). 24 megapixels take 2.5 s for the file.

## Numbers the photographer brings along: `.lcp`

`lens_lcp.py` reads a profile in Adobe's format; `lens_curves.py` makes the tables of one photo of it (its focal length, aperture, size of
the sensor); `lens_sources.py` decides which numbers are used. No profile comes with the program, and none is in the repository: the
tests write their own. The reading was not tried on a real one, because there is none here. Refused, with a reason: more than 32 MB, no
XML, a DOCTYPE or an entity, fisheye models. Left out: k4, k5 and the centre (not symmetrical), the lateral chromatic aberration.

The order for a photo nobody has edited: what is remembered for the lens; numbers in the file that were checked; a profile that was
imported and is for this lens; numbers in the file that were not checked (named, not applied); the lens in Lensfun's database (named, not
applied). What the camera had switched off stays
off. A source that was chosen for a photo is applied in any case.

**An edited photo keeps its picture**, whatever is imported, remembered or thrown away later:

- `RawOptions.lens_profile` says whose numbers, `lens_numbers` has them (64 numbers, under 500 characters). The develop always goes by
  that text, so the picture is the same before it is stored and after, and on another computer.
- `lens_settled`: the photo was edited; nothing is looked for. It is no setting (`compare=False`) and not stored: every edited record is
  read as settled, but for one that got its edits by a paste and was never developed, which says `lens_open`.
- Pasting takes a chosen source along, never the numbers: they are of another focal length.
- 3.1.0 says of such a record that a newer version made it (`features: {lens_profile: 1}`) and does not correct the lens.

## Lensfun's database

- **Source**: https://github.com/lensfun/lensfun, `data/db` only, commit 87f8212fb2378b23f40b02cb9c826894970ebb3a (2026-12-27). Its library is
  not used.
- **Licence**: CC BY-SA 3.0. The text, the source, the version and the hash lie beside the data in `tone_relay/assets/lensfun/`; the window
  names Lensfun and the licence with every photo that uses it, and where a lens is chosen.
- **What was changed**: `scripts/build_lensfun_assets.py <a clone> [--check]` writes the XML files as one JSON file, packed (1 MB, 262 KB
  packed). Kept: names, mounts, crop factors, distortion, vignetting. Left out: lateral colour (Huewright measures it in the photo),
  perspective, and of the vignetting all but the farthest distance. No number is altered. The result is under the same licence.
- 1579 calibrations of 1480 lenses, 1062 cameras. Reading takes 70 ms, once, on the thread that develops.

**None of it is checked, and none is applied unasked.** They are measurements of other copies of a lens. A lens would have to be laid beside
the camera's JPEG and be put on the list (`lens_checked`, source 'lensfun'); the list has none. The window says that there is something for
the lens; 全部套用, the source's name in the list, or 「這支鏡頭以後都用這個來源」 applies it. 只修暗角 does not: a photo with
that setting is developed as by 3.1.

Beside the JPEGs of cameras that corrected them (`benchmarks/lens32/against_jpeg.py --source lensfun`; only the scale is fitted):

| photo | distortion, median of 1200 px | light, share of the curve the JPEG shows |
| --- | --- | --- |
| Z50II | 0.04 px | |
| S1II | 0.12 px | 0.0 |
| X-T5 | 0.30 px | 0.35 |
| OM-3 | **4.49 px** (nine in ten below 15.5) | |

So the formulas are read rightly (three lenses agree), and a lens in the database can still be wrong for a camera's picture (the fourth).
The light is not what the cameras' JPEGs show. Two things follow where it is switched on:

- Outer part of the frame at the limit, without and with it: S1II 37.6 to 38.3 %, X-T5 11.2 to 13.8 %, R6 Mark III 5.81 % both, 70D 0 % both.
- The brightness follows the camera's JPEG as a whole, and that JPEG still has its dark corners, so the centre gets darker while the corners
  get lighter: S1II centre 173 to 165 and edge 116 to 148 of 255, X-T5 80 to 70 and 118 to 136, 70D 118 to 115 and 136 to 144. It is not
  compensated twice; it is a small loss of brightness in the middle, for the photographer to see and to correct.

A lens is found by the name in the photo: exactly (but for the way f-numbers, spaces and the maker are written), else when the maker has
only one with these focal lengths, this speed and the same beginning. Focal length and speed alone ("50mm F1.4") name a lens only when one
fits the mount. Not found here: XF23mmF2.8 R WR and the Tamron 17-70 mm for X. A lens that is not found is chosen from a list.
The size of the sensor comes from the camera list; a crop mode is seen from the pixels per millimetre.

## What lies on the photo goes along

Masks, strokes, repairs, lights, the picked film base, the guide lines and the crop are fractions of the developed frame, and a
correction of the distortion moves the picture in it. Up to 3.1 they stayed where they were. Now a change of the lens correction, of its
source, of the manual distortion, or a paste that changes one of these, takes them along (`lens_move.py`), in the same step of the history:
both corrections are rules of the distance from the centre, so the way from the old picture to the new one is one too.

- The files are read on a worker. The crop keeps its proportions; a repair's stored mask is drawn again; brush sizes stay.
- What is pasted in the same step lies where it lay on the photo it is from.
- A same-scene match is refused with the reason as before, when the develop it was made with has changed; it has to be made again.
- A record that is read moves nothing.

Pieces of real photos without the correction, looked for in the developed picture with it (1500 px wide; how far they had moved at most, and
how far beside the worked out place they were, median): S1II 44.7 / 0.52 px, OM-3 37.8 / 0.46, X-T5 15.2 / 0.36, R8 12.0 / 0.30, Z50II 10.3 /
0.28. The place is found to a whole pixel, so this is the measure's own step.
