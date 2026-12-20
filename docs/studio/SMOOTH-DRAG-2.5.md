# Smooth slider drag · Studio 2.5

Branch `feature/smooth-drag-2.5`, base `integration/studio-2.5` @ `f2b1f62`. Owner: Claude (smooth drag, 2026-12-20).
Status: ready for review. Not merged, not released. Measured on a Linux x86-64 development machine (2 vCPU, no
GPU) and on GitHub-hosted runners (run 50583613224); **physical M4 and RTX 3080 not verified.**

## Owner report (2026-12-20)

> 拉起來沒有 LR 那麼滑順，而且 LR 畫面是不會降解析度的，也不會拉的時候圖片放大縮小等渲染。

Three separate things, each reproduced on the 2.5 line with `benchmarks/smooth_drag25_bench.py` (real editor window,
offscreen Qt, X-T5 40 MP RAF, window 1600×1000):

| Symptom | Cause in 2.4.0 / 2.5 line | Measured before |
|---|---|---|
| Picture loses resolution while dragging | Drag frames were a 520 px copy with a 17³ cube, enlarged to the view | 0.59 source px per screen px (fit view), 0.295 on a 2× display, 0.067 at 100 % |
| Picture changes when the slider is released | The settled frame is 1560 px with a 33³ / 64³ cube; on HiDPI a full 40 MP render follows | Mean change 3–4 / 255 (p99 30–40); 12–16 / 255 at 100 %; 5–6 s to the sharp frame on a 2× display |
| Picture shrinks and grows | The progress row grew from 26 to 34 px while its cancel button was shown, so the canvas lost 8 px and the photo was re-fitted | 2 canvas sizes during every drag |

## What changed

1. **Native colour core** (`tone_relay/native/color_core.c`, `tone_relay/color_native.py`,
   `scripts/build_color_native.py`). Tetrahedral cube lookup, RGBX packing for the screen image and a linear-light
   3×3 matrix, in C over all cores. The lookup is **bit-identical** to `to_u16(apply_cube())`: cell and fraction
   tables are computed by NumPy exactly as `apply_cube` does, the blend keeps its operation order
   (`-ffp-contract=off`, `/fp:precise`). Start-up self test; NumPy fallback when the library is missing or fails;
   `TONERELAY_COLOR_NATIVE=0` switches it off. Used by `apply_cube` (preview, export, batch), by `render_color`
   when only the cube is active on the CPU, and by `photo_image`.
2. **Threaded cube build.** `build_cube` evaluates fixed 16384-point runs on a pool; identical to one pass
   (216 configurations compared).
3. **Drag frames are the settled frame.** `PreviewRenderer` publishes the settled render's `BaseFrame` (the frame
   after retouch and denoise). While the edit leaves that base untouched:
   - *Cube-only edits* (exposure, contrast, HSL, curves, wheels, film look …): the base goes through the settled
     cube with the native core. Fit view: the whole preview is coloured and averaged to device pixels by
     `widgets.reduced_image`, the same function the canvas uses for the settled preview. HiDPI or zoomed in: the
     visible part of the full-size frame, at device pixels.
   - *Spatial effects* (texture, clarity, dehaze, vignette, grain, glow, bloom, masks, lighting): the drag renderer
     runs on the base frame at full preview size. Zoomed in, `render_color(region=…)` renders the visible region of
     the full-size frame: effect maps from the whole frame, rows in the full frame's bands, columns cut to the
     region, so the pixels equal the settled full-size render to within one 16-bit code (bit-identical on the
     Linux development machine).
   - *Retouch, analysis or denoise changes, Lens Blur / Creative Rays / content guard zoomed in*: unchanged 2.4.0
     path.
   `live_view.Pace` steps the size down only when measured frames are slow, and keeps full-resolution region
   frames down to about 5 frames a second.
