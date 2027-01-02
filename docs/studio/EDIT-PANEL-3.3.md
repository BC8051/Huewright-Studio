# Huewright Studio 3.3 — edit panel (branch `feature/3.3-edit-panel`)

Sub-agent "edit-panel", 2027-01-02. Base `integration/3.3` @ `dea2fbb`. PLAN.md section A, four items, each a pushed checkpoint.

## 給擁有者的摘要

1. **重設所有設定**：原本的「還原原始設定」改名（繁中、簡中、英文），底片條、格狀檢視之外，在大照片上按右鍵也有。裁切一起重設；按一次復原就全部回來。星等、旗標、標籤不會被動到。選了多張時選單會寫「重設所有設定（3 張）」，一次重設所選的全部。
2. **筆刷像 Lightroom**：拿著筆刷時，滾輪在照片上是筆刷大小，Shift＋滾輪是羽化，Ctrl／⌘＋滾輪仍是縮放；沒拿筆刷時滾輪照舊縮放。`[` `]` 調大小、Shift＋`[` `]` 調羽化，現在每一種筆刷都有效：遮罩筆刷、人像頁的九種筆刷、AI 移除的筆刷、鏡頭模糊的清晰／模糊／擦除筆刷。Mac 觸控板兩指滑動仍是移動照片；Windows 觸控板兩指滑動分不出來，會當成滾輪（改大小）。
3. **顯影風格搬到「設定檔」**：最上面是「顯影與自適應色彩」（顯影風格、自適應強度），下面是「底片與匯入的設定檔」，兩者照舊疊加。只有位置變了：同樣的設定，記錄和畫面逐位元相同。JPEG／HEIF／TIFF 會停用並寫出原因。依您 12:09 的決定：「設定檔」的重設會連顯影風格一起重設，「細節」的重設不再動顯影風格；「重設細部調色」照舊。
4. **3.2 的小尾巴**：光學擴散的範圍在英文不再顯示 "Fit"（中文由「全圖」改為「整張照片」，英文 Whole Photo）；1030×670 最小視窗下，照片下方的篩選列（已編輯與未編輯、標籤篩選）和英文的設定檔選單不再被切到。**還沒解決**：英文編輯頁 23 px 的橫向捲動，來源是舊遮罩區的「加入／減去／相交／移除組成」那一列，遮罩頁正在重做，留給整合後再量。

## 1. 重設所有設定 (`37ed43f`)

- `desktop.RESET_PHOTO_TITLE`, the message after it, `ui_strings.json` (en "Reset All Settings", zh-Hans 「重置所有设置」).
- `eye_view.canvas_menu`: the same `reset_photo_action` after a separator (3 lines). It acts on the selected photos, as on the strip; its text names the count.
- Nothing of `_reset_selected_photos` changed: it already reset the crop and the geometry (`EditSettings().changes()`), in one history entry.
- Rating, flag and label stay (asserted: `CatalogMark(4, '紅', 1)` before and after, and after undo).

## 2. Brushes (`3451eab`), new module `tone_relay/brush_wheel.py`

| Brush | Size | Feather | Note |
|---|---|---|---|
| Mask brush (遮罩 › 筆刷 › 塗抹, `canvas.brush == 'light'`) | 筆刷大小 | 羽化 of the brush component | the feather is in the photo's record: one turn of the wheel = ONE history step (recorded 450 ms after the last notch, or by the next edit/undo) |
| Portrait brushes (人像 › 筆刷: AI 污點移除, 去雜毛保護, 修復, 仿製, 去紅眼, 提亮, 壓暗, 牙齒美白, 液化) | 筆刷半徑 | none: Shift+wheel does nothing | |
| AI 移除, form 筆刷 (not 矩形框選 / 套索: there the wheel zooms) | 筆刷半徑 | 向內羽化, only while 遮罩選項 is open (the slider is hidden otherwise; the key did the same before) | |
| 鏡頭模糊 › 清晰 / 模糊 / 擦除 (not 範圍) | 筆刷大小 | 羽化 | |

