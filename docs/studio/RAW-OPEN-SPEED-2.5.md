# 2.5: opening a RAW, zooming it, and the stall while it decodes

Owner report, 2026-12-21 20:38 (MacBook Pro M4, RAW files on an external Thunderbolt 4 SSD, Edit page):

1. Opening a RAW "decodes" for 10 to 15 seconds; Lightroom is usable at once.
2. Zooming in decodes it again.
3. While it decodes, the whole application stops, then comes back on its own.
   (Asked: not on the Portrait V2 tab; on 細部調色.)

Branch `feature/raw-open-speed-2.5`, from `feature/workspaces-presets-2.5` @ `b0e0c83`. Owner of this task: Claude.

## Reproduction (Linux, 2 cores, no GPU; X-T5 40 MP RAF from `scripts/fetch_raw_qa.py`, Legacy engine = the default)

Real window, offscreen, `QT_SCALE_FACTOR=2` (a Retina display), canvas 984 x 651 points = 1968 x 1302 device pixels.
Harness: the window opened with a folder of RAFs, every `load_photo` and render logged, the interface thread sampled.

| Step | Before |
|---|---|
| Embedded camera preview on screen | 0.85 s |
| Edit preview (1560 px) on screen | 2.66 s |
| Then, at once: the photo developed **again at full size** (7752 x 5178) for the sharp HiDPI view | +22.7 s, sharp at 25.6 s |
| Next photo (read ahead): preview at once, full-size develop again | sharp at 24.7 s |
| Zoom to 100 % / back / 2x after the full-size frame is there | 0 s, no new decode |
| Interface thread, whole sequence | no gap over 0.13 s |

Cause of 1: a HiDPI fit view has more device pixels than the 1560 px preview, so `Canvas.needs_detail()` is true for
every photo, and the window developed each opened photo at full size straight away. On the Mac that is the
"解碼來源照片… / 原尺寸 · Legacy RAW 顯影" the owner waits for.

Where the full-size develop's time goes (X-T5, this machine):

| Stage | Seconds |
|---|---|
| LibRaw unpack | 1.0 |
| LibRaw X-Trans demosaic (Markesteijn), one OpenMP thread | 19.4 |
| Copy, tone curve | 0.15 |
| Tone and gamut mapping (NumPy, one thread) | 2.4 |

The demosaic runs on one thread on purpose: with more threads LibRaw 0.22's X-Trans loop races and gives different
pixels on every run (RAW Lab K1; measured again here: 2 threads 10.3 s, two runs differ by up to 609 codes). It is
already C++; the time is not Python.

Cause of 2: the full-size frame is made once and kept; zooming does not decode again **once it is there**. Before it is
there (the 22 s above), a zoom waits for it, and switching to the grid and back, or changing the RAW white balance,
drops it. That is what the owner sees as "it decodes again".

Cause of 3, not reproduced here: no worker kept the interpreter lock while a RAW decoded (`load_photo` preview and full,
Legacy and FP32, thumbnails, embedded preview: no stretch over 30 ms), and the interface thread did no long work of
its own (sampled: 0.35 s in all while a photo opened, longest piece under 0.05 s). Found on the way, macOS only:
opening one photo refreshed the Lens Blur status line ten times, and each refresh read available memory by starting
`/usr/bin/vm_stat` **from the interface thread**. Linux and Windows read a number instead (ten reads: 1 ms here). The
cost on the hosted macOS runners (run 50809087894, a small test process): ten probes 0.13 s on Apple silicon,
0.48 s on Intel, all on the interface thread; in the editor's large process and on the owner's Mac it is not
known. That is a hitch, not a stall of seconds, so it is unlikely to be the whole report: the application now
records long stalls itself.

## Changes

1. **The preview decode keeps its larger frame.** Legacy RAW develops at half size (X-T5 3876 x 2589) and reduced that
   to the 1560 px preview, throwing the larger frame away. `load_photo(..., keep_wide=True)` keeps it as
   `Photo.wide` (the preview pixels are unchanged, test). The window's sharp frame has two levels now:
   - `wide`: the half-size frame, while the photo is drawn with at most 80 % of its pixels (`WIDE_VIEW`): the HiDPI
     fit view of a laptop. **No second develop.**
   - `full`: the photo developed at full size, when the view shows more (zoom, very large windows). Once a photo has
     reached `full` it stays there.
   Against the true full-size frame reduced to the same size (X-T5): 43.9 dB at 1800 px wide, 42.5 dB at 2200, 40.5 dB
   at 3000; mean difference 0.8–1.2 of 255 (70D: 38.2 / 37.4 / 36.5 dB). The 1560 px preview, which these views showed
   until the full frame arrived, scores 37.4 / 36.2 / 35.0 dB. Crops looked the same side by side.
   Memory: the half-size frame is 60 MB (40 MP); only the photo on screen and the two loaded last keep it; an older
   photo that comes back gets it again from one preview decode (test).
2. **The full-size frame is developed ahead, once.** 1.5 s after a photo's view is sharp, a background worker develops
   it at full size (`FullFrame`, shared with the zoom: a zoom during the develop waits for that one, never starts a
   second). Only for photos whose view came from the half-size frame (before 2.5 this develop happened for every
   opened photo, at once); while a slider is held, a preview renders, an export or batch runs, it waits and looks
   again; with less free memory than four full-size frames plus 0.5 GB it looks again later; only with 4 or more
   cores; never in headless runs (tests and package checks set it themselves).