4. **Canvas.** Progress row has a fixed height. Tiles land on an integer device-pixel grid and are copied 1:1
   (2.4.0 let Qt resample a 320 MB image on every paint). Full-size tiles are cut on the worker, so the sharp frame
   replaces the drag frame in one paint. The settled preview is drawn through a cached device-pixel copy.
5. **RAW white balance drag**: provisional frame at full preview size through `cc_matrix_rows` (≤ 16 codes from
   the 2.4.0 formula); the decode that follows is unchanged.
6. **`channel_min` / `channel_max`** replace `.min(axis=-1)` / `.max(axis=-1)` on RGB in imaging, relight, RAW
   develop, RAW engine, output finish and retouch: same bytes, about ten times faster.

## Results (Linux, 2 vCPU, X-T5 40 MP; raw files in `benchmarks/results/smooth-drag-2.5/`)

Source pixels per screen pixel while dragging (1.0 or more = nothing is enlarged) / mean change at release
(0–255) / frames per second on this machine:

| View | Slider | Before | After |
|---|---|---|---|
| Fit, 1× | Exposure | 0.59 / 3.6 / 34 | 1.0 / 0 / 20 |
| Fit, 1× | Texture | 0.59 / 2.9 / 60 | 1.79 (whole preview, shown 1:1) / 0 / 32 |
| Fit, 1× | Clarity | 0.59 / 3.0 / 29 | 1.79 (whole preview, shown 1:1) / 0 / 16 |
| Fit, 2× | Exposure | 0.295 / 3.4 / 29 | 1.0 / 0.003 / 19 |
| Fit, 2× | Texture | 0.295 / 3.9 / 51 | 1.0 / 0.003 / 23 |
| 100 %, 1× | Exposure | 0.067 / 15.8 / 34 | 1.0 / 0 / 27 |
| 100 %, 1× | Texture | 0.067 / 12.7 / 65 | 1.0 / 0 / 28 |
| 100 %, 1× | Clarity | 0.067 / 12.5 / 31 | 1.0 / 0 / 13 |
| 100 %, 1× | Dehaze | 0.067 / 14.1 / 21 | 1.0 / 0 / 9 |
| 100 %, 2× | Exposure | 0.067 / 11.7 / 29 | 1.0 / 0 / 13 |
| 100 %, 2× | Texture | 0.067 / 10.8 / 58 | 1.0 / 0 / 10 |
| 100 %, 2× | Dehaze | 0.067 / 12.9 / 16 | 0.151 / 10.1 / 9 (too slow here: softer frame) |

- Canvas sizes during a drag: 2 → 1 in every run.
- Release to the final sharp frame, 2× display, exposure: 5.3 s → 1.0 s (the 40 MP cube render: 4.8 s → 0.4 s).
- **Frame rate on this 2-core machine is lower than before**: a frame now carries 3–200 times the pixels and is
  the exact settled result. More cores help directly (the lookup and the tiles are threaded); the M4 figure is
  unknown until measured.

Stage times (`benchmarks/smooth_drag25_stages.py`, `stages-linux-2vcpu.json`):

| Stage | NumPy | Native | Identical |
|---|---|---|---|
| Cube lookup, 1560 px | 202 ms | 13 ms | yes |
| Cube lookup, 40 MP | 6.4 s | 0.33 s | yes |
| `render_color`, cube only, 40 MP | 4.8 s | 0.41 s | yes |
| Screen image (RGBX), 1560 px | 8.8 ms | 1.5 ms | yes |
| RAW decode 70D 20 MP / X-T5 40 MP (`channel_min/max`) | 5.2 s / 25.4 s | 2.8 s / 21.9 s | yes (SHA-256 of the decoded frame) |

## Hosted runners (GitHub Actions, 2026-12-20)

Workflow `beta-24.yml` by `workflow_dispatch` on this branch (public repository, standard runners, no release
permission). Raw numbers: `benchmarks/results/smooth-drag-2.5/hosted-run-50583613224.json`.

