# 3.3 深度測試：算出來的與存下來的（records）— sub-agent "qa-records"

Branch `qa/3.3-records`, from `integration/3.3` @ 1091ab8 (all of 3.3). Written 2027-01-02. The baseline is the source of the
released 3.2.0 (its bundled models; its digest equals the release's), read only, on the work machine outside the repository.
Tools: `benchmarks/integration33/` (they reuse `benchmarks/integration32/`). Tests of the repairs: `tests/test_qa33_records.py`.

## 給使用者的摘要（繁體中文）

- **用 3.2.0 做的照片，在 3.3 裡每一個像素都一樣——比對了 28 組，全部相同；原訂 54 組沒有比完。** 用 3.2.0 的原始碼做了
  54 組編輯（每一種遮罩、舊的「聯集／交集／扣除」、組成、顏色分級、紋理與清晰度、AI 遮罩、換天空、場景效果、單人修飾、
  裁切與幾何、底片、RAW 的自適應色彩加底片設定檔），兩個版本各畫一次：預覽、拖曳畫面、100% 檢視、局部、視窗匯出、
  批次匯出（16 位元 TIFF、JPEG）。測試機記憶體不足、工作被系統中止三次，整合開始時停在 28 組（616 項比對，0 項不同）。
  3.2.0 寫的紀錄與 XMP，3.3 讀進來再寫出去，位元組完全相同（320 組 × 8 種檔案）。
- **3.3 的新東西拿回 3.2.0 開，不會出錯。** 其他設定都在；畫面會不一樣的（隱藏、總量、白色、黑色、色相、整體反轉、
  人物／顏色／物件遮罩）3.2.0 會照以前的方式提示「這是較新版本的編輯」。只有名稱或編號時不提示（畫面相同）。
  **如果在 3.2.0 再存檔**，這些新東西會從紀錄消失（人物／顏色／物件遮罩整個不見，其餘遮罩回到沒有新設定的樣子）。
- **找到並修好 4 個問題**（每個都有測試）：
  1. 「隱藏全部效果」開著時，沒有遮罩效果的畫面被存成照片的縮圖（下次開啟還在），換到下一張照片也一樣。
  2. 「隱藏全部效果」開著時，「AI 移除」頁的「另存 PNG」寫出的檔案沒有遮罩效果。
  3. 「隱藏全部效果」開著時，「存成範本」量到的是沒有遮罩效果的顏色。現在會請你先顯示效果再存。
  4. 紀錄損壞、遮罩的種類變成不是文字時，整張照片的編輯都讀不出來（3.2.0 只會略過那個遮罩）。
- **已照你的決定維持現狀**：3.1.0 做的、有 AI 降噪的照片，只有在你自己把它的 AI 遮罩隱藏再顯示之後，才改用新的選取順序。
- **沒有做完的**：新功能的隨機組合（只跑了 2 組，都一致）、真正的 BiRefNet 精細邊緣、連續 30 張照片的記憶體、4000 萬像素。
  工具都已寫好放在 `benchmarks/integration33/`，下方有執行方式。
- **沒有修、需要你決定的**：見最後「給擁有者的問題」。

## Faults, by severity

| # | severity | what | reproduction | cause | state |
|---|---|---|---|---|---|
| 1 | wrong result (kept on disk) | With 「隱藏全部效果」 on, the settled preview (without the masks' work) became the photo's thumbnail and was stored in the thumbnail cache under the name of the photo's real settings; the switch stays on for the next photo, whose thumbnail was replaced too | two photos with a gradient mask, switch on, show the other photo: `_thumbnail_from_preview` is called with the frame without the mask | `desktop._own_look` knew a tried film and the depth view, not the new switch | fixed b387069, `HideAllEffectsIsOnlyAWayOfLooking.test_the_thumbnail_…` |
| 2 | wrong result (a file) | 另存 PNG of the removal page written without the masks' work while the switch is on | switch on, `removal._export(False)`: the PNG equals the photo without masks | it renders `_render_snapshot`, which is what is looked at | fixed b387069 (`_render_snapshot(seen=False)`), `…test_the_png_of_the_removal_page_…` |
| 3 | wrong result (kept) | 存成範本 measured the colours of the frame without the masks while the switch is on | switch on, `_save_template()` | it measures `preview_pixels` | fixed c55e572: it refuses with one sentence (three languages), `…test_a_template_is_not_measured_…` |
| 4 | robustness (a whole photo unread) | A damaged record whose mask `kind` (or a component's) is a list or a table: the whole photo's edit is not read (kept as unread, said). 3.2.0 left that mask out and read the rest | `damaged33.py records`: 57 of 1,200 | `dict.__contains__` of the labels with a value that cannot be hashed (`edit_state._mask_kind`) | fixed c3dba09, `AKindThatIsNoText` |
| 5 | wrong result, small — left as it is by the owner's decision (2027-01-02 18:12 Taipei); stated by the test `AHiddenMaskAndTheOrderOfTheNoiseReduction` | Hiding and showing again the only AI mask of a photo with AI 降噪 whose selections are found after the noise reduction (an edit of 3.1.0): the photo then has the order of 3.2 (selections before it), a few pixels at the edges of the selection differ from before, for good | `denoise_order.settled`: a hidden mask is not `active`, so the photo no longer "mixes" and the order is 1; shown again it is a new mix: 2 | rule 2 of `denoise_order.py` met by the new eye | decided: stays |
| 6 | wrong result — NOT fixed: how 顏色範圍 is defined | A 顏色範圍 mask of a RAW selects by the colours of the developed frame: after a change of the RAW white balance it selects something else (generated RAW: 43 % of the frame as made, 75 % at 3200 K, 0 % at 9000 K; 自適應色彩 98 % of it kept) | `colour_range.matte` on the frame developed with other `wb_kelvin` | the kind stores a colour of the frame it was picked on | repaired after this account (owner 2027-01-02 18:44): docs/studio/WHITE-TABLE-3.3.md |
| 7 | nuisance — not fixed | Of two masks with exactly the same content (a fresh 複製 that was not changed), the numbers can change hands when one of them is deleted or the original is copied again (遮罩 2 deleted, and the copy that was 遮罩 4 is now called 遮罩 2) | fuzz of `mask_numbers.settled`, 3,000 runs: only with identical masks; 0 in 3,000 runs when a copy differs from its original | `settled` tells masks apart by their content | reported; not repaired (the integration began; a repair has to tell `settled` which mask the operation meant, in `mask_page.duplicate` / `desktop._remove_light_mask`) |
| 8 | nuisance — not fixed | A mask with 總量 ≠ 100 % (or 白色／黑色／色相 at 0 but hidden etc.) that adjusts nothing still makes 3.2.0 say "newer edit" although it draws the same | `feature_levels`: `amount != 1` without `active` | by reading | reported |

## What was measured (2027-01-02, Linux aarch64, 2 cores shared with another test agent, Python of requirements.txt)

| what | tool | count | result |
|---|---|---|---|
| Edits stored by 3.2.0 drawn by 3.2.0 and by this branch: settled preview, drag frame, 100 % view, a region as the window asks for one, the file as the window writes it, TIFF 16 and JPEG of a photo nobody opened; record and both kinds of `.xmp` written again | `old32.py` | 28 of the 54 records made (3.2.0 drew 45, this branch 28), 616 readings and pictures | **0 differ**. In both: the file is the 100 % view, the batch's file is the window's, record and `.xmp` are written again byte for byte. All 16 kinds of masks, the three old operations, components of every mode, and sky, effects, single persons, template, match, film, glow, coloured mist, noise reduction, heal, crop, geometry, distortion, vignetting, lens modes, 自適應色彩 with a film profile are among the 28 |
| Records of 3.2.0 (its own random settings of every room) read and written again here, for 8 kinds of file; both kinds of `.xmp` written again and written over themselves | `across.py old` | 320 records, 320 × 2 `.xmp` | bytes equal, nothing noted as newer, no mask has anything of 3.3 |
| Records of this branch with every new thing read by 3.2.0 (record, catalogue, `.xmp`) | `across.py new` | 320 records, 375 masks | no error; every other setting as it was; 147 of 147 that draw differently are noted as a newer edit in all three places (`masks: 4`); nothing noted for the others |
| … and written again by 3.2.0 | the same | | what 3.2.0 had, nothing else: of 375 masks 133 of a person / colour / object gone with their adjustments, 78 such components gone, 45 such old operands empty (the mask then selects more or less), 總量 94, 白色 69, 黑色 64, 色相 75, 整體反轉 61, hidden 73 (shown again), names 92, numbers 73 back to their defaults |
| Catalogue, virtual copy, snapshots (of photo and copy), both `.xmp`, 讀取 XMP, settings pasted by groups, with the masks of 3.3 | `across.py stores` | 240 settings | nothing lost. 2 settings come back with `denoise_order` 1 instead of 2: the generator gave the number to a photo whose only AI mask is hidden (rule 1 of `denoise_order.py`; fault 5) |
| Damage in what 3.3 added (the eight fields with values of the wrong type, NaN, huge numbers; kinds with nonsense, far too many points, empty parts; as mask, component, operand; 40 masks) in a catalogue of good photos | `damaged33.py records` | 2,400 | after repair 4: no crash; photos beside it, rating, the rest of the photo and its undamaged masks as they were; every mask that is read makes sense and is drawn, stored, named, moved, numbered without an error. 183 records are not read at all (kept and said), each with a damaged component's place or strokes, as in 3.2.0 |
| The same inside the `.xmp` beside a photo | `damaged33.py files` | 1,200 | no crash, the rating is read |
| The places inside the kinds through a change of frame | a loop over `frame_change._mask` | 16,000 masks | a person's place, a box and the points of a stroke move as the mask's own points; a colour stays; kinds stay well formed |
| Mask numbers | a fuzz of `mask_numbers.settled`, 3,000 runs of 30 steps | | never two masks with one number; numbers stored as made; fault 7 with identical masks only |
| Models missing: nothing installed; the scene model without MobileSAM and BiRefNet; damaged files of all three | `missing33.py` | 3 stores × 7 kinds | preview and file select the same; an object without MobileSAM: left out in the preview with 「物件選取需要 MobileSAM，請在模型庫安裝。」, the file is refused with it, the batch reports `顯影匯出 · 物件選取需要 MobileSAM…`; a damaged BiRefNet: persons and their parts are said to be lost as 主體 / 人物 are; without the scene model a person is found the way of 3.2 in preview and file alike |
| Random combinations of 3.3 | `one33.py` | 2 (of the 12 or more intended) | 100 % view = window's file = batch = virtual copy; hidden masks do nothing. Too few to say more |
| `scripts/audit_sources.py`; `test_source_audit23`, `test_audit30a`, `test_languages28`, `test_model_library23`, `test_model_library_22`, `test_packaged30`, `test_release23`, `231`, `232`, `233` | | | all pass. MobileSAM is in no package list, no quality profile, not bundled; `scripts/build_desktop.py`, `stage_models.py`, `stage_test_assets.py` do not name it; `MODEL_REGISTRY.json` says what `model_store.OBJECT` checks (`TheObjectModelIsInNoPackage`) |

Tests of this branch, one module at a time, offscreen: `test_qa33_records` 11 OK (the seven about repairs each fail without
their repair) · `test_mask_decisions33`, `test_mask_page33`, `test_mask_list33`, `test_edit_features`, `test_newer_edits30`,
`test_mask_items33`, `test_mask_parts28`, `test_people_select33`, `test_object_select33`, `test_colour_range33`,
`test_colour_templates32`, `test_languages28` OK after the repairs. Not run: the whole suite (GitHub), `test_removal_brush`,
`test_integration31_*`.

## NOT finished, NOT verified

- **26 of the 54 edits of 3.2.0 were not compared** (records 28 to 53; 3.2.0 has drawn 28 to 44 already). The system ended the run
  three times for lack of memory while two test agents shared the machine; the machine was also restarted once, so records 0 to 18
  were drawn by 3.2.0 in an earlier boot than by this branch (they are equal all the same).
- The 28 were drawn with the real scene model and U²-Net-P; **BiRefNet Lite was in none of these runs**; the depth model is a
  stand-in (the same made-up depth for both), sky replacement and scene effects use the stand-ins of `one_picture.py`.
- **Random combinations of 3.3: 2 records.** Not tried: persons' parts with the real fine network, objects in many places,
  pasted settings (every third record), RAW with lens modes, in any number that means something.
- **Memory and time: not run.** `memory33.py row` (30 photos in a row: `people_select` keeps three frames, the object embedding
  lives in the photo's own cache) and `memory33.py large` (40 MP, search + preview + file at once) are written and were never
  started. By reading: the people cache is bounded at three frames, an embedding is 4 MB per photo's cache.
- `missing33.py` was not run with the stores that have BiRefNet Lite (`full`, without scene).
- In the window: undo / redo, snapshots and history steps with the new masks were checked as records only (they store what
  `encode_state` writes), not by driving the window; mask numbers through paste and reset in the window likewise.
- macOS, Windows, GPU providers: nothing.
- Other readers of the shown frame while 「隱藏全部效果」 is on keep nothing and were left: the comparison views, the bend of the
  crop tool, R G B under the pointer, the small picture in the export windows (it shows the photo without the masks' work then,
  the file has it), the thumbnails of the mask list.

## How to run the tools

`W` is a work folder outside the repository, `T32` the source of 3.2.0, `S` a model store (a folder built like the model
library's: `<family>/<version>/<file>`, with the files of the pinned URLs), all with `PYTHONPATH=.` from the repository:

    python benchmarks/integration33/old32.py make $T32 $W/old 54 3301 $S
    python benchmarks/integration33/old32.py write $T32 $W/old $W/old/out32.json $S 5     # 5 records a process: it goes on where it stopped
    python benchmarks/integration33/old32.py write . $W/old $W/old/out33.json $S 5
    python benchmarks/integration33/old32.py compare $W/old/out32.json $W/old/out33.json
    python benchmarks/integration33/across.py old $T32 320 ; across.py new $T32 320 ; across.py stores 240
    python benchmarks/integration33/damaged33.py records 2400 ; damaged33.py files 1200
    python benchmarks/integration33/one33.py 12 3301 $W/one.json $S $W/old/photos/two.jpg $W/old/photos/out.jpg $W/old/photos/raw.dng
    python benchmarks/integration33/missing33.py $W/old/photos/two.jpg $S_full $S_none $S_damaged
    python benchmarks/integration33/memory33.py row $S $W/old/photos/two.jpg 30 ; memory33.py large $S $W/old/photos/two.jpg 40

One heavy tool at a time: `old32.py write` and `one33.py` need up to 3 GB each. The film profiles and models of a package have
to be in `tone_relay/assets` (they are not in the repository).

## For the integrator

- Files of the program changed: `edit_state.py` (`_mask_kind`, the operand), `desktop.py` (`_own_look`, `_render_snapshot(seen=)`),
  `removal_panel.py` (one call), `colour_template_panel.py` (one refusal), `ui_strings.json` (one sentence, en and zh-Hans).
- `tests/test_qa33_records.py` is new; nothing else in `tests/` changed.

## 給擁有者的問題

1. **顏色範圍遮罩用在 RAW 上**：遮罩記住的是當時畫面上的顏色。之後如果改了 RAW 的白平衡，它選到的範圍會變
   （測試用的 RAW：原本選到畫面的 43%，白平衡改成 3200K 變成 75%，改成 9000K 變成 0%）。要維持這樣，還是要讓它跟著白平衡走？
2. **兩個內容完全相同的遮罩**（剛複製、還沒改過的）：刪掉其中一個或再複製一次時，編號可能互換（刪掉「遮罩 2」，
   原本的「遮罩 4」變成叫「遮罩 2」）。內容相同所以畫面不受影響。要修嗎？
3. **3.3 的照片在 3.2.0 再存檔會失去新東西**（人物／顏色／物件遮罩、隱藏、總量等）。3.2.0 開啟時有提示。這樣可以嗎？

## Continued on `integration/3.3` (2027-01-02 19:32 to 20:20, integrator, no sub-agents)

- Old edits: all 54 records, 1,181 pictures and readings: 0 differ (program of 2b2b20f, with the change of 顏色範圍).
- Random combinations of 3.3 (`one33.py`, seeds 4101 to 4104, 3 each): 12 of 12 are one picture in the 100 % view, the window's file, the
  batch and the virtual copy. The fault "stored and read again" the tool gave for each was its own: `EditSettings` are compared by
  identity. It compares the stored bytes now, which were equal. Without BiRefNet Lite and MobileSAM.
- 30 photos in a row: 1.33 GB after the first ten, 1.45 GB at the end, peak 1.49 GB. 40 MP: peak 2.04 GB, 12.6 s for the first preview.
