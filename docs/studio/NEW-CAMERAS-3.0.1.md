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

- **Unchanged cameras**: previews of 115 of 116 files of known cameras are byte-identical to 3.0.0 (the 116th is the X-M5). Full size, byte-identical:
  X-T5, 70D, a7R V, X-T50, Z50 (Legacy), X-T5 and 70D (FP32).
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

## Found, and left as it is: white speckles in an even sky

The 'standard' look with Legacy fits its curve to the camera's JPEG by quantiles. Where a large, even area (a sky) lies on several of them, the curve can get
a step so steep that noise becomes white dots (`Z5II-DX-lossless.NEF`; FP32 far less, the look "3.0 之前" not at all). Steepest step against a plain gain, 167
sample files: more than 10 times in six (Z5 II ×3, ILCE-7, DSC-RX100M7A, DMC-G80), about 5 times at most in the other 161. 3.0.0 has it too.
A limit on the slope would change photos of cameras whose pixels may not change in 3.0.1: the owner has been asked (2026-12-27 14:30).

## Rollback

Revert the merge. Records written by 3.0.1 carry `frame: 1`, which 3.0.0 ignores: masks on the cameras with a margin would then lie off by up to 14 %.
