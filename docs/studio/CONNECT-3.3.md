# 3.3 連接：遮罩頁 × 人物選取 × 顏色範圍 × 遮罩編號 — sub-agent "connect"

Branch `feature/3.3-connect`, from the integrator's local merge commit 7a28daf (all four feature branches of 3.3: edit panel,
scopes, mask page, people). Written 2027-01-02. Accounts this one continues: `MASK-PAGE-3.3.md`, `PEOPLE-3.3.md`.

## 給使用者的摘要（繁體中文）

- **人物可以在遮罩頁一個一個選了。** 新增遮罩頁最下面的「人物」會列出照片裡每個人的圓形頭像。點一個人：
  「整個人」預設勾選，照片上立刻用紅色標出；下面是這個人**找得到的部位**（臉部皮膚、身體皮膚、眉毛、眼白、虹膜與瞳孔、
  嘴唇、牙齒、頭髮、衣服，以及「全選」）；按「建立」就變成一個遮罩，「取消」或 Esc 回到上一頁。
- **第一次選某張照片的人需要等一下**（較慢的電腦約 15–40 秒）：頁面會寫「正在選取這個人…」，這段時間視窗照常可以操作
  （勾部位、看另一個人、離開再回來都可以）。之後同一張照片的其他人、其他部位都很快。
- **沒有精細模型也能用**：沒有 BiRefNet Lite 時邊緣比較粗，頁面會寫明原因，並說明到「模型庫」安裝就能得到精細邊緣；
  連場景模型都沒有時改用 3.2 的方法分辨人物，同樣會寫明。
- **「所有人」是一個遮罩**，每個人是它的一個組成，所以之後可以把其中一個人移除（第一個人也可以）。
- **加入／減去／相交**現在也可以選「人物 1、人物 2…」（整個人或某個部位）。
- **顏色範圍**：在「範圍」底下多了「顏色範圍」。按下後在照片上點一個顏色，就選出照片裡相同顏色的地方；
  選取的組成有一條「範圍」滑桿（預設 35%），拉動時照片上的紅色標示會立刻跟著變。也可以當作加入／減去／相交的組成。
- **遮罩編號固定了**（和 Lightroom 一樣）：遮罩建立時是幾號就一直是幾號。刪掉「遮罩 2」後，「遮罩 3」仍然是「遮罩 3」；
  「複製」出來的遮罩拿下一個沒用過的號碼（自己取過名字的遮罩，複本仍叫「名字 複本」）。照片上的小圓點顯示同樣的號碼。
  用 3.2.0 做的照片仍然照順序顯示 1、2、3，和以前一樣。
- 已確認並各有一項測試：遮罩顯示顏色預設紅色；再按一次「遮罩」回到編輯頁；「隱藏全部效果」換照片時維持、重開程式後關閉；
  遮罩的「除霧、曲線、銳利度、雜訊」這一版沒有，頁面上看不到任何半成品（「細節」那一區不顯示）。
- 遮罩頁開著時：明暗分區的滑鼠標示、直方圖的溢位三角形、滑鼠下的 R G B 都正常；滾輪調遮罩筆刷大小、Shift＋滾輪調羽化，
  `[` `]` 也一樣。

## What was done (each a tested, pushed checkpoint)

| step | what | commit |
|---|---|---|
| 1 | the mask page selects persons and parts with `people_select`; person / parts as components; waiting line; fallbacks said; plain-dict lookups of a kind fixed | 5578c22 |
| 2 | 所有人 = ONE mask, each person a component (owner confirmed 13:05); the first component can be removed too | 1812f2f |
| 3 | 顏色範圍 under 範圍, range slider on the component, as 加入 / 減去 / 相交 | d445053 |
| 4 | a mask keeps its number (`mask_numbers.py`) | 4125307 |
| 5, 6 | tests that confirm the four decisions; scopes and brushes on the mask page (no code needed changing) | 96537be |
| 7 | strings | 67d4a12 |
| 8 | this account, the list of modules | the commit that adds this file |

### 1. Persons on the mask page
- `mask_people.py` is now a thin layer over `people_select` (the 3.2 stand-in with the ellipse is gone; nothing made such masks
  in a release): `frame_of`, `persons`, `matte`, `outline`, `mask_for`, `part_for`, `everybody`.
