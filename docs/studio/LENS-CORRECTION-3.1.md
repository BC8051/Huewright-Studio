# Lens corrections of Sony, Nikon Z and Panasonic files (3.1)

Branch `feature/3.1-lens-embedded`, based on `fix/3.0.1-new-cameras` @ `0936279`. Owner, 2026-12-28 11:34 (Taipei):
step 1 of the lens plan (the numbers the RAW file itself carries) goes into 3.1; 11:35: two agents write it, three
agents then test everything. No merge into `main`, no package, no release.

## Rules

1. **An edited photo keeps its picture.** Up to 3.0.1 a Sony, Nikon or Panasonic photo was developed without any lens
   correction although its record says `lens_correction: embedded` (that had no effect). Such a record must not start
   to move the picture. A photo without edits gets the correction.
2. **Fujifilm RAF files and every file of another maker keep every pixel** (SHA-256 against tag `v3.0.1`).
3. The camera's own switch is followed: what the photographer switched off in the camera is not applied by the mode
   `embedded`. The mode `always` applies it all the same.
4. A correction is applied only where it was checked against the camera's own JPEG. What does not pass stays out, and
   the document says so.
5. The preview and the export show the same geometry.
6. No claim beyond what was measured. `支援 X-T6` may not be written.

## Shared interface (changes to it go through the main agent)

| name | meaning | owner |
| --- | --- | --- |
| `lens_profile.MODES` | `('embedded', 'always', 'vignetting', 'off')`; `always` = `embedded` without rule 3 | fixed here |
| `lens_profile.read(path, mode)` | RAF as in 2.5; any other file goes to `lens_makers.read` | data |
| `lens_profile.LensTables` | may get new fields with defaults that leave RAF results untouched | data |
| `lens_makers.info(path)` | `LensInfo` for the window's line under the control | data |
| `frame_change.VERSION` | 2: the record was made by a version that uses the numbers of all makers (1: 3.0.1) | records |
| a record without that mark, edited, for a file that is not a RAF | read as `lens_correction: 'off'` (the same pixels as in 3.0.1, and the window says what is true) | records |

## Stored edits and the window

Every record up to 3.0.1 says `lens_correction: embedded`, also for a Sony, Nikon or Panasonic file, where that did
nothing. The number `frame` in a record says by what version it was made: none = 3.0.0 or earlier, 1 = 3.0.1, 2 = a
version that uses the numbers of all makers (`frame_change.VERSION`).

**Reading a record without `frame` 2** (`edit_state.decode_state` with the photo's path, then `frame_change.keep_lens`):

| the photo | its record | read as |
| --- | --- | --- |
| RAF, JPEG, TIFF, HEIF, DNG, CR2, CR3, ORF, PEF and the other endings in `frame_change.SAME_LENS` | any | what it says |
| any other RAW (ARW, NEF, RW2, RWL ...) | not edited | what it says: the correction of 3.1 where the file has lens data |
| the same | edited, `embedded` or `vignetting` | `off`, with the note `lens_kept` |

The ending decides, no file is opened. Until 9b02157 every edited RAW was opened for it, some twenty reads: the test of the
stored edits measured 89 s in place of 19 for a folder of 2000 photos (1500 edited) with 2 ms per access, every time it
was opened. An older edited photo whose file turns out to have no lens data is `off` as well: the same pixels, and the
window says that there is nothing to read.

- **Edited** is what the badge on a thumbnail says: `copy_settings.modified` finds a setting that differs from a new
  photo's. A crop alone, a white balance alone, a match, a negative count; a rating, a flag or a label do not (they are
  in tables of their own).
- A record without any `frame` goes through `carry_over` first (the margin of 3.0.0), one with 1 does not.
- Written again, the record has `frame` 2, `off` and `lens_kept`. `lens_kept` says that nobody chose this `off`.
- The same holds for every way a record is read: the catalog, the records of renamed and of changed files, the `.xmp`
  beside a RAW, its earlier versions. Settings of Adobe's programs alone (a packet without a record of ours) are no
  edits of an earlier version: such a photo gets the correction. Where our record in the `.xmp` is that of an unedited
  photo and another program changed its values, the two together count as edited.
- **A later version that reads numbers this one does not** (`info` said there were none) has the same problem again: it
  needs `frame` 3 and a rule for the files it adds.

**What is stored under a name taken from the develop settings:**

