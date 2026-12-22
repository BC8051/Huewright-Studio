# 2.5: a green X-Trans preview, and the photo grid's cells

Branch `fix/2.5-grid-open-raw` from `feature/icon-huewright-2.5` @ `e8c2d8f` (the newest 2.5 line: rename, icon,
export speed). Owner: Claude, 2026-12-22. Ledger: `TASK_STATUS.json` → `grid_and_xtrans_preview_25`.

Owner reports of 2026-12-22 22:33-22:36, on the Apple-silicon package of run 51018193978 (M4):

1. One night photo (X-T5 RAF) is green and darker in the editor; its export is right.
2. The grid looks crooked (screenshot): portrait photos sit left of centre, captions at two heights.
3. A double-click on a RAW in the grid still sometimes does nothing.
4. After zooming in, the sharp frame still takes long. (Measured options only, below; nothing changed.)

## 1. Green preview: LibRaw's half-size X-Trans develop loses red and blue when the corner is dark

Reproduced here with the owner's file (private, not in Git): `load_photo` at preview size gives green/red 1.066 and
green/blue 1.503; the full-size develop of the same file 0.894 and 1.192, the camera's own JPEG 0.892 and 1.198.

Cause, in LibRaw 0.22 `pre_interpolate` (`src/demosaic/misc_demosaic.cpp`): at half size every output pixel takes
its colours from one 2 x 2 block of the mosaic. One block in nine of an X-Trans mosaic is all green, so those pixels
have no red and no blue; LibRaw fills them from their left and right neighbours. It finds where that lattice starts by
scanning nine pixels near the top-left corner for the first whose red and blue are **both zero**. That is a test of
values, not of the colour layout: in a dark corner a pixel that has red and blue samples reads zero as well (samples
at or below the black level), the lattice starts in the wrong place, and the real gaps keep red = blue = 0 over the
whole frame. A ninth of the red and blue is gone, and the frame turns green and darker. In the owner's file five of
the eight candidate pixels read zero, and every pixel at one lattice position was empty (100 %; 0.1 % after the
fix). Full-size develops do not take this path, hence the correct export.

It needs an X-Trans file and a dark top-left corner of the sensor frame, which night photographs often have. It is not
specific to Huewright (any LibRaw user of half-size X-Trans output would see it) and it has been there since dcraw.

Fix (`libraw_threads._half_size_phase`, entered by `deterministic`, which already wraps every LibRaw develop): for
the duration of a half-size X-Trans develop, in those of the nine blocks that have a red or blue sample and would
read zero, the sample LibRaw keeps is raised to four counts above the black level; afterwards it is put back. At most
eight samples in the first 6 x 8 of the mosaic change, in memory, for the preview only. A file whose corner is not
that dark is not touched: the previews of the owner's eight earlier RAF and of the public X-T5 sample are
bit-identical with and without the guard. With it, the owner's file reads 0.898 and 1.199.

No LibRaw source patch: Windows runs PyPI's RawPy, so a patch would fix the Mac packages only. Reporting it to
LibRaw is the owner's call.

## 2 and 3. The grid's cells

The stock icon-mode `QListView` makes every item as large as its own picture and caption and pins it to the top-left
of its grid cell. Consequences, all seen here:

- pictures of different shapes do not share a centre line, and a shorter picture's caption sits higher;
- only the picture and the caption answer the pointer. In a 320-RAF folder, a cell whose thumbnail has not arrived
  yet measured 92 x 15 px (its caption): a point in the middle of such a cell hit no item in 100 % of 7,869 samples
  taken while thumbnails were loading; next to a portrait picture most of the cell is dead as well. A double-click
  there selects nothing and opens nothing.

`tone_relay/photo_grid.py` installs a delegate: every item is the whole grid cell (uniform sizes), the picture is
centred in a fixed box and never enlarged, the caption is one elided line at a fixed height, a cell without a
thumbnail shows a placeholder, and selection and hover are painted over the whole cell. The grid cell is 176 x 160
(was 176 x 150) with a 154 x 118 picture box. The batched layout mode went with it (uniform items lay out in one
pass).

