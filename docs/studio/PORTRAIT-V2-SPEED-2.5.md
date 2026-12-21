# Portrait V2: sharp drags, fast settle, masks · Studio 2.5

Branch `feature/workspaces-presets-2.5`, on top of `2e25634`. Owner: Claude (2026-12-21). Not merged, not
released; version unchanged. Portrait V2 stays a research feature (off in public builds, models not bundled).

## Owner's report (2026-12-21 16:38, on the run 50714715214 Mac build)

1. While a V2 slider is dragged the picture "collapses" to something like 144p.
2. After dragging face shape it takes half a minute to a minute before the picture is done.
3. V2 should show masks as the first-generation tool does: where the person is, where the hair is, and so on.

## What was measured before any change

Linux, 2 cores, no GPU; the bundled public-domain portrait enlarged to 6000 × 6000 (24 MP); real window.
`/home/…` scripts are not in the repository; the numbers are reproduced by `tests/test_portrait_v2_speed25.py`
in counts (how often each model runs), not in seconds.

| | Measured |
|---|---|
| Drag frame | 520 × 520 px, whatever the photo and the view. On a 1684 × 1101 canvas at 2× that is 0.24 source px per device px |
| One V2 drag frame, face | 152 ms at 520 px, 170 ms at 1040 px, 182 ms at 1560 px: the time is in building the fields and in work on the analysis frame, not in the pixels. The small frame bought nothing |
| First face edit, window that needs no full-size frame | 45–53 s: analysis 5–6 s, matting network and refinement 12–16 s, background repair (LaMa) 3 windows 27–30 s |
| First face edit, Retina-sized window | **93.6 s**: all of the above for the 1560 px preview (38.6 s), then **again** for the full-size frame: analysis 5.2 s, matte 28.5 s, repair 13.8 s |
| Same slider again / another face slider | 0.5 s preview, 1.8 s with the full-size frame |
| A body slider after that (new region) | 14.7 s preview (two more repair windows) |
| Matte for the full-size frame | 28.7 s, of which 7.9 s network and 18.7 s growing / shrinking / blurring the instance mask with a 140 px disc on a 4096 px grid |

## Causes and changes

| # | Cause | Change |
|---|---|---|
| 1 | A portrait drag fell back to 2.4.0's 520 px renderer (the 2.5 smooth-drag work covered colour and effects only) | The settled render keeps its frame from before V2 (`PreviewRenderer.base_v2`); a V2 drag applies V2 to that at the preview's own size (`_live_plan`). No model runs in a drag |
| 1 | Each drag frame walked the whole analysis frame | `layer.composite` works in the box around the fields (they are zero outside it): same pixels, measured identical. A drag reuses the fields of the controls that are not moving and the skin result, and takes the photo's matte, plate and repaired windows when they exist |
| 2 | The preview and the full-size frame each kept their own analysis, matte and repaired background | One per photo (`Analysis.probabilities / mattes / opacity / plates`). The full-size pass looks the photo up by the editor's frame (`origin`). The matting network's output is kept per person; a matte is refined per frame size from it |
| 2 | The matte's grow / shrink / blur ran on the full matte grid | On a reduced grid above a radius of 32 px (`matting.GRID_RADIUS`), conservative for thin parts |
| 2 | Everything ran inside the first settled preview after the first drag | `prepare` runs analysis and matting on a worker when the V2 tab is opened on a photo (or a photo with V2 edits is opened) |
| 2 | The preview waited for the background repair | Interactive renders pass `defer=True`: the edit is shown over the smooth estimate at once; `repair_background` runs on a worker after the sharp frame, and the picture is rendered again when it is there (`REPAIRS` marks older frames out of date). Export and batch do not defer |
| 3 | 顯示遮罩 on the V2 tab asked the first-generation detector | On the V2 tab the list is V2's: 人物, 頭髮, 皮膚, 衣物, 骨架與塑形定位, 待去雜毛 (`studio.mask_layer`); on the other tabs it is the first-generation tool's five, unchanged |