| | depends on the lens mode by | what was done |
| --- | --- | --- |
| a same-scene match | `same_scene.decode_digest` in its evidence | `with_lens` takes the digest along: what held holds, what was refused stays refused |
| the kept thumbnail of an edited photo | `edit_state.look_digest` | the name of a photo with `off` is the one 3.0.1 gave it, the picture is found again; one with a correction has a name of its own, so that a picture without it is never shown for it |
| results of the AI RAW noise reduction | not at all: the network has the frame before the lens step | nothing |
| depth, subject, faces, repairs | the pixels they were made from | nothing: the pixels are the same |
| the frames in memory (`decoded_options`, `FullFrame`, the comparison side) | the whole `RawOptions` | nothing |
| the guard of a match (`content_guard`) | not at all | nothing |

Found on the way, in 3.0.0 and 3.0.1: a same-scene match on a photo whose develop settings are not the plain ones was
refused as "decode-changed" as soon as the program was started again. A stored 0.0 is read as 0, and the digest is taken
from the text of the numbers. A match that holds when it is stored now holds when it is read
(`edit_state.digest_as_read`). A record of 3.0.1 in which it was refused stays as it was: its picture is without it.

**Copying.** With the group 細節與 RAW 顯影 the lens mode goes along as before, with two exceptions
(`copy_settings._keeps_lens`): an `off` with `lens_kept` is not handed on (pasted onto a RAF, or onto a new photo of the
same camera, it would switch a correction off that nobody asked to switch off); and a photo with `lens_kept` on which
something is placed that stays there (a mask, a stroke, a light, a crop) does not take over a plain `embedded`, which
would move the picture under it. A mode chosen for the source (`always`, `vignetting`, `off` by hand) always goes along.

**Back to 3.0.1.** It reads a record with `frame` 2 and keeps all edits in it. `always` is a word it does not know: it
reads `embedded`, or `vignetting` when something is placed on the photo. On the files of the new makers neither has an
effect there. On a RAF with placed things `vignetting` leaves out the distortion.

**The window** (編輯 › 細節 › 鏡頭校正): four entries. The line under them comes from `Photo.lens`, which is read with
the photo on the worker that develops it: the lens and what is corrected, what the camera had switched off and which
entry applies it all the same, that a RAW has no such data that can be read, or that an older edit was kept. Nothing for a JPEG, a TIFF
or a DNG, and nothing with the engines FP32 and Native F, which do not correct the lens. `imaging._develop` does not ask
for the tables of a DNG. A change of the mode moves the picture and not what is placed on it, as before.

Both sides of the trial in the dialog RAW 顯影與底片轉正 have the photo's own mode now: the film base is sampled on the
left side and read from the frame on the right.

Tests: `tests/test_lens_records31.py`, with records written by the released 3.0.1 and 3.0.0
(`tests/fixtures/records-before-31.json`). With `TR_RELEASED=<source tree of 3.0.1>` that version reads what this one
writes, in a process of its own.

