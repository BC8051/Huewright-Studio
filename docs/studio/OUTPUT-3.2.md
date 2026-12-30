# 3.2 output: room 1 of three (feature/3.2-output, 2026-12-30)

From `fix/3.1.1`, which is in it. Two agents at the owner's wish, each branch read and merged by the main one. Not merged into
`integration/3.1`, no package, no release. The order: project document `Huewright_待辦指令_3.2_三個聊天室_2026-12-30`, section 3.

What holds for all of it: a photo that was edited before is exported byte for byte as before; everything new is off, or 0, until it is
chosen; what stands at its default is not in the record; no photo's own file is written.

| order | what | code | account |
| --- | --- | --- | --- |
| 3-2 | several versions in one export | `export_presets.py`, `export_versions.py`, `exports.export_targets` | below |
| 3-3 | borders, wider sheets, collages, before and after | `social_layout.py`, `social_export.py`, `social_window.py` | below |
| 3-4 | lens corrections for Canon and Olympus, `.lcp` files, Lensfun, sliders; masks and the crop go along | `lens_*.py` | LENS-CORRECTION-3.2.md |
| 3-5 | to Photoshop and back | `photoshop.py`, `photoshop_window.py`, `tiff_photos.py` | below |
| 3-6 | Display P3, Adobe RGB, smooth gradients | `colour_spaces.py`, `output_space.py` | below; the second step is a report, WIDE-GAMUT-3.2.md |
| 3-7 | what a Fujifilm camera was set to; the colours of the camera's JPEG | `fuji_settings.py`, `fuji_panel.py`, `camera_look.py` | below |
| 3-8 | colours for new cameras from a small file: the reading end, nothing is published | `camera_updates.py`, `camera_updates_panel.py` | CAMERA-COLOURS-3.2.md |
| 3-9 | larger pictures with a model | nothing in the program | a report only, UPSCALE-3.2.md |

## Several versions in one export

A photo is opened, developed and computed once, at full size, and every ticked version (type, size, quality, sharpening, watermark,
folder, file name, border) is written from that picture. A 24 megapixel RAW in three versions: 10.4 s, one after the other 23.8 s; the
most memory is the same, 1.15 GB. With nothing ticked the export window and its files are what they were: 38 exports, 58 files, compared
with 3.1.0 byte for byte (`benchmarks/export_versions32`).

`exports.export_photo` is now `export_targets` (up to the finished picture) and `_write_rendered` (one file). A new step belongs into the
first one.

## Sheets for social media

Every width is a share of the picture, never pixels. A border belongs to a version. A collage (two to nine photos) and before and after
have windows of their own; each photo goes the way of every export, one at a time.

## To Photoshop and back

The photo with its edit becomes a 16-bit TIFF beside it (`NAME-編輯.tif`), the program is started with it, and once the file was saved it
stands in the list behind its original, as a photo of its own. It works with any program the user chooses in the preferences.
**Tried with a stand-in only; no Photoshop was at hand.**

`tiff_photos.py` opens TIFFs the reader refused (Lab, several saved selections, 16-bit CMYK). Two kinds are still read as 3.1.0 read
them, which is wrong (premultiplied transparency; grey with several selections): shown rightly, photos edited before would be exported as
other ones. The window says so beside the photo. The owner has to decide.

## Display P3, Adobe RGB, smooth gradients

The same colours in another space, with its profile; no colour more than in sRGB, and the window says that. The profiles are made here.
Smoothing is off by default and works on JPEGs of quality 95 and more. With both at their defaults 20 files are those of 3.1.0.

## What a Fujifilm camera was set to

Under the capture data, folded away, only for photos of Fujifilm cameras. 150 numbers and five files read as ExifTool 13.71 reads them.
The names are those of the manuals (Traditional: X-T5; Simplified: GFX100S II); fluorescent lamps and white priority are translations.

參考相機 JPEG 的顏色 takes the JPEG in the RAW as the reference of the match of the same scene, only when it is pressed, one step to undo.
Mean CIEDE2000 to that JPEG on a quarter of the size, before and after: X-T5 3.26, 1.44; X-E5 2.53, 1.11; X-T30 III 2.94, 1.29. It is not
Fujifilm's processing, and the window does not say so. Refused: OM-3 (the camera's noise reduction), R8 HDR PQ (no JPEG).

## Not known

- No Photoshop, no Mac with a screen, no portrait-format RAF made by a camera, no Olympus file but one and no Canon file with the correction
  switched on were at hand.

## Rollback

Revert the merges of `wip/3.2-*`. Records of `.cr3`, `.orf` and `.ori` files say `frame` 3: 3.1.0 opens them, names them as made by a newer
version and leaves them alone. All others are records of 3.1.
