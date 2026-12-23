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

## 4. The 'standard' look (done; the default, owner 2026-12-23 10:36)

Asked: "the default output will change (deeper shadows, brighter highlights, more saturated, sharpened by
default), also for photos already edited; I would make it the new default and keep a switch back to the present
look. May I?" Owner: "可以".

`RawOptions.look`: `'standard'` (default) or `'camera'` (the rendering up to 2.5.0-dev.1). 細節 › 顯影風格. A saved
edit without the field gets the default; `develop_camera_raw`'s own default stays `'camera'`.

Both looks take the camera's embedded JPEG as the tone reference. What 'standard' does differently
(`tone_relay/raw_develop.py`):

- **The curve is fitted to what it gives pixel by pixel** (`_refit`). The first fit matches luminance quantiles of
  the frame averaged to 416 px against the JPEG's; applied to single pixels, a concave curve gives less than
  applied to their average, so the former look came out 2 to 13 % darker than the camera JPEG in the upper half
  of the tones (display-linear luminance; more with noise or texture). The curve is piecewise linear, so the
  average of a toned cell is linear in the curve's values: one least-squares problem over about three million
  sampled pixels (relative error, every quantile span the same weight, held near the first fit, monotonic).
- **A shoulder** (`_shoulder`) above the last fitted quantile (0.997): the curve keeps its slope there and bends
  to white, never below the straight line the former look draws.
- **A toe** (`TOE`): display-linear values below 0.032 are pulled down, to 0.65 of themselves below 0.004.
- **Colour follows the curve only in part** (`_look_tables`). The former look keeps colour ratios, so a tone the
  curve darkens loses chroma with its lightness. Now the colour around a pixel's luminance is scaled by
  `SATURATION * (gain / gain at mid grey) ** (follow - 1)`, follow 0.5 below mid grey and 0.9 above, within 0.8
  to 1.6, rolled off to 1 below display-linear 0.03 (noise lives there). A hue-preserving curve on the three
  channels was tried first and dropped: it took chroma from high-key photos (0.90 to 0.74).
- The stripe works plane by plane with tables by scene luminance and a table for the display encode
  (`_standard_stripe`).

Measured with the final constants, CIELAB blocks of the finished frames against the owner's Lightroom exports
(nine photos, private) and the ColorChecker files (private check):

| | former look | standard |
|---|---|---|
| ΔE00 to Lightroom, median of nine | 3.22 | 2.67 (lower in seven; two high-key photos 3.33 to 3.47 and 3.81 to 4.18) |
| chroma over Lightroom's | 0.84 (0.70 to 0.95) | 0.95 (0.83 to 1.08) |
| shadows (Lightroom L 1.5 to 12), median difference | +1.70 L | -0.02 L |
| highlights (Lightroom L above 75) | -1.86 L | -1.14 L |
| brightest 0.1 % of the night photo | -13 L | +4 L |
| ColorChecker chroma over the reference: X-T5 / a7R V daylight | 0.78 / 0.88 | 0.93 / 1.03 |
| the same under tungsten | 0.73 / 0.86 | 0.89 / 1.07 |
| ColorChecker ΔE00: X-T5 / a7R V daylight, X-T5 / a7R V tungsten | 4.5 / 3.0, 7.1 / 6.2 | 5.1 / 2.9, 7.1 / 7.5 |

The preview (half-size develop) and the full-size develop of three photos agree: luminance percentiles within
0.5 L, the mean within 0.1 L, mean chroma within 1.3 %. Sampling: with the cells shifted by one, the fitted
knots move by 0.7 L at most in nine photos of ten and by 1.4 L at the top knot of one.

Consequences elsewhere:

- Photos already edited render with the new look until 顯影風格 is set back (owner's decision).
- A stored same-scene colour match was fitted to the former look. `same_scene.decode_digest` leaves the look out
  only while it is `'camera'`: under the standard look such a match reports 'decode-changed' (RAW 或負片設定已
  改變，同場景追色已停用。請重新分析。) and holds again when the photo is set back to the former look.
- FP32 and Native F develops are not changed.

## 5. Capture sharpening (done; default 40)

`RawOptions.sharpen` (0 to 1.5, default 0.4), 細節 › 銳利化 (0 to 150). An unsharp mask of the finished
luminance, radius 1.25 px (0.75 on the half-size preview frame), the same amount added to the three channels,
limited to 12 % of the range. Detail within the frame's own noise is left alone: the floor is the lowest tenth
of the root-mean-square detail of 16 x 16 tiles (`_detail_noise`), and the detail is reduced by it before the
gain (soft threshold). Striped over threads with the neighbours' rows set aside first, so no copy of the frame.

Fine contrast of Lightroom's export over ours (its default: 40, radius 1.0, detail 25) on three full-size
photos, bands of 0.7 / 1.4 / 2.8 / 5.6 / 11 px:

| 銳利化 | photo 1 | photo 2 | photo 3 |
|---|---|---|---|
| 0 | 1.30 / 1.26 / 1.14 / 1.07 / 1.04 | 1.37 / 1.32 / 1.19 / 1.11 / 1.08 | 1.07 / 1.07 / 1.01 / 0.97 / 0.96 |
| 40 | 1.04 / 1.08 / 1.06 / 1.05 / 1.04 | 1.07 / 1.12 / 1.10 / 1.08 / 1.08 | 0.85 / 0.91 / 0.94 / 0.95 / 0.95 |
| 70 | 0.91 / 0.98 / 1.01 / 1.03 / 1.04 | 0.92 / 0.99 / 1.04 / 1.06 / 1.07 | 0.73 / 0.81 / 0.89 / 0.93 / 0.95 |
| 100 | 0.81 / 0.90 / 0.97 / 1.02 / 1.03 | 0.81 / 0.90 / 0.99 / 1.05 / 1.07 | 0.65 / 0.74 / 0.85 / 0.92 / 0.95 |

At 40 the three average 0.99 / 1.04 / 1.03 (1.25 / 1.22 / 1.11 unsharpened); photo 3 is already above
Lightroom there. The export's own output sharpening is separate and still off by default.

## 6. Develop speed (in part)

The owner's M4 log (package of run 51198382025, 10 cores, one-pass X-Trans): the full-size develop of a 40 MP
RAF took 4.98 and 4.75 s; nothing in that package says where. Now every Legacy camera-RAW develop writes one
line to the session log, `full-size develop WxH: total; unpack ..., hot pixels ..., LibRaw ..., false colour ...,
noise ..., tone fit ..., tone ..., sharpen ..., outside the develop ...; N threads, X-Trans passes P` (and `preview develop`
likewise): `raw_develop.stage_times()`, `note_time()`, `desktop._perf_develop`.

Changed, with the times of this work environment (2 cores; a 40 MP X-T5 file, one-pass mode):

| | before | now |
|---|---|---|
| tone fit of an upright frame (OpenCV copied the turned view whole before resizing it) | 1.23 s | 0.35 s with the refit (standard); the former look keeps its way and its pixels |
| tone step, full size | 2.9 s (former look, as it is) | 1.0 to 1.1 s (standard: planes and tables) |
| sharpening, full size | 1.8 to 2.3 s as first written (OpenCV's 16-bit subtract into float, a copy of the frame) | 0.5 to 0.6 s |
| noise step alone on a saved full-size frame | 4.7 s | 3.9 to 4.4 s (the two colour planes transformed one at a time; pixels differ by 1 of 65535 in 0.003 % of values) |
| threads of the noise, tone and sharpening steps | 4 at most | all but two of the cores, 8 at most (`raw_clean.workers`) |

Whole develops here: full size 18.4 to 19.9 s in the standard look with sharpening (unpack 2.0, LibRaw 9.3 to
9.6, noise 4.7 to 5.2, tone fit and tone 1.4, sharpening 0.5) against 20.6 to 22.3 s in the former look without; the preview
(2600 px) 4.4 to 5.1 s against 4.7 to 5.7 s. LibRaw's one-pass X-Trans interpolation is half of the full-size
develop: 10.3 s on two threads, 18.5 s on one; its highlight mode and output matrix are not what costs (Clip
11.1 s, camera colour 9.9 s).

Not done: anything about the interpolation itself (another algorithm or the GPU); the noise step's remaining
passes; OpenCV's own thread limit of four set in `desktop.main()`; the 3.6 s the interface thread was held when
a folder of 104 photos was opened (owner's log).

## 7. False colour on fine texture (done; default 50, owner 2026-12-23 12:48)

Owner, on the 100 % comparison sent to him: "did we develop false colour? Look at the cord on the chest." Yes: on
that braided cord (neutral gold, a pattern two to three pixels wide) the colour changed from pixel to pixel 3.3
times as much as in Lightroom's rendering of the same file, green and pink. It comes from LibRaw's X-Trans
interpolation, in the former look as much as in the standard one (which shows it 12 % more, with its
saturation), and far more in the half-size develop of the preview (fine colour on the same photo's textures:
8.4 at half size, 4.0 at full size, Lightroom 2.9 and 1.7). The colour-noise step keeps it: it is far above the
noise. Asked whether to build a suppression in, on by default with a slider: "把偽色抑制做進去".

`RawOptions.false_colour` (0 to 1, default 0.5), 細節 › 偽色抑制 (0 to 100, 50). `raw_clean.suppress_false_colour`
runs between LibRaw and the noise step, on the two colour planes in the noise step's form (colour over
luminance); luminance is not changed (0.5 of 65535 at most, rounding).

- Where the luminance has fine structure at all (the deviation of its square root in 7 x 7 above 0.012, all of
  it above 0.04): two 3 x 3 medians. Single invented pixels go, steps between colours stay.
- Where that structure is strong (0.04 to 0.09): also a guided filter with the luminance as guide, worked out
  at half size: colour may follow the luminance's structure inside a window, so a colour edge that comes with a
  step in brightness stays, and patches of invented colour go to the window's mean.
- In a full-size frame a pixel much lighter or darker than the median of its neighbours, with few like it
  around, keeps its colour through the medians and half of it through the guided step: a single light neutral
  thread on dark red cloth otherwise comes out as red as the cloth (0.58 of the cloth's 0.60 in a test frame;
  0.11 with the protection).
- A half-size frame gets one median, no such protection (the invented colour sits on just those pixels there)
  and the guided step at its own size.
- Smooth areas are not touched, nor is anything with `TONERELAY_RAW_CLEAN=0`. Above 50 the gates open at half
  the activity and a second guided pass comes in.

Tried and dropped:

- LibRaw's own median passes (`median_filter_passes=1`): the cord from 1.24 to 0.81 only, and the
  interpolation from 18.2 to 26.9 s.
- A 5 x 5 median alone: patches of invented colour stay on the cord.
- A mean-keeping guided smoothing of the plain differences R - Y and B - Y (no colour moved between light and
  dark pixels): the invented values are large and cut off at the channels' zero, so their mean is itself a wrong
  colour; gold metal turned pink in the half-size develop, and dark gaps between light things took a tint.
- Bilateral filters on the colour planes, with and without the luminance in their range: the same balance of
  colour removed against edges kept as the medians, at ten times the cost.

Measured (the owner's photos against his Lightroom exports; "fine colour": the a and b of CIELAB less a 2 px
blur, root mean square):

| | off | 25 | 50 | 100 | Lightroom |
|---|---|---|---|---|---|
| the cord, fine colour over fine lightness (full size) | 1.48 | 0.85 | 0.43 | 0.33 | 0.32 |
| Lightroom's colour edges of that crop that ours has, at 0.7 px | 0.81 | 0.69 | 0.56 | 0.36 | 1 |
| the same at 2 px | 0.79 | 0.75 | 0.71 | 0.58 | 1 |

| fine colour on the most textured tenth of the frame | off | 50 | Lightroom |
|---|---|---|---|
| eight photos at preview size | 7.99 / 9.06 / 2.16 / 4.14 / 8.44 / 5.34 / 7.42 / 6.35 | 4.38 / 3.98 / 1.76 / 2.42 / 3.18 / 2.45 / 3.35 / 2.36 | 6.39 / 4.61 / 1.36 / 2.21 / 2.86 / 1.25 / 2.22 / 2.14 |
| two of them at full size | 4.03 / 3.91 | 2.39 / 2.41 | 1.73 / 1.45 |

- ΔE00 and chroma against Lightroom over the frame are unchanged (2.94 to 2.92, 0.840 to 0.840 on the photo of
  the cord; the others within 0.03 and 0.007).
- Blocks of 16 x 16 pixels at preview size: their colour moves by 0.03 to 0.29 Lab on average, by more than 1
  Lab in 0.5 to 11 % of the blocks of a photo. Whether those end nearer Lightroom's local colour: in 45 to 67 %
  of them; over all blocks the distance falls in seven photos of eight (2.169 to 2.154, 1.034 to 0.989, ...)
  and rises in one (2.896 to 2.911).
- In two of the eight photos (cloth with real colour in its weave) the preview now has less fine colour than
  Lightroom keeps.
- What it costs: real colour edges inside textured areas are softer at the scale of a pixel (0.81 to 0.56 of
  Lightroom's above), and colour detail of one to three pixels on texture takes its surroundings' colour.
- Time here (two cores): 2.3 to 2.7 s for a full-size frame, 0.5 s for the preview's; the stage is in the
  develop's timing line as `false colour`. Not measured on the M4.

A stored same-scene match keeps its digest at the default amount (it changes how colour is spread inside a few
pixels, not the colours a match is fitted to).

## Tests

`tests/test_export_simple25.py` (13; its source picture is written by the test): plain and usual names, a
taken name numbered and never written over, batch claims, the worker rule; `export_photo` with a developed
frame (no second develop, the frame untouched and still writable, the same pixels as developing there) and
with a frame that fails; the window: the simple sheet by default, each dialog's way to the other and the
stored choice, defaults and what the settings come to (JPEG 95 with 4:4:4, TIFF, custom size, suffix, output
sharpening, the choices kept), a missing folder and an empty watermark, one photo exported under its own name
twice, the zoom frame used, a batch of two.
`tests/test_lens_panel.py`: its export test now selects the classic dialog it patches.

`tests/test_raw_look25.py` (34; scenes made by the test, the last four on the X-T5 fixture): the former fit
toned pixel by pixel comes out 10 % under the camera's reference in the upper half and the refit within 3.5 %;
the curve monotonic to white; the former look's curve and path untouched (the standard look's steps refuse to
run) and its pixels the written-out formula; the shoulder; the toe; the colour scale against the curve's gain,
its limits and the deepest shadows; the stripe against the plain 64-bit formula; grey stays grey and the
luminance is the curve's; sharpening striped over threads equal to one piece, noise left and an edge raised,
the limit, nothing at 0; stage times read once, the unpack among them; the worker rule; the options, their
order, saved edits with and without the fields; through `load_photo`: the options reach the develop, the
standard look against the former one, sharpening adds fine contrast and leaves the tones.
`tests/test_noise_sliders25.py` (5): the four sliders and the look box, their defaults, disabled without a
camera RAW; a change develops again once at preview size with the canvas kept, undo and redo, the category's
reset; the two looks give different previews and the first comes back; the develop dialog keeps all five.
`tests/test_raw_clean25.py` (42): the digest of stored colour matches holds with the former look and changes
with the standard one.
`tests/test_false_colour25.py` (23; frames made by the test, the last three on the X-T5 fixture): invented
colour on a weave goes and the luminance stays; single pixels with the medians, patches with the guided step;
more with a higher amount, nothing at 0, a small frame left; striped over threads equal to one piece at even
and odd sizes, full and half size; the half-size form; a second guided pass only above the default; smooth
areas, their colour edges and noise alone are not touched; two colours meeting at a step in brightness stay
two; blocks of 16 x 16 keep their colour; a single light thread and dark gaps keep theirs, a weave is not taken
for single threads; its place in the develop between LibRaw and the noise step, off by the function's own
default and with the comparison switch; the option, saved edits, the digest; through `load_photo`: the amount
reaches the develop, lightness the same, less colour from pixel to pixel.

Local runs (Linux, two cores) at `b46396d`: the four modules above with the stock and the patched RawPy build;
the whole suite with the patched build: 71 modules, 668 tests, 43 skipped, seven failures
(`test_lens_native.NativeFallbackTest.test_failed_self_test_disables_native` and six of `test_smooth_drag25`:
two of `Editor`, one of `GpuCube`, three of `NativeColourCore`), the same seven on `86b0d4d` before this
branch; `tests/qt_smoke.py --raw` with the X-T5 fixture passes. At `4a5095f` (false colour): the four RAW
modules with both RawPy builds; the whole suite 72 modules, 691 tests, 43 skipped, the same seven failures;
the smoke test passes. Hosted: run 51243336200 on `638df56` passed its four test jobs and built and verified the
three packages on its first attempt. Run 51262918511 on `9bacb34`: the Intel Mac test step was stopped at its
1800 s limit in the last module (no failing test), no packages; the limit is 2700 s since `1879176`. Run
51270034644 on `1879176`: on the first attempt the Intel Mac tests ran to their end and one wall-clock
assertion of `test_heif_thumb24` missed its 0.25 s by 0.012 s; with only that job rerun, four test jobs passed
and the three packages were built and verified (the false-colour code). Details in `TASK_STATUS.json` →
`lr_parity_25`.

## Not verified

M4 and Windows hardware: every time above is from a two-core Linux machine, none from the M4; the look and the
sharpening on a display (judged here by numbers against the Lightroom exports only); the sheet on a real
display (seen here only as an offscreen rendering); the export times on the owner's machine. Lightroom's
exports are the owner's nine photos with Adobe Color: other profiles, cameras and lighting were not compared.