- **The frame and the cache.** `mask_people.frame_of(window, shot)` gives what the settled preview resolves AI selections on
  (`preview_renderer.adjusted`, or the denoised frame for a photo whose selections are found after the noise reduction) and
  its `ai_cache`; before the first preview of a photo it is the developed frame without a cache. The page's thread does NOT
  write into the preview's dict (that dict is written by the preview's own thread): it works in `people_select`'s own cache
  for that frame, seeded with what the preview already has (`_scene_key`, `_scene`, `_scene_people`, `_people`), and the
  preview is handed the result by `people_select.adopt` when it asks for the same frame. Effect, tested: the scene model and
  the fine network run once; the matte the preview then uses for the new mask is the very array the page showed in red.
- **Never on the interface thread.** Persons and mattes are found on the one `mask-people` thread (`mask_page.Errand`). While
  a matte is made the person's page shows 「正在選取這個人…」 in a line whose room is kept (nothing moves under the pointer
  when it appears or goes); an error is said in the same line. Tested with a fine network that blocks: parts are ticked,
  the other person opened, the page left and entered meanwhile.
- **Fallbacks.** `mask_people.outline()` → `'fine'` / `'coarse'` (no BiRefNet Lite, not chosen, no memory, or it failed:
  `people.fine` is False) / `'plain'` (no scene model: `people_select.by_pose`). The page says `COARSE` or `PLAIN`, both name
  the model library. The matte is made as the preview makes it (`ai_masks._person_one`), so a fine network that cannot run
  gives the coarse outline instead of an error.