What this does **not** establish: that the dead area was the owner's "does nothing". The double-click itself opened
the photo in 0.14-0.22 s here in every attempt, on 48 and on 320 RAF, at any moment of thumbnail loading, when it
landed on the item. If the application was unresponsive rather than ignoring the click, the cause is elsewhere and
the stall log (`~/Library/Logs/ToneRelay/crash-*.log`) from that session is needed.

Not changed: the film strip under the photo (a `QListWidget` with its own style rule); thumbnails are still 168 px,
which a Retina grid enlarges (soft, as in the screenshot).

## 4. Zooming in (nothing changed)

The sharp frame at 100 % is the full-size develop: for an X-Trans file LibRaw's three-pass interpolation, started in
the background 1.5 s after the photo rests (`WARM_DELAY`), or at once when the user zooms first. Options, in order of
effect per effort:

1. One pass (`TONERELAY_XTRANS_PASSES=1`): 40-45 % less develop time; waits for the owner's decision on the crops
   (RAW-EXPORT-SPEED-2.5.md).
2. Develop the visible region first. LibRaw can develop a crop (`params.cropbox`, applied before interpolation);
   RawPy 0.28 declares the field but does not expose it. With one more RawPy patch a 100 % view of a 3000 x 1900
   region is about a seventh of the frame. Mac packages only (PyPI's wheel on Windows), and the region's edges and
   tone need care. Not started.
3. A schedule that uses more than five cores (independent tiles; changes pixels slightly, owner's decision).
4. A shorter rest before the background develop: no measurement on the M4 to choose a value from.

## Tests

- `tests/test_half_size_xtrans25.py` (11): the guard on a synthetic X-Trans mosaic (bright corner untouched; dark
  corner leaves only the all-green block empty; at most eight samples, all red or blue, inside 6 x 8; values put back,
  also when the develop fails; full size and Bayer untouched; an object without a mosaic is left alone); with
  `TR_RAW_QA/X-T5.RAF` and its corner darkened in memory: LibRaw alone leaves one lattice position empty in over 95 %
  (the fault), the guard under 5 % and the same pixels as the undarkened file below the corner; a bright file gives
  the same pixels as before; `load_photo` at preview size keeps its red and blue within 0.5 %.
- `tests/test_photo_grid25.py` (11): geometry; in a real window with mixed shapes every item is the grid cell,
  pictures are centred (computed and as painted), captions are level, the whole cell answers the pointer, a
  double-click beside a portrait picture and on a cell without a thumbnail opens the photo, one past the last photo
  does not.
- Related modules: see the ledger entry.

## Follow-up, 2026-12-22 23:12-23:20 (owner on the M4)

Owner: no switch for the one-pass develop is visible; with `launchctl setenv TONERELAY_XTRANS_PASSES 1` the sharp
frame after zooming is "faster, but not by much" and still takes 5-7 s; dark areas of a Fuji RAW show colour noise
that Lightroom's rendering of the same file does not.

- **Menu switch**: Compute menu, "富士 RAW 快速顯影（放大與匯出較快，試驗）", checkable, stored in
  `raw/xtrans_fast`, off by default. It sets or clears `TONERELAY_XTRANS_PASSES` for the process (the variable from
  the environment still works), drops the held full-size frames and develops the open photo again. Default pixels
  unchanged.
- **Timing lines** (`desktop._perf`, to the session's log file `crash-*.log` that the stall watch already writes):
  at start the CPU count, whether OpenMP and the parallel X-Trans schedule are present, and the pass count; for each
  sharp frame whether the full-size frame was ready, and the seconds for develop, render and tiles; for the warm-up
  its seconds, or that it was put off for memory with both figures. The 5-7 s cannot be divided from here: the
  develop, the full-size render of the edits and the tiles are all inside it, and the one-pass develop shortens only
  the first. The next change to zoom speed waits for these lines from the M4.
- **Colour noise**: the develop has no colour noise reduction (the only noise control is the opt-in FFDNet slider,
  0 by default; no LibRaw `fbdd`, `noise_thr` or median passes). The owner's Lightroom sidecars for the eight
  comparison photos all carry `ColorNoiseReduction="25"` (Lightroom's default for RAW), `LuminanceSmoothing="0"`.
  Measured on the two exports of those photos (ISO 125-250; flat 64 px blocks; colour detail finer than 3 px, Lab,
  8 bit JPEG, `chroma_noise.py` kept privately with the photos): Huewright 1.5-1.9 at every lightness, Lightroom
  0.95-1.14 at L 3-15 and 0.45-0.58 at L 30-50 where it has blocks; ratio 1.4-1.8 in the darkest band, 2.7-4.1 at
  L 30-50. Fine luminance noise is alike (0.6-1.2 against 0.4-1.1). Caveats: JPEG quantisation sets a floor in the
  darkest band; the two files' chroma subsampling was not compared. Nothing changed in the develop: a default
  colour noise reduction changes default pixels and is the owner's decision.
- **Colour noise, source** (owner, 23:25: "did we forget noise reduction, or is the interpolation wrong?"). Checked
  on the owner's night RAF (X-T5, ISO 1250, 1/15 s; private, script kept with it), flat 96 px blocks in four levels
  from near black to midtone:
  - *Sensor data*: photosite noise near black 5.8 / 6.5 / 5.9 DN (R/G/B, 14 bit), green signal-to-noise 1.2 there,
    4.4 in shadows, 9.1 in midtones.
  - *Interpolation, before the colour matrix* (16 bit units, near black / deep shadow / shadow / midtone): colour
    blotches of 1.5-8 px are the same with every interpolation LibRaw has for this sensor: bilinear 9.4 / 15.0 /
    24.6 / 62.5, Markesteijn one pass 8.1 / 13.2 / 22.1 / 57.4, three passes 8.1 / 13.2 / 22.1 / 57.5, VNG 7.6 /
    13.0 / 21.6 / 56.2. Averaging the photosite noise over the same area predicts about 13 near black. Finer colour
    noise: bilinear 17.9, Markesteijn 13.2, VNG 10.0 near black. So the interpolation does not add colour noise;
    it passes on what the photosites carry, and three passes and one pass are equal in this respect.
  - *Finished frame against the camera's JPEG* (4416 x 2944 in this file; ours reduced to that size; Lab): colour
    noise finer than 1.5 px 2.2-3.7 ours, 0.47-0.54 camera; blotches 1.1-1.8 ours, 0.42-0.67 camera; fine
    luminance noise 0.64-1.2 ours, 1.9-3.2 camera. With a colour-only smoothing after the develop (trial: joint
    bilateral on Lab a/b, lightness untouched) ours becomes 0.24-0.39 and 0.35-0.63, luminance unchanged. At full
    size: 2.6-4.2 and 1.6-2.6 before, 0.23-0.37 and 0.23-0.45 after.
  - Conclusion: the missing step is colour noise reduction. (Corrected 2026-12-23: true of LibRaw's own
    interpolations, which is all this compared. Lightroom with its colour noise reduction at 0 has a third of
    this noise on the same X-T5 file, so Adobe's X-Trans interpolation suppresses it and LibRaw's does not;
    see `RAW-NOISE-2.5.md`.) Three smaller findings in the same data:
    1. *No outlier (hot pixel) removal*: 6 sites more than 10 sigma and 80 DN above their block in 737,280 sites of
       dark flat blocks, about 330 a frame if the rate holds; they show as single bright dots.
    2. *The half-size develop of the preview* carries 2.2-2.3 times the fine colour noise of the full-size frame
       reduced by two (blotches 1.2 times): the fit view is noisier in colour than the photo is.
    3. *Black level*: LibRaw cuts values below black to zero before interpolating; near black a quarter of the red
       and blue sites are cut, which adds 15 % / 3 % / 14 % to R / G / B there (a slight magenta in the deepest
       blacks); under 1 % from the next level up.
  - Not established then: Lightroom's own interpolation on this file. The prediction made here, that Lightroom
    at 0 would show the same noise, was wrong (owner's test, 2026-12-23 00:06).
- Tests: `tests/test_xtrans_fast_switch25.py` (6): the menu item exists, is off by default, sets the variable and
  the setting, clears both, is restored from the setting at start; a timing line is written and never raises.
  `test_smooth_drag25` (21): the same six failures as on the base commit (the native colour core is not built here).

## Not verified

- The M4: the owner's photo in the package, the grid on a Retina screen, and whether the double-click report is gone.
- macOS and Windows hosted runners and packages (not run for this branch).

## Rollback

Revert the branch commits. No catalog, recipe or settings format changed. The guard has no switch: without it the
preview of such a file is wrong.
