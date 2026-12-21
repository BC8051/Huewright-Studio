# Two workspaces and the profile / preset browser · Studio 2.5

Branch `feature/workspaces-presets-2.5`, from `fix/2.5-lens-ui-hang` @ `3f83f27` (= smooth drag + package
verification + interface-hang work). Owner: Claude (2026-12-21). Not merged, not released; version unchanged
(`2.5.0-dev.1 · Build 20490`).

## Request and decisions

Owner, 2026-12-21:

1. A more professional interface, arranged like the cloud edition of Lightroom rather than Lightroom Classic.
2. A switch between the two arrangements, because people have different habits.
3. Profiles and presets (`.xmp`, `.cube`), organised the way Lightroom's panel is.

Answers to the design proposal (private Design artifact with three screens): direction approved; the default
workspace is the simple one; `.xmp` presets may be expanded to sliders.

Boundary, stated to the owner and unchanged from the master handoff: the interface is ToneRelay's own drawing —
own icons, own colours, own wording. It follows the same *arrangement and workflow*; it is not a copy of either
Lightroom's appearance or assets.

## What changed

### Workspaces (`tone_relay/workspace.py`, `tone_relay/desktop.py`)

| | Simple (default) | Classic (the 2.4 layout) |
|---|---|---|
| Tools | rail on the right edge, one panel at a time; the open tool's button puts the panel away | tab row under the header |
| Photo sources | rail on the left edge: grid, folders, filter, model library | folder panel open on the left |
| Grid / one photo / compare | grouped buttons in the header | grouped buttons in the header (since the owner's feedback of 12-21; see `EDIT-FEEDBACK-2.5.md`) |
| Rating and tag filter | behind the rail's filter button (always shown in the grid) | always shown |
| Starts on | the edit tools | colour match, as before |

- Switch: 簡潔 / 經典 at the top right, 檢視 › 工作區, `Ctrl+Alt+1` / `Ctrl+Alt+2`. The choice is stored
  (`workspace/mode`); each workspace remembers whether its folder panel is open (`workspace/<mode>/folders`).
- Both drive the same eight pages, the same settings and the same edits: the rail buttons and the classic tabs are
  two views of one selection, so switching keeps the open tool, the photo, the preview and the undo history.
- The rail's nine tools: 編輯, 預設集, 追色, 人像, 移除, 遮罩 (opens the mask section of the edit page), 光學, 模糊, 光束.
  Tooltips carry the full names.
- Header at the minimum window (1030 × 670): a window too narrow for everything drops, in this order, the "工作區"
  caption, the name beside the logo, the header's undo / redo, batch export and tool search (those three stay in
  the menus with their shortcuts) before any control is squeezed. The view switch, the workspace switch and
  export always stay. English needs about 200 px more than Chinese and Windows' fonts are wider than the Mac's
  (run 50658833670 failed on Windows with only the first two stages); tested in three languages × two workspaces,
  also with button text at 19 px instead of 13 px.
- Focus view in the simple workspace is 檢視 › 專注檢視 (`Ctrl+Alt+F`); its button lives in the classic tab row.

### Profiles and presets (page 3; classic tab renamed 底片模擬 → 預設集)

- Source switch: 全部 / 內建底片 / 我的匯入. Search and the category list work inside the chosen source.
- A grid of previews instead of a text list. Each preview is the **current photo** with that look
  (`tone_relay/presets.py`: 88 × 58, computed 24 at a time on a worker, starting with the rows in view, redone
  when the photo changes; a neutral chart when no photo is open).
- Import: 匯入檔案…, 匯入資料夾… (sub-folders included, up to 2000 files), or drop files / folders on the page.
  After an import the page shows 我的匯入.
- 展開成滑桿: an `.xmp` preset made of slider values can be written to the edit sliders (one undo step). Only what
  the preset sets is changed. If the same preset was applied as a fixed look, that look is taken off so it is not
  counted twice. Disabled for `.cube`, for `.xmp` with a colour table, and for the built-in films — those are one
  fixed look.
- `FilmPreset.settings` (new, in memory only) carries the slider values of an expandable preset. The catalogue,
  the edit format and exported files are unchanged.

### Limits (state these whenever the feature is described)

- The `.xmp` translation is ToneRelay's own mapping of the file's values (exposure, contrast, highlights, shadows,
  whites, blacks, white balance, vibrance, saturation, point curves, HSL, colour grading / split toning, grain,
  vignette, black-and-white). It is close in intent. It is **not** the same arithmetic as Lightroom, so the result
  is not identical to what Lightroom shows for the same preset.
- Not translated: masks and local adjustments, lens corrections, calibration, sharpening and noise reduction,
  camera-specific profiles. They are ignored without a message.
- An `.xmp` that refers to a colour table stored elsewhere is refused with a message; `.dcp` is not supported.
- Imported files are the owner's or third parties' property: they are copied to the user data folder, never into
  the repository, a package or an Actions artifact.

## Files