3. **Full-size toning on several threads** (`raw_develop.develop_camera_raw`): the same stripes and arithmetic, the
   same pixels (test, and the X-T5 full frame is identical to the one before the change). 2.4 s on one thread here.
4. **No process from the interface thread for status text** (`memory_budget.recent_bytes`): on macOS the last
   figure is returned at once and an old one is refreshed on a helper thread. Lens Blur's own tile sizing still reads
   it directly on its worker.
5. **Stalls are written to the session log** (`~/Library/Logs/ToneRelay/crash-*.log`, Windows
   `%LOCALAPPDATA%\ToneRelay\Logs`): each stall over 0.75 s with what was running, and when the interface thread has
   not run for 2 s, every thread's Python stack while the stall is still going on (faulthandler's watchdog does this
   without Python's lock; at most 20 per session). If the owner sees the stall again, that file names the cause.
6. Status wording: the sharp view from the half-size frame says 預覽處理完成, not 原尺寸預覽完成.

Not changed: the decoders, their settings and output; exports and batch (always full size); FP32 and Native F (their
previews are made at preview size, there is no larger frame to keep, so a HiDPI view still develops them at full size).

## After (same machine, same window)

| Step | Before | After |
|---|---|---|
| Edit preview on screen | 2.66 s | 2.77 s |
| Sharp HiDPI fit view | 25.6 s | **3.0 s** (from the half-size frame) |
| Full-size frame | 25.6 s, in the way | developed in the background from 4.4 s, ready at 29.9 s |
| Zoom to 100 % after that | (0 s) | 0.13 s, no decode |
| Next photo (read ahead): sharp | 24.7 s | **0.22 s** |
| Interface thread, whole sequence | no gap over 0.13 s | no gap over 0.12 s |

The full-size develop itself is not faster on this machine (23–25 s with the warm-up running beside the read-ahead).
It has not been measured on the M4.

## What would make the full-size develop itself faster (not done; owner decision)

- RAW Lab K1's wavefront patch makes LibRaw's X-Trans demosaic parallel **and** deterministic (80/80 runs identical
  to one thread, 0.90–0.96 of the racing speed). It needs a patched LibRaw build in the package instead of rawpy's
  wheel.
- The Native F engine (C++, already selectable on macOS 14+ in the RAW develop dialog's engine list) developed the
  X-T5 in 3.3 s against 7.9 s for Studio's own path in the F2 check (one warm run, 4 workers, M2 Pro virtual
  machine; Master Handoff §6.1). Making it the default is a product decision.

## Tests

- New `tests/test_raw_open25.py`, 13 tests: the kept frame equals what the preview is reduced from, none for other
  engines and ordinary photos, threaded toning identical, the memory probe off the interface thread (unit and in the
  window), the stall record with every thread's stack (a worker that keeps the lock, as ONNX Runtime does), and the
  real window with a 20 MP RAW in a large view: sharp without a full-size develop, one develop on zoom and none
  after, the warm-up shared with a zoom, an immediate zoom after a finished warm-up, the half-size frame kept for three
  photos and regained by a preview decode. Two informational timing lines for the hosted runs (`raw open timing:`).
- Local (Linux 2 cores): 497 unit tests in 58 modules, one module per process, all passed, none skipped;
  `qt_smoke`, `color22_smoke`; `audit_sources.py`.
- Hosted run 50809087894 on `fc2a2c3`: Linux and Windows passed; both macOS test jobs failed in the new window tests.
  Apple silicon: the warm-up never started (it gave up for good when the editor was busy at its first look, or
  when the runner reported less than frame size + 2 GB free); now it looks again later, and the margin is four
  frames + 0.5 GB. Intel: the probe test assumed the Lens Blur status line refreshes while a photo opens, which it
  does not on every runner; it now calls the status text itself. A real defect (the first) and a test
  assumption (the second).
- Run 50815482874 on `e25878a`: Linux, Windows, Intel passed; Apple silicon failed `stalls == []` with one 1.04 s stall
  at the first photo after start (known since the 2.5 lens hang work, not new). The window test now checks for stalls
  of seconds, and an informational step opens a RAW in a fresh window on the hosted Macs and Windows with stack
  dumps at 0.4 s: no stall in any of them (`tests/diag_first_open.py`).
- **Run 50819592743 on `a5136b5`: all 7 jobs passed, first attempt.** 498 unit tests on four runners; three packages
  built, downloaded and verified (workspace exercise passed; hang sequence: longest stall 0.98 / 1.28 / 1.56 s on
  Apple silicon / Windows / Intel; LaMa first-use session 3.5 / 14.9 / 11.3 s against the 15 s limit). Timings on the
  runners: preview with its half-size frame 2.4 / 2.1 / 3.4 s; full size (official RawPy, one core for X-Trans)
  23.3 / 27.0 / 28.7 s (Apple silicon / Windows / Intel).
- Not run: the owner's M4, an external SSD, a real Retina display.

## Rollback

Revert the branch commits. No file format, catalog or settings change. `TONERELAY_WARM_FULL=0` turns the background
develop off.
