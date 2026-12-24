# 2.5: RAW export speed, stage 1 (measurement, and an opt-in one-pass X-Trans develop)

Branch `feature/raw-export-speed-2.5` from `fix/2.5-lama-worker` @ `e91c356` (which contains
`fix/2.5-raw-open-gil` and `feature/xtrans-parallel-2.5`); `rename/huewright-2.5` @ `3311220` was merged into it on
2026-12-22 (owner request 16:56), so the branch carries the product's new name. Owner: Claude, 2026-12-22 (owner request 10:43 and
16:03). Ledger: `TASK_STATUS.json` → `raw_export_speed_25`.

**Default pixels do not change on this branch.** The one-pass develop is behind `TONERELAY_XTRANS_PASSES=1` and waits
for the owner's decision on the comparison crops.

## Owner report

Eight X-T5 RAF (Sigma 17-40mm), default settings on both sides, exported as full-size JPEG on the M4:
Lightroom 10.1 about 6 s, Huewright about 23 s (2.5.0-dev.1 from run 50822432750, still named ToneRelay, with the
parallel X-Trans build; two parallel jobs, the dialog's default). The output files' times show Huewright writing two photos every
7 s, about 3.5 s a photo of wall time; Lightroom about 0.75 s a photo.

## Where an export spends its time

`benchmarks/raw_export_speed/stages.py` runs the product's `export_photo` (JPEG, no edits) with its stages timed.
Public X-T5 sample (`TR_RAW_QA/X-T5.RAF`, 7752 x 5178), Linux x86-64, 2 vCPU, RawPy 0.28.0 built from source with
the wavefront patch (OpenMP on, marker present). One run per column on a shared VM (repeat runs moved by up to
about 15 %); raw results in `benchmarks/raw_export_speed/results-linux-2vcpu-patched.json`.

| seconds | 3 passes, 1 thread | 3 passes, 2 threads | 1 pass, 1 thread | 1 pass, 2 threads |
|---|---|---|---|---|
| open | 0.03 | 0.01 | 0.01 | 0.01 |
| unpack (decompression) | 2.30 | 1.07 | 2.47 | 1.48 |
| **LibRaw develop** | **21.89** | **16.19** | **14.03** | **7.50** |
| tone (curve fit + apply) | 1.18 | 1.33 | 1.34 | 1.34 |
| copy, 8 bit, JPEG, rest | 0.61 | 0.64 | 0.70 | 0.71 |
| **total** | **26.01** | **19.24** | **18.55** | **11.04** |

- The develop is 84 % of a default export; with no edits the colour table stage is skipped (0.00 s) and JPEG
  encoding is about 1 %.
- Inside LibRaw (`libraw_stages.cpp`, progress callbacks, same file, one thread): of 24.2 s, the interval that
  contains the X-Trans interpolation is 23.1 s; highlight recovery, scaling and the colour conversion together are
  under 0.7 s. One pass: 12.8 s, of which 11.8 s interpolation.
- The export does use the parallel schedule: the develop inside `export_photo` drops with two threads, and the frame
  hash is the same for one and two threads (three passes `ea67e974cd2e9264`, one pass `b28c5baa0915d6e2`).
- Batch (`process_batch`, four copies of the sample, results in `results-linux-2vcpu-patched-batch.json`):

| per photo, seconds | 1 job | 2 jobs |
|---|---|---|
| 3 passes | 17.60 | 13.76 |
| 1 pass | 8.91 | 7.95 |

  An earlier run of the three-pass rows gave 18.85 and 17.19 (and 18.61 / 16.59 with `OMP_WAIT_POLICY=passive`):
  two jobs on two cores do not fight each other badly with GNU OpenMP, and the wait policy makes no measurable
  difference here. This says nothing yet about ten cores and LLVM OpenMP on the M4.

## One pass instead of three

LibRaw's X-Trans interpolation (Markesteijn) has a three-pass and a one-pass form; LibRaw's default, and ours, is
three. `dcraw_process` runs `xtrans_interpolate(quality > 2 ? 3 : 1)`, so a quality of 2 (RawPy's `PPG`) selects one
pass for an X-Trans file.

Change (`tone_relay/libraw_threads.py`): `xtrans_passes()` reads `TONERELAY_XTRANS_PASSES` (only the value `1`
selects one pass) and `demosaic_options(raw, half_size=…, algorithm=…)` returns the extra `postprocess` argument.
The three full-size LibRaw develops (`raw_develop.develop_camera_raw`, `imaging._develop`,
`raw_engine._libraw_scene`) pass it. Bayer files and half-size (preview) develops are never touched.

### What it changes in the picture

`benchmarks/raw_export_speed/passes_compare.py` develops every RAF of a folder both ways through `load_photo` and
compares the finished 16-bit sRGB frames. The owner's eight private X-T5 RAF (ISO 125-250; numbers only, the photos
and crops are not in Git):

| | range over the eight photos |
|---|---|
| full-size develop, three passes → one pass (2 vCPU) | 143 s → 85 s in total for the eight (−40 %; an earlier run −45 %) |
| PSNR of the finished frame | 50.8 – 54.1 dB |
| mean colour difference (ΔE76) | 0.15 – 0.21 |
| 99th percentile ΔE76 | 2.0 – 2.6 |
| pixels more than ΔE 2 apart | 1.0 – 1.8 % |
| pixels with a channel more than 4/255 apart | 0.46 – 1.04 % |
| largest single difference (16-bit codes) | 19,774 – 54,388 (isolated pixels on specular edges) |

Read at 200 % in the sixteen places that differ most (hair, embroidery, woven cloth, metallic cord, leather), the
two versions show the same detail; the differences are in the grain of fine texture and in single pixels on
highlights. That is my reading of the crops; the decision is the owner's, from the same crops. Not yet looked at:
high ISO, and the public sample at 100 %.

Both versions show coloured speckle on fine woven cloth (X-Trans false colour); that is a subject for the colour /
denoise work, not for this switch (Lightroom's default applies colour noise reduction 25).

## Leads for stage 2 (not implemented)

1. **The wavefront schedule cannot use ten cores.** A 7752 x 5178 frame is 11 x 16 tiles (512 px tiles, step 496);
   the schedule that reproduces the serial result runs them in 36 waves, 4.9 tiles a wave on average and 8 at most.
   That is arithmetic from the tile grid, not a measurement; the hosted Apple-silicon package measured 21.5 s → 9.0 s
   on three cores.
2. **Independent tiles** (each tile reads the original mosaic and writes to a separate frame, so every tile can run
   at once) were tried here with 96, 128 and 192 px tiles: the same pixels for one and two threads, and a frame that
   differs from today's by 81-83 dB PSNR in linear 16 bit (2-3 % of samples change at all, largest 1,438 codes). On
   two cores it is no faster (13.6-14.6 s against 13.8 s), so its value can only be shown on more cores. It changes
   pixels, so it needs the owner's decision as well. The experiment's source is not on this branch.
3. Smaller tiles did not help on two cores either (no cache effect visible here).
4. After the develop, the next stages are decompression (6-13 % in the table above) and tone (5-12 %); tone is limited to
   four threads in `develop_camera_raw`.
5. A demosaic of our own (SIMD or Metal) is the route to Lightroom's time; RAW Lab's Native engine is the existing
   base for that.

## Tests

- `tests/test_raw_export_speed25.py` (9): the default adds no argument and is bit-identical to the call without the
  switch; only `1` selects one pass; X-Trans at full size only; a requested algorithm is kept; every
  `postprocess` call in the three modules goes through the switch; with `TR_RAW_QA/X-T5.RAF`: one pass is a
  different frame of the same size within 50 dB, the same pixels on a second run, and the 1560 px preview does not
  change. Passed with PyPI's RawPy (103 s) and with the patched build (71 s).
- Every test module that touches the RAW develop, export or batch (17 modules, 156 tests, each module in its own
  process, pinned `requirements.txt` in a fresh virtual environment), once with PyPI's RawPy and once with RawPy
  built from source with both project patches: 155 passed or skipped as before (18 skips: models, demo images or a
  display missing here), 1 error in `test_engine2` (`test_corrupt_import_is_rejected_and_pause_is_explicit`: the model
  file is not in this environment; the same error on the base commit).
- After merging `rename/huewright-2.5`: the same modules plus `test_rename_huewright25`, `test_updates23` and
  `test_raw22` (20 modules, both builds): 189 tests, 170 passed, 18 skipped, the same one error.
- Hosted run 51018193978 on `015a413` (dispatched by the rename chat): the whole suite passed on four runners; the
  Windows and Intel packages passed on the first attempt. GitHub cancelled the Apple-silicon package job twice before
  it started (no macOS arm64 runner acquired); the third attempt passed (in the package: X-T5 develop 18.79 s on one
  thread, 8.62 s on three, parallel runs equal to serial; upgrade and rollback passed). The packages run with three
  passes, the default.
- Not run: one pass on a hosted runner or in a package; the M4.

## Not verified

- **The M4.** Every time above is from a two-core Linux VM; only the proportions carry over. What the ten cores do
  with two parallel jobs is unknown.
- Windows keeps PyPI's RawPy and one thread for X-Trans; one pass would roughly halve its develop too (not measured
  there).
- One pass at high ISO.

## Open decisions (owner)

1. Accept one pass as the default? If yes, the follow-up is: make it the default for every full-size X-Trans develop
   (window at 100 % and export stay identical to each other), add it to `same_scene.decode_digest` so recipes fitted
   on a three-pass frame are refitted, a line in the changelog, and a hosted run.
2. Whether stage 2 may change pixels within the size measured for independent tiles.

## Rollback

Unset `TONERELAY_XTRANS_PASSES` (the default), or revert the branch commits. No catalog, recipe or settings format
changed.

## 2.8 (2026-12-24): one pass is the default

The owner accepted one pass as the default ("X-Trans 一次運算設為預設": 好). Since `feature/onepass-jpeg100-2.8`:

- `libraw_threads.xtrans_passes()` returns 1 unless `TONERELAY_XTRANS_PASSES=3`.
- The switch 運算 › 富士 RAW 快速顯影 (and the same box in the preferences) is on by default and is kept under the new
  key `raw/xtrans_one_pass`. The trial builds' key `raw/xtrans_fast` is no longer read: there "never chosen" and
  "switched off" were the same value.
- Pixels: every full-size X-Trans develop (the 100 % view, export, batch) of every photo changes by the measured
  difference above (50.6 to 63.9 dB against three passes on the owner's eight photos). Previews are half-size
  develops and do not change. Bayer files do not change. Switching the menu item off gives the former pixels
  bit for bit (`tests/test_raw_export_speed25.py`: three passes equal the call without the switch).
- Tests: `tests/test_raw_export_speed25.py` (11, with the full-size develops of the public X-T5 sample) and
  `tests/test_xtrans_fast_switch25.py` (7) were changed to hold the new default.
- Not measured again here: the timings above stand. Not run yet at the time of writing: a hosted runner, a package,
  the M4.
- The number of passes is deliberately NOT part of `same_scene.decode_digest` (stage 1 had listed that as a
  follow-up). A same-scene match is a colour table fitted to the picture as a whole, on frames that are mostly
  half-size develops, which the passes do not touch; the full-size difference is a few codes at single pixels near
  edges. Adding it would switch every stored match of an X-Trans photo off as "decode-changed" for no gain.
