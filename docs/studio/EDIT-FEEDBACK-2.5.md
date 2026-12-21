# Owner feedback on the workspace build · Studio 2.5

Branch `feature/workspaces-presets-2.5`, on top of `dbe7f77` (the workspace and preset browser work, verified in
Actions run 50662705361). Owner: Claude (2026-12-21). Not merged, not released; version unchanged.

The owner tried the run 50662705361 build and sent seven points (2026-12-21 09:21 and 09:39, Asia/Taipei).

| # | Owner's point | Finding | Change |
|---|---|---|---|
| 1 | 暖度偏移 and 色調 sliders are not the same length | The warmth value box was 70 px wide, every other one 54 | One value column for every slider (`Knob.VALUE_WIDTH` = 58). Warmth is shown to 0.01 (the slider keeps 0.001) |
| 2 | Group the parameters like Lightroom | The page followed Lightroom Classic (基本, 色調曲線, 混色器, 顏色分級, 細節, 效果) | The categories of Lightroom's cloud edit panel: 設定檔, 亮度 (with 曲線 inside), 顏色 (white balance, vibrance, saturation, with 混色器 and 顏色分級 inside), 效果, 細節, then 遮罩 |
| 3 | A double-click in the grid sometimes does not open the photo | Reproduced one way: the list is rebuilt between the two clicks (added photos arrive, a filter refreshes) and Qt drops the double-click because its pressed index is gone. Not reproduced: plain double-clicks, tiles cut by the edge, thumbnails arriving, 260 photos | The grid opens the photo that was pressed, by the photo object, not through Qt's index. Return / Enter unchanged |
| 4 | Preset preview on the photo by hovering, without a click | — | Pointer on a thumbnail shows that look on the photo after 70 ms; leaving the grid, the page or the photo ends it. Nothing is applied, selected or put in history. Checkbox to switch it off (stored) |
| 5 | Grid / photo / compare as in the simple workspace on both sides; open on 效果 | The header switch was simple-only; the view started on 比較 | The header switch is in both workspaces (the footer's grid button is hidden); a photo opens on the edited view |
| 6 | Set the width and strength of the artificial lights (頂部光柱, 舞台聚光燈) by hand; by slider or by dragging the width line | The slider named 光束寬度 does not change a beam's width: measured 0.0 % picture change in five modes, and at most the streak pattern in the two lamp modes. A top column's width is cut by its coverage angle *and* by its source size, so widening one alone stops near 60 px of 600 | 光柱寬度 (one control: % of the frame diagonal for a column, opening angle for a cone), 照射強度, 邊緣柔和 at the top of the panel; the beam's two edge lines on the photo can be dragged anywhere along their length (square grip at the end, sideways-arrow pointer). The old slider is named 光紋寬度 |
| 7 | A reset in every category that resets only that category | Category resets existed only as a double-click on the title, with no visible control; 重設細部調色 also cleared Lens Blur, Creative Rays, lights and bloom | 重設 on every category header (設定檔, 亮度, 顏色, 效果, 細節, 遮罩): one undo step, that category only. 重設細部調色 now resets the edit page only. 光學效果 gets its own reset |

## Details

### Edit page (`tone_relay/desktop.py` `_fine_panel`, `tone_relay/panel_widgets.py` `Fold`)

- `fine_folds` keys, in order: `profile, light, curve, color, mixer, grading, effects, detail, mask`.
  `fine_parents = {'curve': 'light', 'mixer': 'color', 'grading': 'color'}`. The former `basic` is gone; tool search
  "exposure" opens `light`, and opening a sub-category opens its category.
- What each category owns is one table, `MainWindow.GRADE_GROUPS`; the resets and 重設細部調色 read it, so a field
  belongs to exactly one category. `texture / clarity / dehaze` moved from 基本 › 外觀 to 效果; `vibrance / saturation`
  to 顏色 — as in the cloud edit panel.
- Sub-categories (曲線, 混色器, 顏色分級, 白平衡) keep the double-click reset and show no button: the owner asked
  for the control on the big categories.
- No setting, catalogue or edit-format change. `panel/basic` in a user's settings is simply no longer read.

### Creative Rays (`tone_relay/creative_rays/__init__.py`, `tone_relay/creative_rays_panel.py`)

- No change in `core/`. `beam_width_fields(light, value)` returns ordinary `Light` fields:
  cone (divergence ≥ .5, the engine's own split): `spread = value` (2–160°);
  column: `spread = 1.8 × value`, `source_size = spread × .08 / 18` (the top-column preset's own proportion), so
  the presets are exactly 10 % and 30° and opening the panel changes nothing.
- Measured on a flat grey 360 × 240 / 450 × 300 frame, columns lit at 70 % height:
  top column at 4 / 10 / 25 / 50 / 100 % → 28 / 57 / 131 / 270 / 450 of 450; stage at 8 / 30 / 60 / 100 / 160° →
  13 / 75 / 141 / 198 / 273.
- The coverage-angle slider is hidden for a lamp (the width replaces it). Other light modes are unchanged.
- Limit: with a very wide column the automatic strength keeps the perceived brightness, so the beam does not get
  brighter as it widens; 照射強度 is the control for that.

### Double-click

- The owner's "sometimes" may have another cause that was not found. The change removes the dependence on Qt's
  internal pressed index altogether, which covers every case where that state is lost; if it still happens, what
  was being done at the moment (adding photos, filtering, scrolling) is the next clue.

## Files

| File | Change |
|---|---|
| `tone_relay/widgets.py` | `Knob.VALUE_WIDTH` |
| `tone_relay/panel_widgets.py`, `tone_relay/workspace_style.py` | `Fold`: header reset button, nested sections |
| `tone_relay/desktop.py` | edit page regrouped; `GRADE_GROUPS`, `_reset_grade_group`; `_open_from_gallery`; hover preview (`_film_hovered`, `_film_hover_show`, `_film_hover_end`, `_hover_film`); header switch in both workspaces; default view; classic header may drop the model library button |
| `tone_relay/creative_rays/__init__.py` | `has_beam_width`, `beam_kind`, `beam_width`, `beam_width_fields` |
| `tone_relay/creative_rays_panel.py` | 照射 section, width slider, edge softness, edge-line dragging (`_hit`, `_beam_edges`) |
| `tone_relay/ui_strings.json` | English and Simplified Chinese for the new text |
| `tests/test_edit_feedback25.py` | new, 15 tests |
| `tests/test_ui24_beta2.py`, `tests/test_workspaces25.py` | section order; header switch in both workspaces |

## Verification

Local (2 cores, no GPU; one module per process):

- Unit suite: 475 tests in 56 modules, all passed, none skipped (460 before + 15 new).
- `tests/qt_smoke.py`, `tests/color22_smoke.py`, `tests/removal23_smoke.py`: passed.
- The packaged workspace exercise (`tests/workspace23_smoke.py`) from source, plain / styled / wide font: passed in
  both workspaces.
- The three interface modules in one process (as the hosted test job runs them) and with a font as wide as the
  Windows runner's: 31 tests passed.
- `scripts/audit_sources.py`: passed.
- Looked at: screenshots of the regrouped edit page, both lamps with their edge lines and grips, the preset hover,
  the classic workspace with the header switch.

Hosted (`beta-24.yml`, artifacts only): run 50714715214 on `7a0a496`.

| | Apple silicon | Windows x64 | Mac Intel |
|---|---|---|---|
| Unit suite (475 tests, one process) | passed | passed | passed |
| Package built, downloaded, verified in a fresh directory | passed | **failed, then passed on a re-run of that job** | passed |
| Workspace exercise inside the package (both workspaces, three languages) | passed | passed (both attempts) | passed |
| Hang sequence: longest interface stall / time to the Lens Blur preview | 0.0 s / 11.5 s | 1.25 s / 18.1 s, re-run 1.03 s / 15.5 s | 0.93 s / 11.2 s |
| Stalls over 0.75 s in all packaged checks | 2 (0.85 s, 0.75 s, both while a photo loads) | 3 (re-run) | 8 |
| LaMa first-use session creation (limit 15 s) | 2.8 s | **17.7 s**, re-run 13.0 s | 5.5 s |

`ubuntu-24.04`: unit suite passed. Artifacts (30 days, to 2027-01-20): `ToneRelay-2.5.0-dev.1-Mac_AppleSilicon`,
`-Windows_x64` (two: the later one, 03:30 UTC, is the verified one), `-Mac_Intel`, `-Source`.

The Windows failure is the open finding of `LENS-UI-HANG-2.5.md`, not this change: creating the LaMa session
holds the interpreter lock, and on that runner it has measured 14.4, 9.1, 17.7 and 13.0 s across four runs
against a 15 s limit. The limit was not changed; the job was run again and both results are recorded. Until
the model is loaded outside the interface's interpreter, this check will fail on a slow Windows run.

Earlier runs of this work:

| Run | Commit | Result |
|---|---|---|
| 50711990575 | `7609794` | `test (windows-2022)`: the minimum-window test's "room again" step gave the complete English classic header 1700 px; with that runner's font it needs about that much (measured locally 1625–1699 px at a matching font width). Test fixed |
| 50713413595 | `e1f178f` | `test (windows-2022)`: a new test's temp folder could not be removed (a photo still held); cleanup now as in the other window tests. `test (ubuntu-24.04)`: the QA fixture download timed out three times, tests did not run |

Not verified: a real Mac or Windows display and pointer (the tests deliver pointer events to the widgets on the
offscreen renderer); hover-preview latency on the M4; real M4 and RTX 3080 hardware. Local Creative Rays runs had
no depth model (the beam is solved without occlusion there).

## Reproduce

```
python -m unittest tests.test_edit_feedback25 tests.test_workspaces25 tests.test_ui24_beta2
```

Rollback: revert the commits after `dbe7f77`. No migration.