| File | Change |
|---|---|
| `tone_relay/workspace.py` | new: modes, rail entries, own stroke icons, `Rail`, `RailButton`, style |
| `tone_relay/presets.py` | new: `preset_sample`, `preset_preview`, `expand_preset` |
| `tone_relay/film.py` | `FilmPreset.settings` / `.expandable`; `_read_xmp` also returns the slider values; `preset_files` |
| `tone_relay/desktop.py` | header groups, rails, `_set_workspace_mode`, `_apply_workspace_mode`, `_rail_tool`, `_view_chosen`, `_fit_header`; preset page rebuilt (`_start_film_thumbs`, `_import_film_folder`, `_preset_drop`, `_expand_preset`) |
| `tone_relay/tool_search.py` | the film entry is named 設定檔與預設集 |
| `tone_relay/ui_strings.json` | English and Simplified Chinese for every new text; the import message is matched before the general "{count} 款預設" pattern |
| `tests/test_workspaces25.py` | new, 9 tests |
| `tests/test_ui24_beta2.py` | pinned to the classic workspace (it describes the 2.4 layout) |
| `tests/workspace23_smoke.py` | the packaged exercise runs in both workspaces and checks the minimum window in three languages |

## Verification

Local (2 cores, no GPU; one module per process):

- Unit suite: 460 tests in 55 modules, all passed, none skipped (451 before this branch + 9 new).
- `tests/qt_smoke.py`, `tests/color22_smoke.py`, `tests/removal23_smoke.py`: passed with the simple workspace as
  the default.
- `tests/workspace23_smoke.py` (the exercise the packaged check runs), driven from source with and without the
  application style: passed in the classic and the simple workspace.
- `scripts/audit_sources.py`: passed.
- Looked at: offscreen screenshots of the simple edit view, the preset grid (built-in and imported), the classic
  workspace, and English at the minimum window.

`tests/test_workspaces25.py` covers: simple is the default and classic is one click away; every rail button opens
its page and the classic tab follows; the open tool's button toggles the panel; the choice and each workspace's
folder state survive a restart; the header view switch drives and follows grid / one photo / compare; the minimum
window fits in three languages and both workspaces and every rail label fits its button; folder search finds
`.cube` / `.xmp` only; an `.xmp` slider preset is expandable and a table profile, a `.cube` and a built-in film are
not; expansion writes only what the preset sets; previews differ from an identity look; a dropped folder imports
three presets, shows 我的匯入 and fills their previews; expansion sets the sliders, is one undo step, and takes a
previously applied fixed look off.

Hosted (`beta-24.yml`, artifacts only):

Run 50662705361 on `65a58e6` — all 7 jobs passed.

| | Apple silicon | Windows x64 | Mac Intel |
|---|---|---|---|
| Unit suite (460 tests, one process) | passed (`macos-15`) | passed (`windows-2022`) | passed (`macos-15-intel`) |
| Package built, downloaded, verified in a fresh directory | passed | passed | passed |
| Workspace exercise inside the package, classic and simple, three languages at the minimum window | passed | passed | passed |
| Owner's hang sequence: longest interface stall / time to the Lens Blur preview | 0.0 s / 8.1 s | 0.78 s / 10.8 s | 0.91 s / 13.6 s |
| Stalls over 0.75 s in all packaged checks | 0 | 3 | 8 |
| LaMa first-use session creation (open finding of `LENS-UI-HANG-2.5.md`, unchanged) | 2.0 s | 9.1 s | 5.4 s |

Also `ubuntu-24.04`: unit suite passed. Artifacts (30 days, to 2027-01-19): `ToneRelay-2.5.0-dev.1-Mac_AppleSilicon`,
`-Windows_x64`, `-Mac_Intel`, `-Source`.

Three earlier runs failed in `test (windows-2022)` only, each on the new minimum-window test; the build jobs did
not start:

| Run | Commit | Failure | Cause and fix |
|---|---|---|---|
| 50658833670 | `6bfd5fe` | search button 148 < 182 px, English, simple | header had two droppable items; now five |
| 50660007739 | `0c7e657` | search button 162 < 182 px | a style `min-width` becomes the widget's minimum, and a layout shrinks a widget to it whatever its text needs; the fit now counts each visible item's text width |
| 50660962155 | `bc5532f` | rail name "Presets" 77 > 56 px | that runner's offscreen renderer has no proportional font (every letter as wide as an M); rail names now shrink 11 → 9 px and then shorten |

The Windows runner's font is not what a Windows user sees, so these runs say the layout holds with very wide text;
they do not say what the header drops on a real Windows display. The rail-name test requires whole names at 11 px
only where the font is proportional: checked on this workspace's Linux (three languages); the hosted logs do not
print the line on success, so which hosted runners checked it is not recorded.

Not verified: appearance on a real Mac or Windows display (the screenshots are from the offscreen Linux renderer);
real M4 and RTX 3080 hardware.

## Reproduce

```
python -m unittest tests.test_workspaces25 tests.test_ui24_beta2
python tests/qt_smoke.py
```

Rollback: revert the branch commits. No settings migration is needed: `workspace/mode` and
`workspace/<mode>/folders` are ignored by older builds.