Measured with the first commit of the reading half (`51be249`) in a scratch copy, previews of 1200 px, SHA-256 against
the released 3.0.1: a record of 3.0.1 with an exposure of +0.5 or with the mode `vignetting` gives the same pixels on
A7 V, A7R V, Z 50, S1 II, X-T5, R6 III, OM-3, D850 and Q2 (DNG) files; an unedited record gives other ones on the Z 50 and
the S1 II only (both Sony files say that their camera had the distortion switched off). `lens_makers.info` takes .2 to .6 ms
a file (87 ARW, NEF and RW2 files, in the system's cache); reading 99 old edited records with their files took 1.9 ms each the first
time and .5 ms the second.

## What the files carry / what was measured

Data half of the feature, branch `wip/3.1-lens-data`: `tone_relay/lens_makers.py`, two new fields of
`lens_profile.LensTables` (`reference`, `drawn`) and `lens_profile.placed`. All numbers below are from files of
raw.pixls.us (CC0), developed at 1600 pixels and laid on the camera's own JPEG tile by tile (phase correlation); they
are given in pixels of a frame 1200 wide, for the tiles farther out than 0.55 of half the diagonal, **with nothing
fitted**: the scale is the one the program uses.

### The numbers

Radius: a share of half the diagonal of the camera's picture. `o` is the radius of a point in the corrected picture,
`s` the radius at which the sensor has it.

| maker | where | reading |
| --- | --- | --- |
| Sony | SubIFD 0x7037 (int16: n, then n values d); switch 0x7036 (0 off, 1 the lens needs it, 17 on, 255 none) | G = 1 + d / 2^14 at the radii i / (n - 1), straight lines between; s = o z G(o max(1, z)) |
| Nikon | SubIFD 0xC7D5 "Nikon", a TIFF from byte 10 on, tag 5 (84 bytes): byte 4 = switch (1 on, 2 off, 3 the lens needs it), from byte 20 rationals c4, c3, c2, c1, c0, at byte 64 the scale q | s = o (1 + c4 o^4 + c3 o^3 + c2 o^2) / (1 + q) |
| Panasonic (and the Leica D-Lux 4, the same file) | IFD0 0x0119, 16 int16: v5 = k, v8 = a, v4 = b, v11 = c, each / 32768; v7 & 15 = switch; v12 = the radius 1 in pixels | o = (s + a s^3 + b s^5 + c s^7) / (1 + k), turned round |

Three things differ from the readings that were known before, each with a clear answer in the files:

- **Nikon's coefficients begin with the highest power.** Read as r^2, r^4, r^6 (as in the feasibility study) the curve
  ends at the right value but takes another way: after the best scale 0.73 px stay (median of 20 files, 3.1 at most). Read
  as r^4, r^3, r^2: 0.11 px (0.46 at most).
- **Sony's radii are i / (n - 1)**, not (i + 0.5) / (n - 1): nine files with strong tables, best scale each: the
  median of the 90th percentiles falls from 2.1 to 0.45 px.
- **Nikon's block ends with a CRC-16** (0x1021, begun at 0xFFFF) and states its radius 1 (21.6 mm, also in DX files,
  where it is the corner of the DX picture all the same). Panasonic's block has two checksums. All of them fit in
  every file here; a block whose checksum does not fit is not used.

### The scale

How large the camera draws the corrected picture:

- **Panasonic: as the file says.** The best scale of 24 files is 0.9993 to 1.0014 times that.
- **Nikon: as the file says** (the number q, found in this work): 20 files within 0.02 %. The older bodies (Z 5, Z 6,
  Z 6II, Z 7, Z 7II, Z 30, Z 50, Z fc) draw 0.5 to 1.5 % larger than an empty edge would force them to, the newer
  ones, but for the Z f (0.5 %), just as large as is needed.
- **Sony, cameras with a fixed lens (DSC-, ZV-1): as the table says** (z = 1): 8 files, best scale 0.9999 to 1.0003.
- **Sony, all others: z is the largest at which no point of the border of the camera's whole picture (3:2, also when
  the photo was taken at 16:9 or 4:3) is read from outside it.** 21 files: 0.1 % or better, but for the E PZ 18-105 mm
  at its long end, see below. The file does not state z.

The size of the camera's picture inside LibRaw's frame comes from the file (Sony DefaultCropSize, or the size EXIF
states; Nikon's crop area; Panasonic's own number), for full frame, APS-C and DX crops, reduced sizes, and for frames
whose empty margin is cut (`cameras.py`). `lens_profile.placed` turns it into the frame at hand, at both sizes. A
picture that cannot be the one in the frame (0.9 to 1.35 times its half diagonal) gives no correction. `scale` keeps
its rule on top: where following the camera would leave an empty edge, the picture is drawn as much larger as is
needed (six of the files here, by at most 0.04 %).

### Distortion, file by file

"Off in the camera": the mode `embedded` leaves that out, and the JPEG shows that the camera did.

| maker | files | before (median) | after (median) | worst after |
| --- | --- | --- | --- | --- |
| Sony, corrected | 29 | 5.68 | 0.16 | 1.69 (ILCE-6300) |
| Sony, switched off | 19 | 0.17 | 0.17 | 0.70 |
| Nikon Z, corrected | 20 | 6.34 | 0.13 | 0.47 |
| Nikon, switched off (D780) | 1 | 0.14 | 0.14 | 0.14 |
| Panasonic and D-Lux 4, corrected | 24 | 9.88 | 0.55 | 1.39 (D-Lux 4) |

Lenses of other makers among them: Sigma 24-70 DG DN II on Sony (switched off in the camera), Tamron 35-150 on the Z f
(0.22 px), Olympus 12-200 on the G97, Samyang 35-150 on the S5 II, Sigma 45 on the S9.

