# Cameras newer than the decoder (3.0.1)

Owner's order of 2026-12-27; base `v3.0.0` (`5e4ebb8`), branch `fix/3.0.1-new-cameras`. The aim: a RAW of any camera has
reasonable colours, and where that cannot be done the application says so.

RawPy 0.28.0 / LibRaw 0.22.2 stays. Everything here was measured with the PyPI wheel on Linux (`rawpy.libraw_version` =
(0, 22, 2)); a work environment that swaps in another LibRaw through a `.pth` file gives other results.

## What was wrong in 3.0.0

CC0 files of raw.pixls.us, one or more per camera.

| Camera | 3.0.0 | Cause |
|---|---|---|
| X-E5, GFX100RF, Z50 II, Z5 II, OM-3, PowerShot V1, P1100 | wrong colours, not said | LibRaw has no matrix and hands on the sensor's colours |
| S1R II, A7 V, RX1R III | wrong colours, not said | LibRaw takes the matrix of a camera whose name the new one's begins with |
| R6 Mark III, PowerShot V1 | magenta | black level read from the wrong place (0/58/145/113; it is 512) |
| A7 V, A1 II, RX1R III lossless; X-T30 III, X-M5 | black margin at the right and the bottom (green in the A1 II's M and S files) | the frame has lines without data |
| A7 V Compressed and Compressed HQ; Nikon HE and HE* (Z5 II, Z50 II, Z6 III, Z8, Z9, Zf) | "incomplete, damaged"; the camera's JPEG was not shown for some | LibRaw 0.22.2 cannot unpack them |
| **S1, S1H, S1R, S5, G9, LX3, FZ28, FX150 (all 26 files of them in the list), Leica D-LUX 4** | **"incomplete, damaged", although LibRaw opens them** | `_check_whole` read an RW2 as a TIFF: it writes -1 where a TIFF has the place of its data |
| **Canon CR3 taken with HDR PQ on (EOS R8 in the list)** | **did not open, and had no thumbnail** | its previews are HEVC; RawPy answers that with NotImplementedError, which nothing expected |

The last two lines were not in the order. The RW2 one was found by running 3.0.0 over 129 files of cameras LibRaw knows; its extent by giving its check the headers of all 402 RW2 files in the
raw.pixls.us list and of one file per camera of the other makers (748 read; one more refused, the Leica D-LUX 4, which writes
the same kind of file; it opens now).

## What is done

`tone_relay/cameras.py` (`CameraRaw`), data in `tone_relay/assets/cameras.json`, written by `scripts/make_camera_data.py`.

- **A camera LibRaw knows is left alone**, every pixel. Exceptions, all listed in the data file: X-M5 (its margin of 12
  columns goes); OM-1 Mark II and the FZ80 family, for which a newer matrix exists.
- **Colours**, in this order: the camera's own matrix; another name of the same camera (`borrow`); the mean of the maker's
  recent cameras; the mean of all makers. Never by the beginning of the name.
- **Black level**: LibRaw's, unless it lies far below everything in the picture; then the median of the sensor's masked border,
  else the data file's.
- **Picture area**: for the Sony cameras the later LibRaw's numbers. They leave out the empty lines and, beside them, 4 to 36 columns that the camera fills
  with repeated values (level streaks at the right edge at 100 %, on the A1 II's lossy files too). For any other camera lines at the right and the bottom are
  cut only where every sample is zero while the black level is 16 or more, and never inside the picture the maker states in the file.
- **Was an unknown camera's file unpacked rightly?** The picture is compared with the camera's JPEG (`cameras.agreement`).
- **Sony Compressed / Compressed HQ and Nikon HE / HE*** are unpacked by a program of their own (docs/studio/DECODER-3.0.1.md); LibRaw 0.22.2 stays as it is.
- **A file that cannot be unpacked** shows the camera's JPEG with the reason (`failures.undecodable`, `UnsupportedRaw`), no
  window to click away.
- **Edits made with 3.0.0**: masks, strokes, repairs, lights and crop are taken to the frame without its margin, and a stored
  colour temperature to the number that looks the same under the new matrix (`tone_relay/frame_change.py`).

### Where the matrices are from

Adobe DNG Converter's, as printed in LibRaw's development version (commit `a8f6488f4403ea3bd8d7ec6b16e904b2e82b89b3`) and, for five
cameras it does not have, in rawspeed's `data/cameras.xml` (develop branch, 2026-12-27, SHA-256
`1625f605b51b673e15592a3279ff506750cef69c0c2e1ebbf573a63b1779f583`): X-T6, OM System PEN, DC-L10, DC-ZS300, DSC-RX10M5.
Where both have a camera, the numbers are the same (15 of 15).

The owner asked on 2026-12-27 12:05 that every camera a newer matrix was found for gets it. So R50 V, S1 II, A1 II, OM-5 II, OM-1 II and
the FZ80 family change a little, although their pictures were right: 0.1 to 0.9 (mean ΔE of the picture).

`level` in the data file: `verified` (developed from a file of the camera and compared with its JPEG), `usable` (the published matrix,
no file seen: X-T6, C50, ZR, A7R VI, PEN, L10, ZS300, RX10 V, X2D II), `borrowed`. The last two are said under
編輯 › 細節.

**X-T6**: no file of one was available. Its matrix is 3.3 from the X-T5's (mean ΔE2000 over 18 ColorChecker colours). Whether its phase
detection sites leave a pattern can only be seen in a real RAF, at 100 %. Do not write that it is supported until then.

## Measured

Mean distance in a and b (Lab) between the preview and the camera's JPEG, both at 96 x 64. It contains the camera's own picture style: a
camera that was always right has 3 to 7.

| File | 3.0.0 | 3.0.1 |
|---|---|---|
| R6 Mark III CRAW / RAW / crop | 31.2 / 31.3 / 26.5 | 3.7 / 3.8 / 3.6 |
| Z5 II / Z5 II DX | 21.6 / 15.7 | 11.4 / 7.9 |
| PowerShot V1 | 12.9 | 6.0 |
| OM-3 | 8.5 | 6.1 |
| GFX100RF | 8.2 | 3.8 |
| RX1R III | 7.6 | 3.7 |
| S1R II | 6.3 | 3.6 |
| P1100 (mean of Nikon) | 6.1 | 1.8 |
| X-E5 lossless / lossy | 4.6 / 4.6 | 2.5 / 2.5 |
| A7 V lossless | 4.4 | 2.9 |
| Z50 II | 3.6 | 2.7 |
| X-T30 III | 3.7 | 3.4 |
| S1 IIE | 3.9 | 3.9 |
| A1 II lossless / M / S | 1.6 / 6.2 / 13.4 | 0.8 / 0.6 / 0.7 |
| R50 V, S1 II, OM-5 II, OM-1 II, FZ83 (renewed matrix) | 5.7, 5.7, 7.5, 4.0, 4.1 | 6.0, 5.7, 7.7, 3.8, 4.5 |

- **Unchanged cameras** (`89de681`, before the correction of the white dots below): previews of 115 of 116 files of known cameras are byte-identical to 3.0.0
  (the 116th is the X-M5). Full size, byte-identical: X-T5, 70D, a7R V, X-T50, Z50 (Legacy), X-T5 and 70D (FP32). With that correction the photos in its table
  change too, the X-T50's among them; X-T5, 70D, a7R V and Z50 are still 3.0.0's bytes.
- **Our matrix step against LibRaw's own**, on cameras it knows: at most 1 of 65535 apart (70D, a7R V, Z50); X-T5 0.06 % of the values more than 2 apart (the
  interpolation chooses directions with the matrix).