## After (same machine, same photo, Retina-sized window)

| | Before | After |
|---|---|---|
| Drag frame size | 520 px | 1560 px (the settled preview's) |
| One drag frame, face only | 152–182 ms | about 100 ms |
| One drag frame, face + waist + skin all set | 254–378 ms | about 220 ms |
| First face edit: edit on screen | 93.6 s (with everything else) | **0.2 s** |
| First face edit: sharp full-size frame | 93.6 s | **1.9 s** |
| First face edit: repaired background in place | 93.6 s | 32 s, on a worker, picture updates by itself |
| Same slider again / another face slider: sharp | 1.8 s | 1.2 s |
| A body slider (new region): edit / sharp / repaired | 14.7 s for the preview alone | 0.5 s / 2.3 s / 20 s on a worker |
| Opening the V2 tab on a photo | nothing | 15.6 s on a worker (analysis 4.7 s, matting 10.8 s) |
| Matte for the full-size frame | 28.7 s | 0.75 s (from the kept network output) |

The M4 was not measured. The owner's "half a minute to a minute" matches the first edit of a photo in the
Before column on a faster machine; whether every later edit was also that slow there is not known.

## What is not exact any more, and by how much

| | Measured |
|---|---|
| Reduced-grid matte against the exact one, three photos, matte 2048–4096 px | mean difference 0.00001–0.00012 of 1, maximum 0.012–0.035, no pixel above 0.1. **This also changes exported V2 results by that much** |
| Box-limited compositing against whole-frame | identical (0 of 255), face and body edits |
| Drag frame against the settled frame of the same size, once the photo is prepared | mean 0.015–0.023 of 255, maximum 5–14 (bilinear against bicubic resampling) |
| Full-size on-screen frame | uses the analysis of the 1560 px editor frame. Export analyses the frame it writes, as before, so the two can differ slightly; they also did before |
| Between "edit on screen" and "repaired" | the strip the person moved away from is the smooth estimate; it sharpens when the repair lands |

## Limits and open points

- Background repair still costs about 7 s per 512 px window on 2 cores and still creates its session with the
  interpreter lock held (the open finding of `LENS-UI-HANG-2.5.md`). It no longer delays the edit, but the
  interface can still stop for seconds the first time it runs.
- Preparation uses the matting network (gigabytes while it runs) as soon as the V2 tab is opened.
- A drag with a whole-body region and skin set is about 220 ms a frame on 2 cores.
- Masks are drawn where things are in the unedited photo; they do not follow a V2 reshape in the edited view.
  待去雜毛 shows only after a settled render has looked for strands.
- The first-generation tool's 偵測主要人物 button and status line are still shown above the V2 tab.
- Not verified: the M4, a real Retina display, Windows hardware, how the repaired strip looks on the owner's photos.

## Files

| File | Change |
|---|---|
| `tone_relay/portrait_v2/studio.py` | per-photo caches on `Analysis`; `_matte`, `prepare`, `prepared`, `repair_background`, `REPAIRS`, `MASKS`, `mask_layer`; `apply(defer=, info=)`; drag caches |
| `tone_relay/portrait_v2/layer.py` | `composite(opacity=, defer=, only_plate=, cached_only=)`, box-limited analysis stage, `merged`; `refine(waiting=)` |
| `tone_relay/portrait_v2/matting.py` | `build(probabilities=)`; reduced-grid `band` in `combine` |
| `tone_relay/preview.py` | `BaseFrame.live_v2`, `base_v2`, `defer_v2`, `v2_waiting`, shared analysis by `origin` |
| `tone_relay/desktop.py` | V2 drag plan; `_portrait_v2_prepare`, `_portrait_v2_repair`; `_refresh_mask_v2`, `_fill_mask_picker` |
| `tone_relay/portrait_v2_panel.py`, `tone_relay/ui_strings.json` | status text; translations |
| `tests/test_portrait_v2_speed25.py` | new, 9 tests (models required; skipped without them) |

## Verification

Local (2 cores, no GPU; one module per process; research models staged):

- Unit suite: 484 tests in 57 modules, all passed, none skipped (475 before + 9 new).
- `tests/qt_smoke.py`, `tests/color22_smoke.py`, `tests/removal23_smoke.py`: passed.
- `scripts/audit_sources.py`: passed.
- Looked at: screenshots of the V2 masks (hair, pose) on the bundled portrait.
- Peak memory of the Portrait V2 test group in one process: 4.81 GB before, 5.98 GB with the new module (the
  window tests leave about 0.3 GB each behind, as the existing ones do; the new module runs the real matting
  network once).

`tests/test_portrait_v2_speed25.py` covers: one analysis, one matting run and one set of repaired windows serve
a 640 px and a 1920 px frame of the same photo, and the larger frame gets the finer matte; the reduced-grid matte
against the exact one; deferred repair, `repair_background`, and equality with a render that waits; a drag frame
runs no model, matches the settled frame once prepared, and keeps the fields of controls that do not move;
box-limited compositing equals whole-frame; every mask kind; in the window: preparation starts with the tab,
drag frames have the preview's size, the edit is one undo step, repair follows on a worker and nothing runs twice;
the full-size renderer reuses the preview's analysis, matte and repair; the mask list switches with the tab;
nothing starts without the models.

Hosted (`beta-24.yml`, artifacts only): run 50780557502 on `9dcafee` — all 7 jobs passed, first attempt.

| | Apple silicon | Windows x64 | Mac Intel | Linux |
|---|---|---|---|---|
| Unit suite, 484 tests in one process | passed, 489 s | passed, 482 s | passed, 782 s | passed, 203 s |
| The test's full-size V2 frame (1760 px, analysis, matte and repair reused) | 0.3 s | 0.3 s | 0.4 s | 0.1 s |
| Package built, downloaded, verified in a fresh directory | passed | passed | passed | — |
| Workspace exercise inside the package | passed | passed | passed | — |
| Hang sequence: longest interface stall / time to the Lens Blur preview | 0.0 s / 12.1 s | 0.9 s / 15.3 s | 0.97 s / 17.9 s | — |
| LaMa first-use session creation (limit 15 s) | 3.0 s | 13.1 s | 5.9 s | — |

Artifacts (30 days, to 2027-01-20): `ToneRelay-2.5.0-dev.1-Mac_AppleSilicon`, `-Windows_x64`, `-Mac_Intel`, `-Source`.
The packaged checks do not exercise Portrait V2 (its models are not in the package); V2 is covered by the unit
suite, which has the research models on all four runners.

Earlier runs of this work, all stopped in the test job:

| Run | Commit | Result |
|---|---|---|
| 50773340884 | `886d8a4` | `test (windows-2022)`: the unit process ended after 310 s without a report |
| 50775486446 | `f55da8e` | same; the new annotation named the test: `Editor.test_masks_on_the_v2_tab` read `constBits()` of a temporary `QImage` (freed memory). A test error, fixed in the test |
| 50777557181 | `d3a8ecc` | Windows passed. `test (macos-15-intel)` was cut off by the harness's default 600 s limit (510 s before this day's 24 new tests); the three workflows of this line now pass `--timeout 1200` |

"Interface thread held for 35 s" lines in those logs are not stalls of the application: in a one-process run they
come from windows that earlier tests left open and measure the window-less tests in between.

## Reproduce

```
TONERELAY_PORTRAIT_V2_RESEARCH=1 TONERELAY_PORTRAIT_V2_MODELS=<models> python -m unittest tests.test_portrait_v2_speed25
```

Rollback: revert the commits after `2e25634`. No format or settings change.