| file | off in the camera | before | after | nine in ten tiles after | scale left |
|---|---|---|---|---|---|
| new_Z6III-HE.NEF |  | 5.39 | 0.16 | 0.23 | -0.01 % |
| Nikon_D780.NEF | distortion | 0.14 | 0.14 | 0.21 | +0.02 % |
| Nikon_Z-30.NEF |  | 2.47 | 0.10 | 0.16 | +0.00 % |
| Nikon_Z-5.NEF | vignetting | 3.11 | 0.11 | 0.21 | +0.01 % |
| Nikon_Z-6.NEF |  | 20.17 | 0.19 | 0.30 | +0.01 % |
| Nikon_Z-6_2.NEF |  | 18.91 | 0.10 | 0.17 | +0.01 % |
| Nikon_Z-7.NEF |  | 19.34 | 0.19 | 0.31 | -0.00 % |
| Nikon_Z-7_2.NEF |  | 18.93 | 0.15 | 0.20 | +0.00 % |
| Nikon_Z-8.NEF |  | 5.42 | 0.13 | 0.21 | -0.00 % |
| Nikon_Z-9.NEF |  | 1.08 | 0.13 | 0.24 | -0.00 % |
| Nikon_Z-f.NEF |  | 15.48 | 0.22 | 0.46 | -0.01 % |
| Nikon_Z-fc.nef |  | 11.23 | 0.09 | 0.17 | -0.00 % |
| Nikon_Z6_3.NEF |  | 9.30 | 0.16 | 0.27 | -0.02 % |
| sky_Nikon_Z-50_3647.NEF |  | 4.49 | 0.09 | 0.15 | +0.00 % |
| sky_Nikon_Z-5_4139.NEF | vignetting | 3.08 | 0.10 | 0.17 | +0.01 % |
| Z50.NEF |  | 4.59 | 0.10 | 0.16 | +0.01 % |
| Z50II-HE.NEF |  | 7.27 | 0.11 | 0.18 | -0.01 % |
| Z50II-lossless.NEF |  | 7.27 | 0.10 | 0.18 | -0.01 % |
| Z5II-DX-HE.NEF |  | 4.18 | 0.18 | 0.23 | -0.00 % |
| Z5II-DX-lossless.NEF |  | 4.14 | 0.47 | 0.67 | -0.01 % |
| Z5II-lossless.NEF |  | 8.10 | 0.15 | 0.25 | +0.00 % |
| DLUX4.RWL |  | 20.34 | 1.39 | 1.68 | +0.08 % |
| new_FZ83.RW2 |  | 9.29 | 0.66 | 0.87 | +0.00 % |
| new_S1IIE.RW2 |  | 20.12 | 0.12 | 0.20 | +0.02 % |
| new_S1RII-1x1.RW2 |  | 18.98 | 0.65 | 0.78 | -0.09 % |
| Panasonic_DC-G100D.RW2 |  | 18.95 | 0.82 | 1.06 | +0.07 % |
| Panasonic_DC-G9.RW2 |  | 1.63 | 0.18 | 0.35 | +0.02 % |
| Panasonic_DC-G97.RW2 |  | 24.95 | 0.72 | 0.87 | +0.04 % |
| Panasonic_DC-G9M2.RW2 |  | 0.25 | 0.65 | 0.96 | -0.12 % |
| Panasonic_DC-GH5.RW2 |  | 2.21 | 0.12 | 0.22 | +0.01 % |
| Panasonic_DC-GH6.RW2 |  | 5.76 | 0.14 | 0.22 | +0.00 % |
| Panasonic_DC-GH7.RW2 |  | 22.91 | 0.16 | 0.34 | -0.02 % |
| Panasonic_DC-GX9.RW2 |  | 4.06 | 0.66 | 0.81 | +0.03 % |
| Panasonic_DC-S1.RW2 |  | 0.53 | 0.20 | 0.31 | +0.02 % |
| Panasonic_DC-S1R.RW2 |  | 9.84 | 0.54 | 0.68 | +0.02 % |
| Panasonic_DC-S5.RW2 |  | 8.10 | 1.10 | 1.26 | +0.00 % |
| Panasonic_DC-S5M2.RW2 |  | 3.37 | 0.17 | 0.25 | +0.02 % |
| Panasonic_DC-S9.RW2 |  | 9.88 | 0.10 | 0.16 | -0.01 % |
| Panasonic_DMC-LX100.RW2 |  | 24.69 | 0.57 | 0.69 | +0.02 % |
| S1II.RW2 |  | 20.37 | 0.19 | 0.30 | +0.02 % |
| S1RII.RW2 |  | 19.30 | 0.09 | 0.16 | -0.00 % |
| sky_Panasonic_DC-LX100M2_2903.RW2 |  | 25.01 | 0.68 | 0.87 | +0.03 % |
| sky_Panasonic_DMC-FZ1000_1255.RW2 |  | - | 0.53 | 0.75 | +0.06 % |
| sky_Panasonic_DMC-GX85_2545.RW2 |  | 3.15 | 0.66 | 0.89 | +0.05 % |
| sky_Panasonic_DMC-TZ100_1451.rw2 |  | 17.18 | 0.69 | 0.86 | +0.01 % |
| A1II-lossless.ARW | distortion | 0.25 | 0.25 | 0.32 | -0.01 % |
| A1II-lossy.ARW | distortion | 0.23 | 0.23 | 0.32 | -0.02 % |
| a7RV-lossless-large.ARW | distortion | 0.09 | 0.09 | 0.14 | +0.00 % |
| A7V-compressed.ARW | distortion | 0.43 | 0.43 | 0.54 | -0.01 % |
| A7V-HQ.ARW | distortion | 0.44 | 0.44 | 0.54 | -0.01 % |
| A7V-lossless.ARW | distortion | 0.12 | 0.12 | 0.18 | -0.00 % |
| new_A1II-APSC-M.ARW | distortion | 0.22 | 0.22 | 0.32 | -0.01 % |
| new_A1II-APSC-S.ARW | distortion | 0.19 | 0.19 | 0.30 | +0.00 % |
| new_A1II-M.ARW | distortion | 0.12 | 0.12 | 0.18 | +0.00 % |
| new_A1II-S.ARW | distortion | 0.13 | 0.13 | 0.19 | +0.01 % |
| new_A7V-APSC-HQ.ARW | distortion | 0.70 | 0.70 | 0.81 | -0.01 % |
| new_A7V-APSC-lossless.ARW | distortion | 0.18 | 0.18 | 0.43 | -0.01 % |
| new_RX1RIII-L.ARW |  | 3.25 | 0.17 | 0.66 | -0.03 % |
| sky_Sony_DSC-HX99_2886.ARW |  | 11.93 | 0.10 | 0.17 | -0.00 % |
| sky_Sony_DSC-RX100M5A_2816.ARW |  | 2.56 | 0.11 | 0.18 | -0.00 % |
| sky_Sony_DSC-RX100M7_3463.ARW |  | 2.54 | 0.10 | 0.17 | -0.01 % |
| sky_Sony_ILCE-5100_2191.ARW |  | 5.68 | 0.34 | 0.75 | +0.09 % |
| sky_Sony_ILCE-6001_5145.ARW |  | 1.58 | 0.16 | 0.28 | +0.02 % |
| sky_Sony_ILCE-6100_3837.ARW |  | 7.68 | 0.24 | 0.87 | +0.06 % |
| sky_Sony_ILCE-6500_1989.ARW |  | 4.45 | 0.20 | 0.31 | +0.03 % |
| sky_Sony_ILCE-7M3_2415.ARW | distortion | 0.13 | 0.13 | 0.20 | -0.00 % |
| sky_Sony_ZV-1_4000.ARW |  | 8.83 | 0.14 | 0.22 | +0.00 % |
| Sony_DSC-RX100M3.ARW |  | 7.89 | 0.15 | 0.25 | -0.00 % |
| Sony_DSC-RX100M7A.ARW |  | 10.43 | 0.11 | 0.20 | +0.00 % |
| Sony_DSC-RX10M4.ARW |  | 10.97 | 0.10 | 0.16 | +0.00 % |
| Sony_DSC-RX1RM2.ARW | distortion | 0.12 | 0.12 | 0.24 | -0.00 % |
| Sony_ILCE-1.ARW |  | 1.71 | 0.15 | 0.25 | -0.01 % |
| Sony_ILCE-6000.ARW | distortion | 0.15 | 0.15 | 0.22 | +0.01 % |
| Sony_ILCE-6300.ARW |  | 31.25 | 1.69 | 1.98 | -0.27 % |
| Sony_ILCE-6400.ARW |  | 32.41 | 1.58 | 1.96 | -0.30 % |
| Sony_ILCE-6400A.ARW |  | 4.33 | 0.32 | 0.58 | +0.03 % |
| Sony_ILCE-6600.ARW |  | 14.87 | 0.17 | 0.32 | -0.00 % |
| Sony_ILCE-6700.ARW |  | 7.97 | 0.27 | 0.74 | +0.02 % |
| Sony_ILCE-7.arw |  | 16.04 | 0.59 | 0.75 | -0.08 % |
| Sony_ILCE-7C.ARW |  | 11.31 | 0.19 | 0.29 | -0.02 % |
| Sony_ILCE-7CM2.ARW |  | 3.65 | 0.06 | 0.11 | +0.01 % |
| Sony_ILCE-7M3.ARW | distortion | 0.12 | 0.12 | 0.21 | -0.00 % |
| Sony_ILCE-7M4.ARW |  | 0.30 | 0.15 | 0.26 | -0.00 % |
| Sony_ILCE-7RM2.ARW |  | 11.12 | 0.16 | 0.24 | -0.01 % |
| Sony_ILCE-7RM3.ARW | distortion | 0.15 | 0.15 | 0.35 | +0.00 % |
| Sony_ILCE-7RM4.ARW |  | 5.33 | 0.14 | 0.31 | +0.02 % |
| Sony_ILCE-7SM3.ARW |  | 11.13 | 0.22 | 0.49 | -0.04 % |
| Sony_ILCE-9.ARW |  | 4.59 | 0.15 | 0.22 | -0.00 % |
| Sony_ILCE-9M2.ARW | distortion | 0.17 | 0.17 | 0.26 | +0.01 % |
| Sony_ILCE-9M3.ARW |  | 1.06 | 0.24 | 0.40 | -0.01 % |
| Sony_ILME-FX2.ARW |  | 1.96 | 0.28 | 0.41 | +0.05 % |
| Sony_ZV-E10.ARW |  | 1.73 | 0.16 | 0.29 | +0.02 % |
| Sony_ZV-E10M2.ARW | distortion | 0.19 | 0.19 | 0.56 | -0.04 % |