- Run 50582377714 @ `993d78b`: 440 tests per runner; failures on all four. They were test expectations, not
  rendering faults: (1) macOS runners use the GPU cube for the settled frame, which `color_gpu` accepts to 3e-6 of
  the CPU cube, so "drag frame == settled frame" holds to one 16-bit code there, not bit for bit; (2) on the Linux
  and Windows runners a region differed from the full render in a few values for clarity and masks (bit-identical
  on the AVX-512 development machine); (3) a Lens Blur catalog test left a sqlite connection open, which Windows
  refuses to delete. Tests corrected in `d435ac0`: identity on the CPU cube, one-code bounds for the GPU cube and
  for regions, explicit close.
- Run 50583613224 @ `d435ac0`: **440 tests passed on ubuntu-24.04, macos-15 (Apple silicon), macos-15-intel and
  windows-2022**; `color_core` built and passed its bit-identity self test with clang (both Macs) and on Windows;
  `qt_smoke` and `color22_smoke` passed.

- Run 50583613224, packaging: the Mac build stopped because the colour core's self test imported Pillow, which
  the packaging host does not have. Fixed in `938e7b7` (self test needs NumPy only).
- Run 50586018330 @ `938e7b7`: 440 tests passed on all four runners again. **Mac_AppleSilicon package built and
  uploaded** (`ToneRelay-2.5.0-dev.1-Mac_AppleSilicon`, 968 MB, with `color_core.dylib` recorded in
  `BUILD_INFO.json`). Its verification passed hashes, launch and the Native RAW checks, then stopped in
  `tests/lens_blur_package_smoke.py` line 68 (`maps.versions[:2] == (DEPTH_FP32.version, SUBJECT.version)`): the
  2.5 line made subject selection v2 (BiRefNet) the Lens Blur default and this packaged check still expects the
  2.4.0 pair. That check belongs to the Lens Blur work and is not changed here. Because verification stops there,
  the packaged Creative Rays smoke (which now also asserts that the colour core is active inside the package) and
  the upgrade / rollback checks **did not run**.
- Same run, final state (read from the job logs): all three packages were built and uploaded
  (`ToneRelay-2.5.0-dev.1-Mac_AppleSilicon`, `-Windows_x64`, `-Mac_Intel`, `-Source`). All three verifications
  stopped in `tests/lens_blur_package_smoke.py`, after hashes, launch and the Native RAW checks had passed:
  Windows_x64 at line 68 like Apple silicon; Mac_Intel earlier, at line 62 (`wait(app, settled, w)`, 150 s) with
  `TimeoutError` — the log shows the BiRefNet Lite session taking 3 min 25 s to be refused by CoreML on that
  runner before the CPU fallback. On no platform did the packaged Creative Rays smoke run, so **the in-package
  check of the colour core has not run anywhere**; what is established is that the core builds, passes its
  self test at build time and is recorded in `BUILD_INFO.json`.

Drag on the hosted runners (X-T5 40 MP; frames per second, all at 1.0 source px per screen px and one canvas size
unless noted):

| View | Slider | Linux 4 vCPU | Mac Apple silicon 3 vCPU | Windows 4 vCPU |
|---|---|---|---|---|
| Fit 1× | Exposure | 26 | 24 | 20 |
| Fit 1× | Texture | 51 | 29 | 19 |
| Fit 2× | Exposure | 23 | 32 | 20 |
| Fit 2× | Texture | 44 | 17 | 15 |
| Fit 2× | Clarity | 15 | 13 (softer frame, 0.65) | 8 |
| 100 % 1× | Exposure | 36 | 48 | 29 |
| 100 % 1× | Texture | 38 | 31 | 16 |
| 100 % 2× | Exposure | 20 | 30 | 18 |
| 100 % 2× | Texture | 23 | 13 | 10 |
| 100 % 2× | Clarity | 12 | 10 | 12 (softer frame, 0.15) |