換天空's 補天空 and 只修一個人 point at places with a click: no brush, nothing to size.

- `Canvas.wheelEvent` (widgets.py, +4 lines): order is: a held light handle, `touchpad.slide` (Mac two fingers move the photo), then — without Ctrl/Cmd — `canvas.wheel_tool(event)`, then the zoom as before. Fine wheels add up to notches; a sideways delta (macOS reports Shift+wheel so) counts.
- `shortcuts._brush_size/_brush_feather` ask `brush_wheel` first and fall back to what they did.
- Size step: 12 % of the size (what `[` `]` did since 2.8), at least one slider step. No history step for a size.
- Windows: a two-finger slide cannot be told from a wheel (touchpad.py) and changes the size. Documented in the three quick-start texts.

## 3. The RAW look in 設定檔 (`ef27bca`, resets `ee1a065`)

- `desktop._look_controls(group)`: the block that built `look_combo` and `adaptive_knob` moved unchanged from 細節 › 顯影 into a method called before `_profile_controls`; two `SubHead`s; a new `look_note` (why it is disabled). 細節 keeps 顯影 (camera note, lens correction, sharpening, noise). `noise_knobs['adaptive']` is still that knob.
- Tool search: new entry `look` (顯影風格與自適應色彩) opens the fold 設定檔; those words left the entry `denoise`. Ctrl+4 unchanged.
- **Before/after**: the same script (look and strength, an imported .cube profile and its amount, set through the panel's controls on a synthetic RAW of `tests/synthetic_raw301.py`) run on `3451eab` (before the move) and on `ef27bca`: the SHA-256 of the stored record, of the developed frame and of the preview are equal in all four cases (first 16 digits; this machine, Linux aarch64):

| look / strength / amount | record | developed | preview |
|---|---|---|---|
| adaptive/140/60 | `49360ed6ee586701` | `fdaa15357cf6e9da` | `e725b84a3a8a04f9` |
| adaptive/35/100 | `5afffa178669689d` | `faf306c00bab06a6` | `a9acb2233850c320` |
| jpeg | `2c5bd61645d8e8cc` | `8f427c3ed6065ed6` | `3a712cb72d59049e` |
| scene_soft/0/80 | `6e6c9678e8fa5e44` | `062baca4766d4bbb` | `e39a09479d35f78b` |

  In the repository the test `LookInTheProfileFold.test_records_and_pixels_are_what_the_settings_alone_give` asserts the same thing in a way that holds on every system: the panel's controls and the plain settings give one record, one developed frame, one preview.
- **Resets** (owner, 2027-01-02 12:09): 設定檔's 重設 = `_reset_profile` (film/profile AND `look`, `adaptive`; one step, title 重設設定檔). 細節's 重設 no longer touches `look`/`adaptive` (`PROFILE_RAW_FIELDS`). 重設細部調色 as before (takes the look). 清除底片效果 and the entry 無 of the list: the film only, as before. `tests/test_noise_sliders25.py` (one assertion) follows.
- Not moved: `camera_note` (whose colours a new camera has) stays under 細節 › 顯影.
- 經典 workspace: since 3.0 there is one edit page (`workspace/mode == 'classic'` is only read to carry the folder panel over), so there is no second place to change.

## 4. Leftovers (`de9abf9`)

- 光學擴散's range and the light's 套用範圍 (`studio_controls._SCOPES`): source text 整張照片 (en "Whole Photo"); the stored values ('' and 'all') are what they were. 全圖 = "Fit" stays for the zoom of 兩張並排.
- `narrow_rows.FitTexts`: the three lists and the tag field of the filter row keep the width their own words need (Qt squeezed them alike); row spacing 4. en: "Filter Tags" (was "Filter by Tag"), "None (original)" (was "None (original rendering)").
- `benchmarks/integration32/looks.py` at 1030 x 670, before -> after: en CUT lines 38 -> 15, zh-Hant 24 -> 8. What is left, unchanged by this branch and not in the plan's list: rail button "Remove" 58 of 60 px (en), 適合視窗 65 of 70 px (zh, with a left panel open), one preset name in the rules window (en), `WORDS en d-return` (a Chinese sentence left in English).
- **Not solved: 23 px sideways on the English edit page.** It appears when a left panel squeezes the right panel to 323 px; the widest row is the old mask fold's 加入 / 減去 / 相交 / 移除組成 (313 px in English). The mask page (agent C) replaces that row: measure again with looks.py after integration.

## Tests

`tests/test_edit_panel33.py` (18 tests; real window, real right click, `QTest.wheelEvent` and key presses on the window):
ResetAllSettings 4, Brushes 6, LookInTheProfileFold 5, Leftovers 3 — all pass here (`QT_QPA_PLATFORM=offscreen PYTHONPATH=tests:.`).

Also run here and passing: test_languages28, test_shortcuts25 (28), test_touchpad32, test_mask_parts28, test_wheel_guard25, test_scene_look28 (13 skipped: RAW samples), test_noise_sliders25 (5 skipped: RAW sample), test_adaptive_look31 (7 skipped), test_lens_panel, test_lens_manual32, test_denoise_detail25, test_narrow_rows32, test_edited_filter28, test_colour_mist_panel32, test_relight2_wiring31, test_eye_view31 (77), test_edit_qa28 (all 14 classes, one class a process).

NOT run / not verified:
- The whole suite (GitHub, qa-28). The tests that need TR_RAW_QA/X-T5.RAF were skipped here, among them the edited assertion in test_noise_sliders25.
- test_seams32 does not load here (test_compare32 removes its Window class without models). test_edit_feedback25: 13 pass, 2 fail here because the bundled films (.npz/.cube) are not on this machine (the failure message names the missing file; not tried on the base commit).
- A real Mac touchpad and Magic Mouse, a real Windows touchpad; Shift+wheel on macOS (tested with a sideways delta, as Qt reports it there).
- 3.2.0 opening a catalogue written by this branch: no new field is written (nothing in edit_state.py changed).

## For the integrator

- Shared files, all small: `widgets.py` (Canvas: `self.wheel_tool = None`, 4 lines in `wheelEvent`); `desktop.py` (imports; `canvas.wheel_tool`; `_light_adjusted` one argument `gesture=getattr(self, 'wheel_gesture', None)`; `_fine_panel`: the look block left 細節, 設定檔 calls `_look_controls`; `_sync`: 2 lines for `look_note`; `_reset_profile`; `_reset_grade_group('detail')`; filter row 2 lines; `_open_tool` map); `eye_view.canvas_menu` (+3); `shortcuts.py`; `tool_search.py`; `narrow_rows.py` (+class); `studio_controls.py` (1 word).
- For the mask page: a new brush there should be known to `brush_wheel.held()` (one `if`), and its feather knob, if it edits the record, should pass `gesture=getattr(window, 'wheel_gesture', None)` to `_change_photo` as `_light_adjusted` does. `held()` reads `window.light_brush_size`, `window.light_feather`, `canvas.brush == 'light'`: if the mask page renames them, that is the place.
- For scopes: nothing of the scope picker or `grade_widgets.py` was touched.
- The demo picture `tone_relay/assets/demo_source.jpg` was linked into this worktree (git-ignored, like the models) to run looks.py.

## Questions for the owner

1. 滾輪改羽化時，AI 移除的「向內羽化」只有在「遮罩選項」展開時才會動（滑桿看得到才改）。要不要改成不管有沒有展開都能調？
2. 在大照片上按右鍵的「重設所有設定」，選了多張時會重設所選的全部（選單上會寫張數）。還是大照片上只重設眼前這一張？
3. 中文的範圍選項由「全圖」改成「整張照片」，可以嗎？