- The mask made is `people_select.mask_for(person, parts)`: kind `person@x,y/parts`, no name (it is 「遮罩 N」; its component
  is called 「人物 2 · 頭髮、衣服」, the number while the persons of the photo are known). Record: nothing but the kind is new,
  `features: {masks: 4}` (people's rule).
- Components: the menus of 加入 / 減去 and 相交於… are built by `MaskPage.part_menu`: the fixed kinds as before, 顏色範圍, and
  a sub-menu per person (整個人 and the parts found).
- **Lookups that would raise for `person@…` / `colour@…`**: `desktop.LOCAL_MASK_LABELS` is now a `people_select.Labels` with
  the same open kinds as `AI_MASK_LABELS` (so `_sync_light_parts`, `MaskThumbnails.set_masks`, `_refresh_light_thumbnails`,
  history titles work unchanged); `grade_choices.mask_type_icon` knows the two families; `mask_page.pin_place` puts the pin of
  a person where he is remembered; `mask_page.kind_label` names them. (feature/3.3-object made the same two-line fix of
  `LOCAL_MASK_LABELS` in `desktop.py`: keep one.)

### 2. 所有人
`mask_people.everybody(persons)`: `mask_for(first)` with `part_for(other)` added for each other person. 移除組成 on the first
component works where the next added component can take its place (`MaskPage.without_own`, hooked in
`desktop._remove_light_part`): the mask keeps its adjustments.

### 3. 顏色範圍
- The chip 顏色範圍 under 範圍 (`MaskPage.colour_button`) and the menu entries arm `canvas.pick_color = 'range'`; the press is
  routed from `desktop._sample_point_color` to `MaskPage.colour_picked`, which samples `colour_range.sample` on the frame of
  the preview (the colour of the frame the selection is later found on) and makes `colour_range.mask_for` / `part_for`.
- `MaskPage.range_knob` (範圍, 0–100 %) shows for a chosen component of a colour kind and replaces the kind with
  `colour_range.with_range`. The selection of the new kind is computed at once (no model; the same function on the same frame
  as the preview) and put into `display_ai_mattes`, so the tint and the live preview follow the slider; a drag is one step.
- `ai_masks.resolve_ai_mattes` drops the cached selections of colour kinds that are no longer asked for (every slider step is
  another kind: 6 MB each).

### 4. Mask numbers — what is written when
`LightMask.number` (int, default 0 = "my place in the list"). Shown number = `number or row + 1`.
`mask_numbers.settled(masks, before)` runs in `desktop._change_photo` for every change of the open photo's masks: a mask that
stayed keeps its number wherever it stands, a new one gets `max(numbers in use) + 1`, and a number equal to the mask's place
is stored as 0. So:
- nothing is written for a photo whose masks were made one after the other and none but the last was deleted: its record is
  **byte-identical** to the one without this feature, and to 3.2.0's for the same masks (compared with the source of 3.2.0);
- `"number": N` is written for a mask once a mask above it was deleted, for a copy that stands above others (複製 puts the copy
  under its original), and for the masks such a copy pushed down;
- a record of 3.2.0 or earlier has no such field: numbered by place, and written back unchanged;
- 3.2.0 opening a 3.3 record with numbers: reads all masks, no note of a newer feature (none is declared: it draws the same),
  shows them by place (checked with the source of 3.2.0).
複製 of an unnamed mask is an unnamed mask with the next free number; of a named one 「name 複本」 as before.
Masks pasted onto other selected photos carry the numbers they had; on the open photo they are settled as above.

### 7. Strings
Part names as Lightroom writes them were already in the table after the merge ("Entire Person", "Facial Skin", "Body Skin",
"Eyebrows", "Eye Sclera", "Iris and Pupil", "Lips", "Teeth", "Hair", "Clothes", "Select All": asserted in
`test_mask_person33.test_in_english`). Removed: the sentence that this version cannot select parts; `還原原始設定`,
`還原原始設定（{count} 張）`, `已還原 {count} 張照片的原始設定` (the merge had brought them back; `test_edit_panel33` forbids them).
Changed: "AI Person · One Person". Added: 12 strings of this work, en and zh-Hans.

## Tests (this machine, ONE module at a time, offscreen, Python of requirements.txt)

New: `test_mask_colour33`, `test_mask_numbers33`, `test_mask_decisions33`, `test_mask_scopes33`; rewritten:
`test_mask_person33` (the scene model and the fine network are given, as in `test_people_select33`; the page, its thread and
the preview are the program's own).

| module | result |
|---|---|
| test_mask_person33 | 14 OK, run again after the strings: 14 OK (was 1 failure, 3 errors after the merge: the adapter met the real `people_select`) |
| test_mask_page33 | 26 OK, run again after the strings: 26 OK |
| test_mask_list33 | 25 OK (3 expectations changed: the copy's number, no renumbering after 刪除) |
| test_mask_colour33 | 5 OK |
| test_mask_numbers33 | 6 OK |
| test_mask_decisions33 | 4 OK |
| test_mask_scopes33 | 5 OK |
| test_mask_items33 | 12 OK |
| test_mask_key32 | 4 OK |
| test_mask_live28 | 5 OK |
| test_mask_parts28 | 10 OK |
| test_people_select33 | 42 OK |
| test_colour_range33 | 13 OK |
| test_people23 | 4 OK |
| test_one_person32 | 45 OK |
| test_scopes33 | 39 OK |
| test_live_scopes28 | 4 OK |
| test_edit_panel33 | 18 OK. In the first run 1 FAILED — `test_the_name_in_three_languages_and_no_old_name_left`, broken by the merge (old strings back in the table), not by this work; fixed (67d4a12) and the whole module run again: 18 OK |
| test_shortcuts25 | 28 OK |
| test_languages28 | 2 OK (rerun after the strings: OK) |
| test_copy_settings25 | 23 OK |
| test_frame_change301 | 24 OK |
| test_lens_move32 | 8 OK |
| test_ai_masks28 | 21 OK |
| test_edit_features | 5 OK |
| test_newer_edits30 | 6 OK |
| test_workspaces25 | 11 OK |
| test_fine_lost30 | 8 OK |
| test_edit_qa28, by class | HeldWhileThePhotoChanges 4, ADialogDuringADrag 1, SecondButton 1, Escape 3, Selection 1, Marks 3, SeveralPhotos 3, CropOpen 5, Controls 17, Compare 1, Idle 1, Beams 2, Texts 5, Messages 1: all OK (48) |

No test was skipped in these modules on this machine (the models the tests need are linked in). Not run here: the whole
suite (GitHub's run on the push), `test_integration31_*`, everything not named above.

Outside the repository, on the work machine:
- the page's own calls (`mask_people.persons` → `matte` → `everybody` → `ai_masks.resolve_ai_mattes` with a cache of its
  own) with the real scene model and BiRefNet Lite on two of the owner's two-person photos at 1800 px: 2 persons each, 4.6–4.9 s
  to find them with their parts, 15.4–15.7 s for the first matte, 0.02–0.03 s for the next person's part, the preview's
  resolve 0.00 s and the very array the page had shown; peak 2.2–2.4 GB. Without BiRefNet: first matte 0.5 s, `outline`
  `coarse`, peak 0.8 GB. Without the scene model: 2 persons by the way of 3.2, `outline` `plain`, peak 0.7 GB;
- a record with mask numbers read by the source of 3.2.0 (all masks, no note); a plain record equal byte for byte.

## NOT verified
- The real models inside the real window (the trial above is headless); macOS, Windows, GPU providers.
- A photo whose selections are found after the noise reduction (`PreviewRenderer.late_ai`): `frame_of` returns that frame by
  reading the code; no test.
- The persons of a photo are kept per developed frame: after a retouch that changes the preview's frame (a liquify, a
  healed spot) the persons shown on the page are those found before it until the photo is developed again or another photo
  was shown; the mask itself is always found on the current frame. The tint of the person's page can then differ slightly
  from the mask. Not tested.
- The page's thread and the preview's thread can run the scene model at the same moment (a scene mask being resolved while
  the page opens): each works in its own cache, so nothing is corrupted, but the memory of both adds up. Not measured.
- More than two persons on the page (the row wraps at four by code; no test with five), a person without a face in the window.
- 顏色範圍 with a geometry (rotation, perspective): the canvas gives the place as for 點選顏色; not tested with a turn.
- The range slider computes the selection on the interface thread (a comparison of colours on a frame of at most 1536 px;
  no file, no model): measured 0.09–0.17 s a step on this 2-core machine for frames of 1536, 2560 and 7728 px; not tried by hand on a slow computer.

## What the integrator must connect
1. `desktop.py` lines of this branch (each with a `3.3` comment): `LOCAL_MASK_LABELS` (+ `.open`), `from . import mask_numbers`,
   `_sample_point_color` (`'range'`), `_remove_light_part` (`mask_page.remove_own()`), `_change_photo` (`mask_numbers.settled`).
   Other shared files: `imaging.LightMask.number`, `edit_state.MASK_PAGE_ADDED` / `_mask_page_added`, `ai_masks.resolve_ai_mattes`
   (colour kinds pruned), `grade_choices` (`mask_type_icon`, the number in `MaskThumbnails`), `ui_strings.json`.
2. **feature/3.3-object** (its status file describes the hook, the branch is pushed): it fixed `LOCAL_MASK_LABELS` too — take
   this branch's two lines or theirs, not both. Its `mask_object.install(self)` goes at the end of `MaskPage.__init__`; its
   entries for 加入 / 減去 should be added in `MaskPage.part_menu` now (the rows no longer share `w.part_buttons[mode].menu()`:
   each row has a menu of its own), so check how `mask_object` adds 物件 to those menus.
   `kind_label` falls back to `window.mask_labels`, which is `LOCAL_MASK_LABELS`: an object kind named there is named on the page.
3. `mask_numbers.settled` keeps numbers for changes that go through `_change_photo`. A new place that sets
   `shot.optics` directly (as a batch paste does) leaves numbers as they come.
4. Quick-start texts that describe 人物 / 顏色範圍 / the numbers were not touched (integrator's files).

## Open questions for the owner
1. 複製一個自己取過名字的遮罩時，複本叫「名字 複本」；沒取名字的遮罩，複本是下一個號碼的「遮罩 N」。這樣可以嗎？
2. 刪掉號碼最大的遮罩後再新增，新遮罩會重新拿到那個號碼（例如刪掉「遮罩 3」後新增的仍是「遮罩 3」）。要改成永不重複使用嗎？
3. 人物遮罩在清單上叫「遮罩 N」，它的組成寫「人物 1 · 整個人」。要不要讓遮罩本身直接叫「人物 1」？