Cube lookup at 1560 px: 184 → 12 ms (Linux), 191 → 10 ms (Mac), 378 → 13 ms (Windows), identical each time.
These machines are small virtual CPUs without a display; they show that the path builds, is identical and scales
with cores, not how an M4 feels.

## Survey: what else is worth moving to C

| Stage | Time (1560 px, here) | Finding |
|---|---|---|
| Cube lookup, screen packing, WB matrix | — | Done, bit-identical |
| RGB min / max reductions | — | Done (NumPy form, identical) |
| Cube build (`_cube_points`, 12–23 ms) | per changed frame | NumPy overhead on 36 k points. C would use libm `pow` / `cbrt`, which do not reproduce NumPy bit for bit: exports could move by one 16-bit code. **Owner decision.** |
| sRGB ↔ linear, Lab maths in effect tiles and content guard | 20–60 ms | Same: not bit-reproducible in C. **Owner decision.** |
| Dehaze, glow, halation maps | 50–110 ms | OpenCV blurs on an 1100 px copy plus the conversions above |
| Bloom | ~1.1–1.3 s | Three large `cv2.GaussianBlur` calls; needs a different algorithm (pyramid), which changes the look |
| Retouch stages | 44–83 ms each | Already OpenCV |
| AI masks, depth, content-guard plan, denoise | seconds | ONNX Runtime inference |
| RAW demosaic | X-Trans 40 MP ~20 s here | LibRaw (C++) |
| GPU cube (`color_gpu`) vs native core | — | Unchanged. On machines with a GPU the settled path still uses the GPU; which is faster on an M4 needs a measurement there |

## Tests

- `tests/test_smooth_drag25.py`, 21 tests: native core bit-exact in every mode, threads, strides, fallback;
  threaded cube; drag frame equals settled frame; region equals the same pixels of the full render for every
  effect; pacing; device-pixel tiles at 1× and 2×; real `MainWindow` drags in fit view and at 100 %
  (constant canvas size, full-resolution frames, screen grab identical before and after release, one undo step).
- Whole suite, one process per module: 440 tests, 0 failures, 0 skipped (Portrait V2 research models, RAW and
  COCO fixtures present). `tests/qt_smoke.py` and `tests/color22_smoke.py` pass. `tests.test_color22`,
  `test_export22`, `test_editor22` also pass with `TONERELAY_COLOR_NATIVE=0`.

Reproduce:

```
python scripts/build_color_native.py --check
PYTHONPATH=. QT_QPA_PLATFORM=offscreen python -m unittest tests.test_smooth_drag25
python benchmarks/smooth_drag25_bench.py . PHOTO out.json --knob 曝光度 --knob 紋理 [--zoom 100]   # QT_SCALE_FACTOR=2 for HiDPI
PYTHONPATH=. python benchmarks/smooth_drag25_stages.py PHOTO out.json
```

## Limits and open points

- No physical M4 and no RTX 3080. macOS and Windows are covered by hosted runners only (tests and packaged
  builds from run 50583613224).
- With a GPU cube in the settled path (macOS), the settled frame is within one 16-bit code of the drag frame,
  not bit-identical. A region frame is within one 16-bit code of the full render on some CPUs.
- Without the built library everything works on the NumPy path at the old speed.
- HiDPI fit view: the drag frame is averaged to device pixels before the cube, the settled frame after it.
  Measured change at release 0.003 / 255 mean; it can be larger where neighbouring pixels straddle a clipping
  point.
- Portrait, retouch, denoise, Lens Blur and Creative Rays drags are not changed.
- A RAW white-balance drag is still provisional until the re-decode (2–3 s for 40 MP X-Trans at preview size,
  23–27 s at full size here).

## Rollback

`TONERELAY_COLOR_NATIVE=0`, or delete `tone_relay/native/color_core.*`: NumPy path with identical output. The
drag-frame logic falls back to the 2.4.0 renderer whenever no matching base frame exists. Full rollback: do not
merge the branch.