- **Preview against full size**, new cameras: mean ΔE 0.1 to 1.0, as for the X-T5 (0.5).
- **Unknown cameras**, by renaming the model inside known files (12 files): each gets the maker's mean and says so; distance to the JPEG within 0.9 of the
  camera's own matrix, or nearer.
- **Maker's mean**, against each new camera's own matrix (18 colours, ΔE2000): median 1.3; no matrix at all 8.0. Outliers: PowerShot V1 9.4,
  Q3 4.2 (a DNG, which brings its own), A7R VI 3.7, R50 V 2.7.

- **Hosted**, run [52067860621](https://github.com/BC8051/Huewright-Studio/actions/runs/52067860621) at `7f40f5c`: the whole suite without a skipped test, and ten of
  these files, on ubuntu-24.04, windows-2022, macos-15 (Apple silicon) and macos-15-intel. All passed; the Intel job in its second attempt (a download of
  its build tools had broken off in the first).

### The unpacking check

The order asked for one correlation over the whole picture with a limit of 0.65. That limit was set on 13 files. On 152 rightly unpacked files six stay below it (0.45 to
0.61: a 16-50 mm at its wide end, an LX100 ...), because the camera straightens its JPEG and the RAW is not: these photos would have been refused. The two
are now compared tile by tile (32 of 192 pixels), each tile looked for up to 10 pixels around its place, and the median counts.

| | lowest or highest agreement |
|---|---|
| 152 rightly unpacked files | 0.94 and more |
| wrong row length (1, 2, 6, 37, -500 samples), 12 files each | 0.62 at most |
| bytes swapped, half the width, shifted blocks, lower half noise | 0.75 at most |
| sites shuffled | 0.26 at most |

Limit 0.80. A JPEG without detail, or none, is "cannot be told": the photo is shown. The check runs only for a camera that neither LibRaw nor the data file knows, and
never for a DNG (its preview may be an edited one).

## Reproduce

```
python scripts/fetch_new_cameras.py <folder>          # by SHA-256, about 1.3 GB, outside the repository
TR_RAW_NEW=<folder> python -m unittest test_new_cameras301 test_camera_window301 test_frame_change301   # from tests/
python scripts/make_camera_data.py --decoder LibRaw-0.22.2 --later LibRaw-a8f6488f... --rawspeed cameras.xml --names repo.json
```

## Adding a camera

Edit the lists at the top of `scripts/make_camera_data.py`, raise `VERSION` there (kept thumbnails are named by it), run it, develop a file of the camera and
compare it with its JPEG. The format has a version (`format`) so that the file can later come through the update centre; 3.0.1 reads only the one it ships.

## Limits

- The matrices are Adobe's single calibration, not a profile; Lightroom's look is not reproduced.
- The number of a colour temperature is worked out from the matrix. It changes for cameras that get another one (A7 V as shot 6300 K, now 8350 K); the picture does
  not.
- Native F has a LibRaw of its own without this data and refuses these cameras; the photo is then shown with FP32, and an export asks for FP32 or Legacy.
- X-H2S and X-S20 have one empty row at the bottom. They were right to the eye and stay as they are.
- A stored colour temperature looks the same to about 3 % of a gain between 4500 and 5600 K (7 cameras measured), and up to 12 % off at 2500 K (S1R II, R6 Mark III):
  one number cannot meet both channels. For a camera without a matrix 3.0.0 could not apply the number at all (OM-3 ...); it takes effect now.
- The size of a light, shaft or ray in an old edit goes by the long side: about 2 % smaller on an A7 V file, 10 % on its lossless APS-C files. Its place is right.
- A Canon HDR PQ file has no preview LibRaw reads: Legacy cannot match its brightness to the camera's, and the grid develops it for its thumbnail.
- A colour match (追色) made on a photo with the wrong colours was fitted to those; match it again.

## White dots in an even sky (Legacy, look 'standard')

3.0.0 has them too. Owner, 2026-12-27 16:01: a correction aimed at the photos that have the problem, everything else stays as it is.

**Cause.** The curve is fitted twice. The first fit matches 15 luminance quantiles of the frame, averaged to 416 pixels, to the camera's JPEG; look
'camera' and FP32 have that one only. `_refit` then fits the curve's values again to the frame's pixels. An even sky lies on several quantiles at nearly the
same scene luminance, and the spread of its pixels is noise: the second fit could put a plateau and a jump there. Z5 II (`Z5II-DX-lossless.NEF`): from display
0.478 to 0.771 within 2.4 % of scene luminance, slope 20, where the first fit goes from 0.470 to 0.510. `_shoulder` carried the slope on to white. The steps did not
follow the JPEG either: they made the brightest 1 % 3 to 6 L* lighter than it.

**What is done** (`raw_develop._calm_steps`, between `_refit` and `_shoulder`). A slope is d log(display) / d log(scene); 1 is a plain gain. There is something to
correct between two knots of the curve where all three hold, and the correction grows from none to whole within each range:

| Between two knots | from | whole at |
|---|---|---|
| slope the second fit adds to the first | 0.75 | 1.25 |
| part of the frame that is even there: cells of the 416-pixel analysis image that differ by less than 5 % from their eight neighbours | 0.4 % | 1 % |
| what this adds to the grain of such a cell: added slope x its noise, in L* | 0.10 | 0.20 |

Then the knots of every interval that an even area lies on go back to the first fit, itself held to a slope of 3. The other knots keep the second fit.
Where less than half of the correction is due and it would move 99.5 % of the frame by less than 0.3 L*, it is not made: nobody could see it, and right photos keep every pixel.
In these and in all other photos the very same arrays are handed on. No setting, no list of cameras; `TONERELAY_TONE_STEPS=0` turns it off for a comparison. It takes 2 ms
(11 at most).

Why this form:

- The first fit is what the dots are measured against (look 'camera' has none), and preview and export have it in common: median 0.06 L* apart over 204 files, 1.2 at
  most. The second fits of the two are up to 4.9 L* apart.
- The steepness alone does not decide: GFX100S has a slope of 5.4 in dark trees and nothing to see, FZ1000 one of 2.9 and white dots.
- The noise is read from the analysis image, because a cell holds the same part of the sensor in the preview and in the export (e.g. 0.23 / 0.23 %, 1.10 / 1.09 %).
- The ranges are wide so that preview and export are corrected alike. Limits just around the least visible file (0.20 to 0.21 L*) left more photos alone, but
  5 % more or less noise then moved the export of the NX1 by 4.2 L*; now 99.5 % of the cells of any file move by less than 0.4 L* at either size, whichever of the three
  values is 5 % larger or smaller.
- Tried and dropped: limiting the slope itself (the jump moved into the plateau beside it); smoothing the analysis image first (drew in textures, found nothing
  new); going back knot by knot (preview and export apart again, M50 2.7 instead of 0.5 L*).

### Measured

On 206 CC0 files (125 of known cameras, 42 of new ones, 39 more with skies, raw.pixls.us); 204 of them have a fitted curve. Dots and grain were judged by eye at 100 %
by two agents independently, by one of them blind (names and order hidden).

| | before | now |
|---|---|---|
| preview against export, 204 files, cells of the analysis image: mean / 99.5 % | 0.17 / 0.79 L* | 0.15 / 0.69 L* |
| the worst of them that is corrected: G80 / X-E4 / D850 / GFX-50S / M50 | 4.6 / 3.8 / 3.9 / 2.2 / 2.2 | 0.1 / 2.3 / 1.5 / 1.0 / 0.5 |
| largest growth of any file | | 0.18 L* (ILCE-7CM2, 0.44 to 0.62; X-T10, 0.76 to 0.94; EOS T7i, 0.37 to 0.54) |
| distance to the JPEG by quantiles, mean of the changed files: preview / export | 1.09 / 1.17 L* | 0.63 / 0.71 L* |
| cells of 16 x 24 more than 1 L* further from / nearer to the JPEG, changed previews | | 126 / 486 |

Margin: of the files with dots to be seen, the least have 1.06 % of the frame (X-H2S) and 0.21 L* (NX1 export), where the correction is whole from 1 % and 0.20. The smallest
added slope is 1.13 (HX99 preview; its export 1.32), just short of the whole.

The 37 files of the 206 that change (33 previews, 36 exports), in L* over the cells of the analysis image. All others keep every pixel, 70D-full.CR2 among them:

| File | dots seen before | part of the correction, preview / export | change of the preview, mean / 99.5 % | of the export | preview-export, 99.5 %, before and now |
|---|---|---|---|---|---|
| Sony_DSC-RX100M7A.ARW | yes | 1.00 / 1.00 | 1.91 / 6.5 | 2.34 / 8.2 | 1.7, 0.5 |
| Z5II-DX-HE.NEF | yes | 1.00 / 1.00 | 0.39 / 6.3 | 0.38 / 5.1 | 1.1, 0.5 |
| Samsung_NX1.srw | yes | 1.00 / 1.00 | 0.63 / 6.2 | 0.48 / 4.4 | 1.7, 1.2 |
| Z5II-lossless.NEF | yes | 1.00 / 1.00 | 0.41 / 4.8 | 0.47 / 5.7 | 0.9, 0.5 |
| Sony_ILCE-7.arw | yes | 1.00 / 1.00 | 0.28 / 4.6 | 0.38 / 5.3 | 1.0, 1.0 |
| Canon_EOS-700D_1474.CR2 | yes | 1.00 / 1.00 | 0.48 / 4.4 | 0.54 / 4.2 | 0.5, 0.5 |
| Sony_ZV-E10M2.ARW | yes | 1.00 / 1.00 | 0.57 / 4.1 | 0.75 / 4.1 | 0.7, 0.1 |
| Canon_EOS-M50.CR3 | yes | 1.00 / 1.00 | 0.54 / 3.8 | 0.73 / 5.4 | 2.2, 0.5 |
| X-T50.RAF | yes | 1.00 / 1.00 | 0.45 / 3.6 | 0.41 / 3.4 | 0.8, 0.8 |
| Fujifilm_X-Pro3.RAF | yes | 1.00 / 1.00 | 0.31 / 3.4 | 0.32 / 2.7 | 0.7, 0.2 |
| Panasonic_DC-S5.RW2 | yes | 1.00 / 1.00 | 0.14 / 3.1 | 0.16 / 3.5 | 0.4, 0.3 |
| Pentax_K-70_1141.PEF | yes | 1.00 / 1.00 | 0.35 / 3.0 | 0.59 / 3.9 | 1.1, 0.0 |
| Canon_EOS-7D.CR2 | yes | 1.00 / 1.00 | 0.12 / 2.8 | 0.12 / 2.8 | 0.0, 0.0 |
| Z5II-DX-lossless.NEF | yes | 1.00 / 1.00 | 0.23 / 2.7 | 0.28 / 2.8 | 0.3, 0.3 |
| Panasonic_DC-GX9.RW2 | yes | 1.00 / 1.00 | 0.16 / 2.6 | 0.24 / 2.9 | 0.5, 0.3 |
| Sony_ILCE-6100_3837.ARW | yes | 1.00 / 1.00 | 0.21 / 2.5 | 0.23 / 2.7 | 0.3, 0.2 |
| Panasonic_DMC-TZ100_1451.rw2 | yes | 1.00 / 1.00 | 0.24 / 2.5 | 0.37 / 2.8 | 0.9, 0.3 |
| GFX100RF.RAF | slight | 1.00 / 1.00 | 0.59 / 2.4 | 0.58 / 2.4 | 1.3, 1.3 |
| Nikon_D850.NEF | in the export only | 0.63 / 1.00 | 0.13 / 2.3 | 0.42 / 7.7 | 3.9, 1.5 |
| Panasonic_DMC-G80.RW2 | yes | 1.00 / 1.00 | 0.62 / 2.3 | 1.00 / 6.0 | 4.6, 0.1 |
| Olympus_E-M1MarkIII.ORF | slight | 0.92 / 1.00 | 0.35 / 2.2 | 0.42 / 2.8 | 0.5, 0.4 |
| Canon_PowerShot-G7-X-Mark-II_1682.CR2 | yes | 1.00 / 1.00 | 0.46 / 2.1 | 0.77 / 3.7 | 1.6, 0.8 |
| Fujifilm_X-H2S.raf | yes | 1.00 / 1.00 | 0.09 / 2.0 | 0.08 / 1.9 | 0.4, 0.4 |
| Canon_EOS-7D-Mark-II_1064.cr2 | yes | 1.00 / 1.00 | 0.15 / 1.8 | 0.17 / 2.1 | 0.3, 0.2 |
| Fujifilm_GFX-50S.RAF | no | 1.00 / 0.48 | 0.33 / 1.7 | 0.22 / 0.8 | 2.2, 1.0 |
| Nikon_D90_1325.NEF | yes | 1.00 / 1.00 | 0.24 / 1.1 | 0.27 / 1.1 | 0.3, 0.3 |
| Sony_DSC-HX99_2886.ARW | yes | 0.77 / 1.00 | 0.08 / 1.0 | 0.17 / 1.6 | 0.5, 0.5 |
| Panasonic_DMC-FZ1000_1255.RW2 | yes | 1.00 / 1.00 | 0.11 / 0.5 | 0.13 / 0.5 | 0.4, 0.4 |
| Fujifilm_X-E4.RAF | no | 0.13 / 0.95 | 0.04 / 0.3 | 0.29 / 1.2 | 3.8, 2.3 |
| Nikon_Z-6.NEF | no | 0.64 / 0.59 | 0.21 / 1.0 | 0.20 / 1.0 | 0.4, 0.4 |
| Canon_EOS-REBEL-T7i.CR2 | no | 0.00 / 0.65 | 0.00 / 0.0 | 0.12 / 0.9 | 0.4, 0.5 |
| Sony_ILCE-7CM2.ARW | no | 0.34 / 0.52 | 0.15 / 1.1 | 0.24 / 1.7 | 0.4, 0.6 |
| Pentax_KP.PEF | no | 0.00 / 0.59 | 0.00 / 0.0 | 0.02 / 0.2 | 1.2, 1.2 |
| Fujifilm_X-T3.RAF | no | 0.27 / 0.14 | 0.14 / 0.8 | 0.07 / 0.4 | 0.3, 0.3 |
| Fujifilm_X-S20.RAF | no | 0.14 / 0.00 | 0.17 / 0.9 | 0.00 / 0.0 | 0.8, 0.9 |
| Fujifilm_X-T10_1192.RAF | no | 0.00 / 0.22 | 0.00 / 0.0 | 0.10 / 0.4 | 0.8, 0.9 |
| Nikon_Z-7_2.NEF | slight, export | 0.00 / 0.16 | 0.00 / 0.0 | 0.08 / 0.9 | 3.7, 2.9 |

### Limits

- A sky so noisy that its cells differ by 5 % and more is not taken for an even area: from about 10 % noise per pixel in the preview, 20 % in the export (made-up
  skies; with an ordinary JPEG the second fit then adds 0.2 to 0.3 of slope only). `Canon_EOS-R50.CR3` is the one real case: its sky is as grainy in look 'camera'. In
  such skies the shoulder of the look makes the brightest grains lighter than look 'camera' does, as before.
- Textures can pass for noise (bricks of the GFX100RF, plaster of the Z 6, corrugated wall of the GFX 50S): they change by up to 2.4 L* without having had dots.
- Tones just above an even area move with it, in places away from the JPEG: the lamp and ceiling of the ZV-E10M2 by 2.3 L* (26 cells of 384 are more than 1 L* further off, 39
  nearer), lit stone of the RX100M7A by 4.0 (17 and 91). Look 'camera' has the same tones there.
- X100V (a dark corner), HX99 (its preview gets 0.77 of the correction): faint grain stays.
- In five files only one of the two is changed: the exports of the EOS T7i and Z 7II (0.9 L*), X-T10 (0.4) and KP (0.2), the preview of the X-S20 (0.9). At 100 % the Z 7II's grey had a
  little more grain than in look 'camera' and gets 0.16 of the correction; in the T7i a trace in the dark, in the others nothing.
- Apart from the photos corrected, preview and export still differ where their second fits do (GFX100S 3.1 L*, EOS M6 Mark II 2.9, S9 2.7): not touched here.
- FP32 is left alone. It has no second fit and no shoulder. In the sky of `Z5II-DX-lossless.NEF` its frame has the noise of Legacy's (0.73 and 0.72 %) and it shows the grain of look
  'camera' (0.40 and 0.41 L*): what is seen there is the photo's own noise.

### The independent check of the white dots

By a second agent, from finished pictures of the same 206 files (preview and full size) at `dcd4961`, without its limits. By eye 30 files have dots or white patches
that are plainly to be seen; 25 are corrected. The five others have them in texture, which the rule leaves alone: D7200 (wallpaper), E-M10 III (concrete), D600
(canvas), RX100M5A (stone), LX100M2 (a dark beam). R50's very noisy sky keeps its specks. Ten photos change without having had dots: dE2000 0.03 to 0.29 on average.
No band, edge or lost cloud was seen. Two are a little further from their JPEG in the worst cells (ZV-E10M2 3.4 to 4.2 L*, G80 3.8 to 4.5). Not tested: a real
exposure series, other noise and sharpening settings.

## Rollback

Revert the merge. Records written by 3.0.1 carry `frame: 1`, which 3.0.0 ignores: masks on the cameras with a margin would then lie off by up to 14 %.