Above 1.5 px or worse than before:

- **ILCE-6300 and ILCE-6400, 1.6 to 1.7 px**: the same lens (E PZ 18-105 mm at 97 and 105 mm, 13 % pincushion). The
  camera draws the picture 0.3 % smaller than the rule for z says; the shape is right (0.24 to 0.31 px with the best
  scale). Other pincushion lenses show a trace of it (0.08 % at 6 % distortion, 0.04 % at 4 %). No rule that gives the
  camera's number was found, and none was made up for two files. Before: 31 and 32 px.
- **DC-G9M2, 0.25 -> 0.65 px**: its numbers ask for a scale change of 0.1 % and hardly any distortion; the JPEG does
  not show it.
- Panasonic's 0.5 to 1.4 px are mostly a shift of the whole JPEG preview by 0.5 to 0.7 px (2 to 3 pixels of the RAW;
  1.1 on the S5, 1.3 on the D-Lux 4), which the middle of the uncorrected frame shows as well. With the shift taken
  off 0.16 px are left (median of 24 files; 0.65 at most, G9 II and the square S1R II photo, a scale 0.1 % apart).

Preview against export (seven files, one of them turned, one square): 0.03 to 0.07 px, scale within 0.007 %. No border
of the seven exports has repeated lines. The tables that are handed on (256 radii and the file's own) stand for the
file's formulas to within 0.05 px at 60 megapixels.

### Vignetting

Measured on linear half-size develops: the light of tiles of 10 pixels (700 wide) against the JPEG's, one tone
relation for the whole photo and `k` times the file's table (in stops, by the radius on the sensor). k = 1: the camera
makes up for all of it.

- **Sony (0x7032, switch 0x7031): not used.** 2^(v / 2^13 - 1) - 0.5 stops, the reading in use elsewhere. In the 37
  files with the switch on and a table above 0.2 stops the JPEG has no more light at the edge than the sensor's data:
  k = 0.05 (median), 0.03 in the 18 whose tiles scatter by less than 0.03 stops, among them the 50 mm F1.2 (1.04 stops
  in the table, k = -0.01), the 200-600 (0.84, 0.01) and the 70-200 on the A1 II (0.70, 0.01). Either the light has
  been put into the RAW data already, or the camera does not do it; applying the table would make the corners too
  light by up to that much, or twice that.
- **Nikon (tag 6, 116 bytes: switch, then nine rationals from the eighth power down to the constant 1): used, by
  half.** The polynomial is the gain that would make up for everything: a photo at FX and one at DX with the same lens
  and aperture (Z5 II) state the same loss at the same place of the lens (0.385 and 0.371 stops at the DX corner). Its
  shape is what the JPEGs show: the scatter of the tiles falls from 0.075 to 0.029 stops (median of 12 files). In the
  two files with the vignette control off nothing is done (k = 0.01, 0.02). But the cameras' "Normal" does only a part
  of it: k = 0.36 to 0.79, median 0.49, and the file does not say which. `NIKON_SHARE` = 0.5 of the stops is applied.
  In L* against the JPEG, outer ring against the centre:

| Nikon file | centre | outer ring before | outer ring after |
|---|---|---|---|
| Nikon_D780.NEF | -0.2 -> -1.2 | -6.5 | -0.2 |
| Nikon_Z-30.NEF | -0.4 -> -2.1 | -4.2 | +0.6 |
| Nikon_Z-5.NEF | -1.9 -> -1.9 | -0.1 | +0.1 |
| Nikon_Z-6.NEF | -0.3 -> -0.5 | -3.7 | -0.9 |
| Nikon_Z-6_2.NEF | -4.2 -> -4.0 | -3.9 | -0.2 |
| Nikon_Z-7.NEF | -0.2 -> -0.8 | -6.9 | -1.8 |
| Nikon_Z-7_2.NEF | +0.3 -> -0.4 | -3.5 | -0.4 |
| Nikon_Z-8.NEF | -3.2 -> -4.8 | -1.4 | +1.2 |
| Nikon_Z-9.NEF | -0.3 -> -2.9 | -6.5 | +0.1 |
| Nikon_Z-f.NEF | -0.2 -> -1.0 | -3.6 | +1.0 |
| Nikon_Z-fc.nef | +0.1 -> -0.8 | -2.7 | -0.2 |
| Nikon_Z6_3.NEF | -0.4 -> -0.6 | -1.7 | -0.7 |
| Z50.NEF | +0.8 -> -0.7 | -5.9 | -2.1 |
| Z50II-HE.NEF | +1.6 -> -1.3 | -6.5 | +0.7 |
| Z50II-lossless.NEF | +1.6 -> -1.2 | -6.5 | +0.5 |
| Z5II-DX-HE.NEF | +0.8 -> -0.1 | -2.6 | -0.1 |
| Z5II-DX-lossless.NEF | +0.5 -> -0.1 | -2.1 | -0.1 |
| Z5II-lossless.NEF | +1.2 -> -0.4 | -5.2 | +0.4 |
| new_Z6III-HE.NEF | +0.3 -> -0.9 | -1.7 | -0.2 |
| sky_Nikon_Z-50_3647.NEF | +1.1 -> -0.3 | -5.7 | -2.1 |
| sky_Nikon_Z-5_4139.NEF | -2.3 -> -2.3 | +0.1 | +0.5 |

- **Panasonic: nothing found, nothing used.** The JPEGs of 25 files add 0.00 stops (median) at the edge, -0.18 to
  +0.14 where the tiles scatter most.

`vignetting` (the mode) applies Nikon's in any case and gives nothing for Sony and Panasonic.

### Colour fringes

`find_fringes` (measured on the frame, 2.8) is allowed for the three makers, in the modes `embedded` and `always`, for
files that get a correction. Checked with other windows (9 x 13) than the ones it measures in, on LibRaw's frames, 63
files at half size and 31 at full size: it corrects only where its own conditions are met. Displacement against green,
median of all windows, in pixels of the frame:

| frame | corrected | before | after |
| --- | --- | --- | --- |
| half size | D850 (no lens numbers, checked for the sensor), G100D, G9, G9 II, LX100, RX100 III, 6600, 7C II, 7R IV | 0.32 to 0.93 | 0.13 to 0.30 |
| full size | G100D, G9 II, GH7, LX100, RX100 III, RX10 IV, 6600, 6700, 7C II, 7R IV, Z 8, Z 9, D7500, D850 | 0.46 to 1.10 | 0.13 to 0.30 |

On these frames no file got worse, at full size in any of three bands of detail (1.5 to 8, 2.5 to 12, 4 to 16 px); in
four bands of the radius the largest displacement the other way was 0.20 px at half size and 0.16 at full size. As on
the X-T5, a photo can meet the conditions at one size only: the preview and the export then differ in this (never in
the geometry).

**Where in the develop.** For the three makers the step comes before the colour is cleaned (false colour, colour
noise); for a RAF it stays in the lens step, after them, as since 2.8. The independent picture test found why: the
cleaning gives the fine detail of red and blue the place green has, and the whole displacement, taken out after it, came
back on the other side. In 9 of the 11 previews (of 121) that get this correction the coloured edges were stronger than
in 3.0.1; now in none. Colour (a*) that goes with the slope of L* along the radius, 0.7 to 3 px, preview of an LX100:
-0.70 without the step, +1.71 after the cleaning, -0.10 before it.

RAF files have the same effect since 2.8, smaller: on two X-T5 photos the released order is better than no correction,
and the other one would leave 6 to 13 % less colour at the edges; the released previews of an X-S20, X-E5 and X100V have a
little more of it than without the step (1.81 -> 1.99, 0.39 -> 0.72, 1.58 -> 1.65; the other order: 1.52, 0.42, 1.52).
Changing it moves the pixels of RAF files and needs a rule for edited photos: for a later version, the owner decides.

The files' own tables (Sony 0x7035, Nikon tag 7) are not used. Read as 1 + v / 2^21, Sony's agree with what the
half-size frames show (7R IV, red: 0.39 0.79 1.23 1.82 px stated, 0.45 0.81 1.15 1.64 measured), so they could serve
photos with too little detail to measure. At full size the interpolation shows less than they state. Left for later.

### Reading

About 0.5 ms a file (8 to 29 small reads, 1 to 3 kB); never more than 16 kB of a value, no directory below a
directory's own sub-directories, so a loop is not possible. The camera's name decides which numbers are looked for; a
DNG, a JPEG, a Canon or Olympus file gives nothing.

### Unchanged

SHA-256 of the 1200-pixel develop against tag `v3.0.1`: 96 of 96 files of the makers that must
not change (36 RAF, 22 CR3, 13 CR2, 10 ORF, 9 DNG, 3 PEF, 1 FFF, 1 SRW, 1 X3F; four .ORI files are refused by both),
and 111 of 111 files of Sony, Nikon, Panasonic and Leica with the mode `off` (10 of them unpacked by the HE / HQ
helper in both trees). At full size six of six: X-T5, X-T4 (`vignetting`), R50 V, and Z 6, ILCE-6700, GH7 with `off`.

### Tests

`tests/test_lens_makers31.py`: files made tag by tag for six lenses whose drawing the test works out by itself;
switches, modes, `info` and `read` in step; cut, damaged and looping files; files of others; the frame that comes back
as the scene was; no border from outside; both sizes alike. With `TR_RAW_LENS=<folder>[:<folder>]` the last test
develops every ARW, NEF and RW2 there and holds it to 1.3 px of the JPEG (2 px for the two files above).

Run on 2026-12-28 (Linux, two cores): `test_lens_makers31` 21 of 21 with the samples (88 real files compared; 20 and one
skipped without). Of the suites that touch the RAW develop, each by itself: `test_lens_correction25` 26, `test_lateral_ca28`
27, `test_false_colour25` 23, `test_noise_sliders25` 7, `test_raw_clean25` 42, `test_raw_export_speed25` 11,
`test_raw_look25` 34, `test_scene_look28` 55, `test_tone_steps301` 17, `test_raw_denoise25` 31, `test_copy_settings25` 23,
`test_colour_dots28` 13, `test_raw_denoise_preview28` (class by class) pass. `test_raw_open25` (14) and `test_colour_qa28` (3)
have one error each, for a picture that is not in these working trees (`assets/demo_source.jpg`,
`assets/demo_reference.jpg`); the same two fail on `v3.0.1` here.

### Not verified, open

- Settings of Nikon's vignette control other than "Normal" and "Off": the share is 0.5 whatever the setting.
- Sony's vignetting: only that the JPEG adds none.
- The ILCE-7M4 file (an APS-C photo): the middle of LibRaw's frame lies 36 columns and 26 rows beside the
  middle of the camera's picture, and with it the centre the correction works from. This lens needs hardly any correction; with the strongest barrel lens seen here
  the corners would be off by up to 3 px (of 1200), where 8 are corrected.
- Clear Image Zoom and other digital zooms; files of several exposures (pixel shift); tele converters.
- Nikon's coefficient of the first power is 0 in every file seen (it is used as such if a file has one); a constant
  other than 0 makes the block unusable.
- The speed on the owner's machines. Here (two threads) an export of 24 to 26 megapixels takes 8 to 11 s in all.
