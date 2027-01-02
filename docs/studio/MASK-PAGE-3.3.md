# 3.3 遮罩頁（mask page）— sub-agent "mask-page"

Branch `feature/3.3-mask-page`, from `integration/3.3` @ dea2fbb (base release/3.2.0 @ 5e9bb58). Plan: section C of the 3.3 plan
(owner's decisions up to 2027-01-02 11:33 Taipei). Written 2027-01-02.

## 給使用者的摘要（繁體中文）

- 右側工具列的「遮罩」現在會開啟**自己的一頁**，不再是編輯頁最下面那一長條。直方圖與拍攝參數仍在最上方。
- **新增遮罩頁**：三個大按鈕「主體、天空、背景」；「風景」展開後有建築、植物、山、水面、地面；「筆刷 B」「線性漸層 L」
  「放射漸層 R」；「範圍」展開後有亮度（高光、陰影）與深度（近景、遠景）；最下面是「人物」：開啟頁面時在背景尋找照片裡的人，
  找到才顯示「所有人、人物 1、人物 2…」的圓形頭像，沒有人就不顯示。
- **某個人的頁面**：點頭像後，「整個人」預設勾選，照片上立刻用紅色標出；下方是這個人找得到的部位；「取消／建立」。
  （部位與精細邊緣要等「人物選取」那一支合併後才有；合併前只會選取整個人，用的是原本的「AI 人物」加上圍住這個人的橢圓。）
- **遮罩清單**：每個遮罩有黑白縮圖與名稱（遮罩 1…，可改名），選取的遮罩下方列出組成與「加入／減去」；眼睛可暫時隱藏單一遮罩；
  「⋯」選單有重新命名、複製、複製並反轉、反轉、相交於…、刪除；下方有「顯示遮罩（O）」、顯示顏色（預設紅色）、
  「隱藏全部效果」（只影響畫面，不改照片，匯出仍包含遮罩）。
- **清單可以拉出來、放回去**：按「拉出來」或拖曳標題列，清單浮在照片上可移動；按「放回右側」或拖回右側面板就放回。
  是否浮動與位置會記住；視窗變小時會自動回到看得到的範圍；浮動時在新增遮罩頁也看得到。
- 清單下方是**選取的組成**（反轉、羽化、筆刷大小…），再下面是**選取的遮罩**：新的「總量」（0–200%，100% 與以前完全相同），
  以及「亮度（曝光、對比、亮部、陰影、**白色、黑色**）」「顏色（色溫、色調、**色相**、飽和度、顏色分級）」「效果（紋理、清晰度）」。
- 照片上每個遮罩有一個編號小圓點，點一下就選到那個遮罩。
- 用 3.2.0 或更早版本做的遮罩，畫面與匯出**逐位元相同**；舊的「聯集／交集／扣除」只在用到它的舊遮罩上顯示。
- Esc、再按一次「遮罩」或換別的工具會離開這一頁。快捷鍵 B、L、R、O、[ ]、Delete 不變。

**這一版沒有做的**：遮罩的「除霧、曲線、銳利度、雜訊」（所以「細節」這一區暫時不顯示）。

## What was done

| step | what | commit |
|---|---|---|
| 1–4 | the page, the list pulled out and put back, list operations, 總量 / 白色 / 黑色 | fe424ac |
| 6 | 人物 and the page of one person, behind `mask_people` | 77c7a55 |
| 5 (part) | 色相 of a mask; adapter to `people_select` | 84fdbd0 |
| C.7, doc | pins on the photo; this account | the commit that adds this file |

New modules: `tone_relay/mask_page.py` (the page, the list, the pins), `tone_relay/mask_people.py` (the one interface to
the persons of a photo). New tests: `tests/test_mask_page33.py`, `tests/test_mask_list33.py`, `tests/test_mask_person33.py`.

### How it is built
- The state and the logic stay the window's (`_arm_light_mask`, `_add_light_part`, `_light_adjusted`, `_light_drag_step` …) and the
  controls of 2.8 are still made by `desktop._light_mask_controls` / `_light_wheel_controls`; `MaskPage` places them. `light_picker`
  and `light_parts` (the two lists of 2.8) are kept out of sight as what says which mask and component is chosen, so every
  function and test that sets or reads them works unchanged. `light_kind`, `add_light_button`, `part_buttons` are out of sight too
  (the menus of `part_buttons` are the menus of 加入 / 減去).
- The sliders the page adds (`whites`, `blacks`, `amount`, `hue`) are entries of `window.light_knobs`: `_light_adjusted` and
  `_sync_light_controls` read and set every knob of that dict by its field name, so they needed no change.
- The graph, the capture line, the Fuji panel and the scope picker (`mask_page.HEAD`) are moved to the top of this page while it is
  open and put back at their places of the edit page when it closes. **If the scopes agent adds a widget under the graph that should
  come along (e.g. the sentence of 明暗分區 if it is a widget of its own), add its attribute name to `HEAD`.**
- The floating list is a child of the window's central widget (not a window): it cannot be above a dialog or outside the program.
  Its buttons have `NoFocus`; the panel itself takes a press (so Delete is for the mask after a press on the list) and no key.
- `QSettings`: `mask_page/list_floating`, `mask_page/list_place` ("x,y" in the central widget), `mask_page/tint` ("r,g,b"),
  and the folds `mask_light`, `mask_color`, `mask_effects`, `mask_detail` (by `panel_widgets.Fold`).

### Rendering and records
- `LightMask` got `name`, `hidden`, `amount`, `whites`, `blacks`, `flipped`, `hue`; none is written into a record at its default
  (`edit_state.MASK_PAGE_ADDED`, merged into `MASK_ADDED`). Feature level `masks: 4` for all but a name.
- 總量: every adjustment of a mask is in proportion to its coverage, so `LightMask.strength` multiplies the coverage
  (`render_color.render_tile`); at 100 % it returns the coverage array itself (bit for bit).
- 白色 / 黑色: `mask_grade.tone`, the two terms of `color.build_cube` on OKLab lightness, by coverage, after the mask's exposure
  step. 色相: `mask_grade.turn`, a turn in OKLab a/b by coverage × degrees. Neither runs for a mask that has none.
- A hidden mask is not `active` (no pixels, no AI selection asked for the render; its overlay still is).
- 反轉 of the menu: a mask of one shape flips `inverted` (as 2.8; 3.2.0 reads it); a mask with components or an old operand
  flips `flipped` (the whole coverage). `grade_choices.mask_shape` includes `flipped`.
- 「隱藏全部效果」 is `MaskPage.all_off`, applied in `desktop._render_snapshot` (what the preview and the 100 % view draw);
  `_snapshot` (export, batch) is untouched. It is not stored and is off at every start.

## Tests run (this machine, one module at a time, offscreen) and results

See the list at the end of this file ("Last run"). Not run here: the whole suite (left to GitHub's qa-28 on the push).

On the work machine, outside the repository, with the source of release 3.2.0 (read only):
- a record of five masks written by 3.2.0 (gradients, old 聯集/交集/扣除 operands, parts, AI kinds, a brush, 紋理) rendered by 3.2.0
  and by this branch: whole frame 700 × 1050 **equal**, a region (200,100)–(900,640) **equal**;
- a record of this branch with name / hidden / amount / whites / blacks / flipped opened by 3.2.0: 4 of 4 masks read, notes
  `{'masks': 4}` (it tells the user the edit is of a later version), and it draws exactly what it draws for the same masks without
  the new fields. So in 3.2.0 a hidden mask shows its effect and 總量 / 白色 / 黑色 / 色相 / 整體反轉 are left out.

## What is NOT verified
- `mask_people` against the real `people_select` of feature/3.3-people: that module is not on this branch. The adapter follows the
  interface the people agent wrote in its status file (12:16 Taipei) and has never run.
- A photo with real persons through the 3.2 fallback: `demo_source.jpg` is not staged on this machine; the page is tested with an
  analysis that has two persons told apart (as `test_one_person32.two_faces`) and with a photo where nobody is.
- macOS and Windows: only the offscreen platform on Linux. Dragging the list relies on `grabMouse` after the list changes parent;
  the offscreen plugin says "does not support grabbing the mouse" and the drag still works there because the test sends the events
  to the window. **Please try the drag from docked on a Mac and on Windows.**
- The pins with a geometry (rotation, perspective): they are simply not shown then (`canvas.geometry.plain` only).
- Memory: the search for persons runs the face analysis and `one_person.of` in a job when the new-mask page opens (about 0.5 GB
  peak in one test process for a photo without persons; not measured on a 40 MP photo with people).

## What the integrator must connect
1. **Shared files I changed** (all small, each marked with a `3.3` comment):
   - `desktop.py`: import; `_fine_panel` (the three lines of the fold 遮罩 → `self.mask_page = MaskPage(self)`); nav names (+「遮罩」);
     `pages.addWidget(self.mask_page)`; `_rail_tool`; `_update_active_group`; `_open_fine`; `_change_page`; `_sync_workspace`;
     `_select_language`; `_light_mask_controls` (高光 → 亮部); `_sync_light_controls`; `keyPressEvent`; `_light_tint`; `_grade_tint`;
     `_refresh_grade_overlay` (page index, thumbnails, the person's tint); `_render_snapshot`.
   - `workspace.py` `TOOLS` (mask → page 9); `shortcuts.py` `_add_mask`, `_take_up_waiting_tool`; `crop_tool.py` `_mask_has_keys`;
     `grade_choices.mask_shape`; `imaging.py` (`LightMask`, `coverage`, `render_tile`, `_local_grade`); `mask_grade.py`
     (`toned`, `tone`, `turn`, `_in_range`); `edit_state.py` (`MASK_PAGE_ADDED`, `_mask_page_added`, `FEATURES['masks'] = 4`,
     `feature_levels`); `ui_strings.json`.
   - Older tests adapted because the controls moved: `test_edit_qa28` (Esc test clicks the row 筆刷; tool search opens page 9),
     `test_workspaces25` (10 pages; the button 遮罩 again leaves), `test_fine_lost30` (`_open_fine('mask')`), `test_mask_key32`
     (the overlay colour is `window.mask_tint`).
2. **With feature/3.3-people**: both branches set `FEATURES['masks']` to 4 and touch `edit_state` near `MASK_ADDED` — merge by hand.
   `desktop.LOCAL_MASK_LABELS[...]` is a plain dict: `_sync_light_parts` and `MaskThumbnails.set_masks` will raise `KeyError` for
   a kind `person@…`; my page looks such a kind up in `AI_MASK_LABELS` (`mask_page.kind_label`), those two places must too.
   `mask_people.persons` passes `(image, analysis)`; people asks for the frame the preview resolves AI mattes on and ideally
   `known=renderer.ai_cache` — connect that in `MaskPage.find_people` / `_tint_person`. Their first `matte` call takes 15–30 s
   (BiRefNet): the page shows nothing meanwhile but the person's page; a line 「正在選取…」 would be kind. 所有人 with their
   `everybody(persons)` is not connected (所有人 makes the 'person' selection of 3.2).
   The part names of the page are in `mask_people.PARTS` (strings already in three languages).
3. **With edit-panel**: it changes brushes in `Canvas.wheelEvent` and `shortcuts._brush_size`; my `_add_mask` change is next to it.
   Its canvas right-click menu and my pins (child buttons of the canvas, left click only) do not meet.
4. **With scopes and edit-panel as merged in integration/3.3** (integrator's message of 12:45; none of that code is on this
   branch, so none of it is done here):
   - the graph on this page is the edit page's own `ColorScopes` moved here (not a second one), so `set_shown`, `zone_hovered`,
     `clip_clicked`, `set_clip_shown` stay connected; check that `_follow_histogram` still counts it as shown while it is on this
     page, and add the new widgets under the graph to `mask_page.HEAD`; `window.pointer_rgb.show_on(...)` can stay on
     `window.capture_line`, which is moved along;
   - whatever in the merged code tests `pages.currentIndex() == 1` for the overlay must also accept `MASK_PAGE` (on this branch
     `_refresh_grade_overlay` does);
   - `brush_wheel.held()` reads `window.light_brush_size`, `window.light_feather` and `canvas.brush == 'light'`: those names are
     unchanged here. `_light_adjusted` (desktop) is the function the feather knob calls; it does not pass
     `gesture=window.wheel_gesture` on this branch.
5. Quick-start texts / tutorials that say where the masks are were not touched (README*, Quick_Start are the integrator's).

## Open questions for the owner
1. A mask without a name is called 「遮罩 N」 by its place in the list, so after 複製 the masks below are renumbered. Lightroom
   keeps the number a mask was made with. Keep, or give every new mask its number as a stored name?
2. The rail button 遮罩 pressed again now leaves to the edit page (plan C.6); every other rail button pressed again still hides the
   panel. Is that the wish?
3. 「隱藏全部效果」 stays on when another photo is chosen (it is a way of looking); it is off at the next start. Right?
4. Default overlay colour is now Lightroom's red (it was teal); the choice is remembered.
5. 除霧, 曲線, 銳利度, 雜訊 of a mask were not made (time); 細節 is therefore not shown on the page yet.

## Last run (2027-01-02, this branch at the commit that adds this file)

One module at a time, `QT_QPA_PLATFORM=offscreen`, Python of requirements.txt, 2 cores:

| module | result |
|---|---|
| tests.test_mask_page33 | 26 tests OK |
| tests.test_mask_list33 | 25 tests OK |
| tests.test_mask_person33 | 6 tests OK |
| tests.test_mask_items33 | 12 OK |
| tests.test_mask_key32 | 4 OK |
| tests.test_mask_parts28 | 10 OK |
| tests.test_mask_live28 | 5 OK |
| tests.test_edit_qa28 | 48 OK (4.2 GB peak: about 90 MB a window, as before; it was killed twice for lack of memory while the search for persons still ran on each window's own threads — it now runs on one thread of the program) |
| tests.test_workspaces25 | 11 OK |
| tests.test_fine_lost30 | 8 OK |
| tests.test_shortcuts25 | 28 OK |
| tests.test_languages28 | 2 OK |
| tests.test_value_column32 | 2 OK |
| tests.test_narrow_rows32 | 5 OK |
| tests.test_ai_masks28 | 21 OK |
| tests.test_edit_features | 5 OK |
| tests.test_copy_settings25 | 23 OK |
| tests.test_one_person32 | 45 OK, 4 skipped (demo_source.jpg is not staged here) |
| tests.test_crop25 | 14 OK |

test_workspaces25, test_fine_lost30, test_mask_items33, test_mask_key32, test_mask_parts28, test_mask_live28, test_value_column32,
test_narrow_rows32, test_ai_masks28, test_edit_features, test_copy_settings25, test_one_person32, test_crop25 were run before the
last change (the thread the persons are looked for on); the others after it. The whole suite: not run here.
