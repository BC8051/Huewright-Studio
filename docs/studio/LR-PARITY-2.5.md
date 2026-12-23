# Studio 2.5: closing the gap to Lightroom's default result (export sheet, speed, look)

Owner, 2026-12-23 10:00 (Taipei), on the Apple-silicon package of run 51198382025 and a night photo
(X-T5, ISO 1250) next to Lightroom: the colour is still weaker and there is less detail, even with noise
reduction off on both; export takes 5 to 6 seconds a photo against about 3; the export dialog should be like
Lightroom's export sheet, with the classic one kept and the user choosing; the develop is still slow.

Branch `feature/lr-parity-2.5`, from `feature/raw-colour-noise-2.5` @ `86b0d4d`. The owner's photos stay
private (work environment and the private project only); this file holds methods and numbers.

## 1. What differs from Lightroom (measured)

His Lightroom settings, read from the exports' own metadata: profile Adobe Color, sharpening 40 / radius 1.0 /
detail 25, no lens profile, no adjustments. Ours: the defaults of `54ac46e`. CIELAB of the finished pictures,
blocks of the frame; "camera" is the JPEG the camera stored in the RAW.

| | ours | Lightroom | camera JPEG |
|---|---|---|---|
| shadows, night photo (camera L 5.3 / 8.6 / 12.1) | 5.3 / 7.9 / 11.7 | 2.6 / 4.7 / 8.2 | - |
| shadows, eight daylight photos (camera L 5.4 / 8.4 / 12.4) | 5.6 / 8.5 / 12.8 | 3.5 / 6.1 / 11.2 | - |
| highlights, eight photos (camera L 75 / 84 / 93) | 70.9 / 80.4 / 89.9 | 73.6 / 84.4 / 92.3 | - |
| brightest 0.1 % of the night photo | L 69 | L 82 | L 75 |
| chroma where Lightroom's is above 8 (Lightroom = 1) | 0.72 to 0.95, night photo 0.73 | 1 | 1.07 to 1.11 in five photos, 0.85 in the night photo |
| fine contrast, luminance bands of 0.7 / 1.4 / 2.8 / 5.6 / 11 px (ours = 1) | 1 | 1.36 / 1.35 / 1.22 / 1.15 / 1.12 (medians of eight) | - |

- Tone. Ours follows the camera JPEG by design (`raw_develop._tone_curve` matches luminance quantiles), so its
  shadows are the camera's; Lightroom's are deeper by about 2 L between L 3 and 10 (the photos agree: quartile
  range 0.1 to 0.9). Lifted shadows also show their noise. Our highlights are 3 to 4 L below both the camera and
  Lightroom, and in a low-key photo the brightest tones fall far short: above the last matched quantile (0.997)
  the curve runs straight to white.
- Saturation. The tone curve is applied to luminance only, the colour ratios are kept; the camera and Adobe
  give the curve's contrast to colour as well. On the ColorChecker files (private check, 2026-12-22) ours was
  0.79 (X-T5) and 0.88 (a7R V) of the reference chroma, Lightroom 0.99 to 1.06.
- Detail. Lightroom sharpens by default (40); our develop does not sharpen at all (only the export can, and its
  default is off). The coarse bands' 1.12 to 1.15 is the tone difference; the rest, about 1.2 at one to two
  pixels, is the sharpening.

## 2. Export sheet (done)

`tone_relay/export_simple.py`, `SimpleExportDialog`: the photo on the left, one column on the right (type,
size, quality, watermark, metadata, file name, output sharpening, folder), one output type at a time, files
named after the photo (`DSCF0278.jpg`; a taken name gets `_02`, nothing is ever written over). It leaves the
same `Formats` as the classic `desktop.ExportDialog`, which stays for several formats at once, the editable and
linear DNG, `.cube`, the per-format encoder settings and the converter set-up. Each dialog has a button for the
other; the choice is stored (`export/interface`, default `simple`) and `MainWindow._ask_export` shows it for
one photo and for a batch.

- `Formats.plain_names`, `exports.output_tail` / `output_tails`: a rendered file is `<stem>.jpg` instead of
  `<stem>_Rendered.jpg`; the RAW-preserving DNG, its profile and the editable DNG keep their endings.
  `batch._claim_stem` checks the endings in use.
- Quality 90 and up writes full colour resolution (4:4:4), below that 4:2:0. Photos at a time: the stored
  number if the classic dialog set one, else a third of the processors, at most three, and no more than the
  free memory holds at 3 GB a photo (`automatic_workers`).
- The watermark's settings are the classic dialog's (one stored set), edited in a window of their own.
- Not in the sheet: a file-size estimate (it would have to be guessed from the preview), other colour spaces
  (the export pipeline writes sRGB only).

## 3. Export of the photo on screen no longer develops it twice (done)

`exports.export_photo(..., developed=)` and `batch.export_groups(..., developed=)`: `MainWindow._export`
hands over the full-size frame the zoomed view uses (`FullFrame`, developed already or by the warm-up at that
moment; the export waits for the same frame instead of starting a second develop). The frame is passed as a
read-only view. In this work environment the develop is 24.3 s of a 25 s JPEG export of the night photo; the
rest (colour, 8-bit conversion, JPEG) is 0.6 s. A batch still develops every photo.

Timing lines in the session log (`_perf`): `export of one photo: ...` with its stages, and
`batch export: N photo(s) in ... s`.

## Tests

`tests/test_export_simple25.py` (13; its source picture is written by the test): plain and usual names, a
taken name numbered and never written over, batch claims, the worker rule; `export_photo` with a developed
frame (no second develop, the frame untouched and still writable, the same pixels as developing there) and
with a frame that fails; the window: the simple sheet by default, each dialog's way to the other and the
stored choice, defaults and what the settings come to (JPEG 95 with 4:4:4, TIFF, custom size, suffix, output
sharpening, the choices kept), a missing folder and an empty watermark, one photo exported under its own name
twice, the zoom frame used, a batch of two.
`tests/test_lens_panel.py`: its export test now selects the classic dialog it patches.

## Not verified

M4 and Windows hardware; the look of the sheet on a real display (seen here only as an offscreen rendering);
the export times on the owner's machine.
