# 3.3 深度測試：視窗（sub-agent "qa-window"）

Branch `qa/3.3-window`, from `integration/3.3` @ 1091ab8. Written 2027-01-02. Stopped at 18:14 Taipei at the integrator's
word (the owner wants the integration now): what was not reached is listed at the end.

## 給使用者的摘要（繁體中文）

這一輪是把 3.3 的視窗當成一般人來用：真的滑鼠、鍵盤、滾輪事件，加上隨機亂按（約一萬步）。找到並修好的問題：

- **畫面和匯出的邊緣不一樣（最重要）**：第一次選取某個人需要 15–40 秒，這段時間只要動一下任何滑桿，程式就會把這個人改用
  「較粗的輪廓」並一直留著，畫面上的邊緣就和匯出的檔案不同。已修正：被打斷只是重新來過，不會留下粗輪廓。
- **Delete 會問要不要刪除「照片」**：手上拿著漸層、顏色範圍、物件工具，或在某個人的頁面，或剛按完「主體」、點了照片上的圓點、
  拉了遮罩的滑桿之後按 Delete，都會跳出「刪除 1 張照片？」。現在：有遮罩被選取時刪的是遮罩；手上拿著工具時什麼都不刪，
  並提示先按 Esc；只有剛點過下方照片列，或沒有任何遮罩在手上時，Delete 才是刪照片。
- **遮罩改名失效**：正在打名字時如果清單重畫（切換語言、人物找到了、復原），之後整個視窗都無法再改名。已修正，打到一半的名字會留著。
- 在數字欄位按 Esc 會把整個遮罩頁關掉 → 現在只結束輸入。
- 「物件」那一列顯示快捷鍵 S，但 S 其實是「相似照片」→ 不再顯示（您 14:04 的決定：物件工具沒有快捷鍵）。
- **浮動的遮罩清單**：視窗變小或全螢幕之後不會回到原來的位置；拖到視窗右邊界外放開會蓋在自己的面板上 → 兩者都修正。
- **照片上的遮罩圓點**：只要照片旋轉、翻轉、拉直過就完全不顯示，裁切後還會出現在畫面外 → 現在跟著照片的幾何走。
- 在「原圖」檢視下用物件工具，做出來的遮罩和紅色標示都看不到 → 拿起工具時自動切到「效果」。
- 清單的選單開著時照片換了，選單裡的項目會改到下一張照片的遮罩 → 選單只對它所屬的照片有效。
- 很長的遮罩名稱被直接切掉 → 以「…」結尾，滑鼠停留可看到全名。
- 工具搜尋找不到「物件、顏色範圍、整個人、頭髮、風景、總量…」→ 都會找到遮罩頁。
- 高解析滾輪：半格之後往回滾的那一格被吃掉 → 修正。

沒有發現會遺失照片或編輯資料的問題。還有兩個現象沒有查清楚（見下方「Open」），以及幾項來不及測。

## Faults, by severity

Each repaired fault has a test in `tests/test_qa_window33.py` that fails without the repair (checked by running the test with
the repair taken out, except where noted).

### Loses data
None found.

### Wrong result

| # | What, how to see it | Cause | Repair |
|---|---|---|---|
| 1 | A person mask: the preview shows the coarser outline, the exported file the fine one. Make a person mask; while its first selection is made (15–40 s with BiRefNet) change any slider. Found by the random walk (seed 4 step 359: picture 46 of 255 from the one rendered again; log line "A person keeps the outline of the scene model: 已取消預覽") | `ai_masks._person_one` (3.3) caught the preview's `CancelledError` as a failure of the fine network, selected the person again without it and kept that selection in the photo's cache. 3.2.0 has the same `except` for 所有人 but no progress call inside it, so it could not happen there | 1203bef: the cancellation is passed on (also in the 'person' branch). Test `Cancelled` |
| 2 | An entry of 加入 / 減去 / ⋯ acts on another photo's mask when the photo changed while the menu was open (walk, seed 5 step 238; a person cannot change the photo with a menu open, a program event can) | the menus held a row number, not the photo | 1203bef: `MaskPage._same_photo`. Test `Menus` |

### Nuisance

| # | What | Cause | Repair |
|---|---|---|---|
| 3 | Delete / Backspace asked "刪除 1 張照片？" (default button: delete) with a gradient, the colour picker or the object tool in hand, on a person's page, and with an AI mask chosen after 主體, a pin, a slider or a press on the photo | `_mask_has_keys` counted only the mask brush, the list's focus and a gradient's handles | a226950 (`crop_tool._delete_pressed`, `_mask_has_keys`, `MaskPage.tool_in_hand`): see "A judgement" below. Tests `Keys` ×3 |
| 4 | After the list was made again while a name was typed (language, persons found, undo) no mask could be renamed until restart | `MaskListPanel.editor` kept the destroyed field | a226950: the field is put away and opened again with what was typed; a name is never given to another photo's mask |
| 5 | Esc in a number field of the mask page closed the page | the field ignores Esc, the window's handler left the page | a226950 (`MaskPage.escape`) |
| 6 | The row 物件 showed the key S; S folds similar photos | `EntryButton('物件', 'subject', 'S')` without a command | a226950: no mark (owner 14:04: no key) |
| 7 | Wheel with a brush: after part of a notch of a fine wheel, the next whole notch back did nothing | `_wheel_rest` kept across a change of direction | a226950 (`brush_wheel.wheel`) |
| 8 | The floating list stayed where a smaller window, or full screen, had pushed it | `fit()` clamped its present place, not the place the user gave it | 3563f0a (`move_to` / `settle` / `wanted`) |
| 9 | The list let go beyond the right edge lay over its own page | only the pointer was asked whether it is over the panel | 3563f0a: also the list's middle |
| 10 | No pin on a photo that is turned, mirrored, straightened or has a perspective correction; pins of places cut off by the crop shown outside the picture | `Pins.wanted` required `geometry.plain` and did not ask the crop | 3563f0a: through `Canvas._warp()`, inside `crop_rect()`. The brief asked "acceptable or a fault?": a fault in my view, every photo turned by a quarter had none |
| 11 | The object tool taken up in 原圖: the mask is made, neither it nor its red is seen | the tool did not switch to 效果 as gradients and AI kinds do | 3563f0a (`mask_object.Entry.take_up`) |
| 12 | A long mask name cut at the edge, no way to read it | a plain button | 1203bef: `MaskRow.fit_name` (… and a tip) |
| 13 | Accessible names of a row's eye and menu stayed Chinese in English and Simplified Chinese | set after the language pass | 1203bef |
| 14 | Tool search did not find 物件, 顏色範圍, 整個人, 頭髮, 風景, 總量 … | keywords of the entry `mask` | e49ef0b |

**A judgement the integrator should confirm (#3).** The brief said Delete must never remove the photo while a mask or a tool
is the thing in hand. I took "a mask in hand" as: the mask page shows a chosen mask (its list is visible) and what was touched
last is not the strip of photos. So on the mask page Delete now deletes the chosen mask also when the keyboard is nowhere in
particular; the photo is deleted after a press on the strip, in the grid, and on the page for a new mask with the list not
shown. With a tool in hand nothing is deleted and a line says to press Esc first (new string, three languages). It is undoable
either way; if the owner wants the old rule for a mask that was merely chosen, `_mask_has_keys` is the one place.

### Open — seen by the random walk, not explained, NOT repaired

1. **An edit left held** (twice): seed 6 step 629 and seed 10 step 49 of `walk33.py` at 1203bef/e49ef0b: after 180 s
   `drag_edit` was still set and the preview one revision behind (`{'drag_edit': 3, 'preview': (116, 119)}`), and the
   picture on screen then differed from the one rendered again (0.01 % and 0.77 % of the pixels). Both times the last
   steps were: the mask brush taken up (筆刷 / 塗抹), the button 100%, a double click on the photo. Best explanation: a
   stroke of the mask brush begun by a double click while the full-size frame of the 100 % view arrives is never ended
   (no release is seen, or the stroke's edit is begun again after it). Not reproduced by hand: a double click with the
   brush at 100 % on a 800 × 600 photo ends cleanly (`drag_edit` None). The runs are not repeatable to the step (seed 6
   run again took another way and had no fault). The walk now reports which edit is held after three steps
   (`note('held', …)`); the runs with that check were stopped before it fired. Severity if real: the preview and the
   history wait until the next edit or photo; nothing is lost.
2. **A slider of the mask page shows a value the mask does not have**: seed 6 step 426 (曝光 −98 typed, the mask has 0)
   in the grid view just after another folder was opened; seed 10 step 360 (總量 200, the mask has 100) while the batch
   平均臉部 ran. Explanation (read in the code, each reproduced only by the walk): `_change_photo` refuses the edit (the
   photo is not loaded / a batch runs), `_light_adjusted` returns, and the knob keeps what was typed until the next sync.
   The same holds for every slider of the edit page since before 3.3. Typing into the field in the grid with a loaded
   photo is applied correctly (checked).
3. **Undo on the mask page is slow**: the stall watch wrote "interface thread held for 5–8 s" many times while the walk
   stepped 12 times back and forth without letting events through, so roughly 0.25–0.6 s for one step with several masks
   (photos of 500 px, 2 shared cores). Not measured alone, not compared with 3.2.0: stopped before that.
4. Closing the window while a person is cut out closes at once, but the process stays until the fine network has
   finished (the one `mask-people` thread is not a daemon): up to 40 s on a slow computer. Not repaired.

## What was checked and found sound

- **Keys**: 75 keys × 16 states of the mask page (no mask, list, mask brush, gradient tool, object tool with and without
  the keyboard, colour picker, person's page, list focused docked and floating, name being typed, number field, a press on
  the photo with a gradient and with an AI mask, page for a new mask, a component chosen). Typing a name or a number
  triggers no shortcut (B L R S 3 [ Delete arrows all go into the text). Besides the faults above nothing wrong.
- **Wheel**: without a brush, zoom and pan are equal to 3.2.0 to six decimals over 200 random wheel and touchpad events on
  the pages edit, optics, portrait and the mask page (same script run on the source of 3.2.0 and on this tree). On the
  removal page the two differ by design: its brush is in hand when the page opens, so the wheel is its size there.
  Mask brush, the 9 portrait brushes, removal, lens blur × wheel / Shift / Ctrl / Ctrl+Shift / Alt / sideways / touchpad
  phases / while a stroke is painted; a turn of Shift+wheel interrupted by another photo, undo, Delete, 重設所有設定 is one
  step of the history and stays on its photo.
- **The list**: pulled out by the button and by its bar, dragged, docked, a window of 1030 × 670, language while
  floating, F, G and back, C and back, another rail tool and back, photo change (also during the drag), a photo without
  masks, no photo at all (every key harmless).
- **物件, 顏色範圍, pins** at fit, 100 %, 250–300 %, moved, a quarter turn, two turns, mirror, mirror + turn, straighten,
  crop, crop + turn + zoom, 原圖 and 比較: the place pointed at on screen is that place of the frame, and the red lies on
  the thing (tests `TurnedAndZoomed`). With a straightened photo the rectangle of 物件 is the upright box through the two
  corners that were pointed at, up to 0.05 of the frame wider than drawn at 6°: an approximation, not repaired.
- **While something runs** (people search held, first fine matte held, object embedding held) × change photo, leave the
  page, Esc, undo, Delete, paste, 重設所有設定 on three selected photos, grid, crop, language, 建立 at once, another person, a
  part ticked; and closing the window in each: no exception, no line left saying it waits, nothing on another photo, no
  errand left. A hidden mask, a mask without adjustments and 隱藏全部效果: the selection is still found, no waiting line.
- **Three languages** at 1030 × 670 and English at 1920 × 1080 (`looks33.py`, 28 pictures each): nothing cut or overlapping
  on the new pages except the long name (repaired) and the rail's "Remove" (58 of 60 px, known from 3.2); nothing left in
  another language but the two accessible names (repaired).
- **Settings**: one file opened by 3.2.0, 3.3, 3.2.0, 3.3 (`settings_trip.py`): 0 faults each way; `panel/mask` of 3.2 is
  simply not read by 3.3; 3.2.0 ignores `mask_page/*` and `panel/mask_light …`; the floating place and colour come back.
- **Random walk** `benchmarks/integration33/walk33.py` (the walk of 3.2 with 60 % of its steps on the mask page, and
  after every step: no error, no Qt warning, sliders = chosen mask, a photo neither shown nor selected unchanged, the
  floating list inside the window; every tenth step picture = settings and undo + redo = records; twice closed and opened
  again): seeds 1–10, 300 and 700 steps, about 6,600 steps, 450 pictures rendered again, 280 records read again after
  closing. Real faults found: #1, #2 and the open ones; the other FAULT lines of the first runs were the script's own
  (undo counted as touching another photo, an empty list of files). Seeds 7, 8, 9 and 6 (second run): 0 faults.
  Seeds 11–16 × 1000 were started and stopped at the integrator's word: no result.

## Differences from the agreed mock-up (`mockup/Main.dc.html`) and Lightroom's screens

| Mock-up | Built |
|---|---|
| Rows: 風景, 物件 (S), 筆刷, 線性漸層, 放射漸層, 範圍 | 風景, 筆刷, 線性漸層, 放射漸層, 物件 (no key), 範圍 |
| 範圍 opens 亮度範圍, 顏色範圍, 深度範圍 | 亮度 · 高光, 亮度 · 陰影, 深度 · 近景, 深度 · 遠景, 顏色範圍 |
| 所有人 opens the person's page too (parts for everybody, as Lightroom) | 所有人 makes the mask at once, whole persons only |
| A row reads 「遮罩 1 · 人物 1」 | 「遮罩 1」 (owner 14:04: so) |
| Components numbered (筆刷 1, 人物 1) | not numbered, except persons |
| Row: 隱藏 / 顯示 and 刪除 as words | an eye and ⋯ (重新命名, 複製, 複製並反轉, 反轉, 相交於…, 刪除), as the plan C.3 |
| 加入 / 減去 open a strip of six kinds in the list | a menu with every kind |
| A brush component: 大小, 羽化, 流量; others: 羽化, 邊緣 | no 流量, no 邊緣 |
| Under a brush: 「在照片上：滾輪改大小，Shift＋滾輪改羽化」 | no such line |
| 預設集 ▾ beside the mask's name | not there |
| 亮度 ▸ 曲線; 效果 with 除霧; 細節 with 銳利度, 雜訊 | not there (owner: next version) |
| A sentence when parts are missing (「這個人閉著眼睛…」) | parts not found are simply not offered |
| A line 「已建立「…」」 over the photo | the status line only |
| 回到清單 only while the list is docked | always while there are masks |
| Two buttons RGB 直方圖 / 明暗分區 | the picker with five scopes |
| The list floats 304 px wide, pulled out after 24 px | 300 px, after 12 px |

## Not checked (stopped before)

- The edit panel by hand beyond what `test_edit_panel33` (18, run: OK) and `test_scopes33` cover: the resets on a real RAW
  against JPEG / HEIF / TIFF, face ticks of 明暗分區 with real faces. Looked at only: Ctrl+0 on both pages and across them,
  Ctrl+1…4 from the mask page, the five scopes on the mask page, R G B under the pointer in 效果 / 原圖 / 比較 and with
  each tool (it is not shown while the object tool is in hand: its sheet covers the photo; not repaired).
- Export and batch started on purpose while masks are edited (only as the walk happened to do it).
- The real models in the window (persons and the object model were stood in for everywhere), macOS, Windows, a real
  touchpad, the drag of the list from docked on a real window system.
- `test_edit_qa28` and the whole suite were not run here after these changes (memory; GitHub's run).
- English "Tone" for 色調 of white balance (Lightroom: Tint) and "Exposure EV" on two lines at the narrowest panel: seen,
  older than 3.3, not touched.

## Tests run here (one module at a time, offscreen) at the last commit

`test_qa_window33` 18 OK · `test_mask_page33` 26 OK · `test_mask_list33` 25 OK · `test_mask_object33` 12 OK ·
`test_mask_person33` 14 OK · `test_mask_scopes33` 5 OK · `test_mask_decisions33` 4 OK · `test_mask_colour33` 5 OK ·
`test_mask_numbers33` 6 OK · `test_people_select33` 42 OK · `test_ai_masks28` 21 OK · `test_edit_panel33` 18 OK ·
`test_shortcuts25` 28 OK · `test_languages28` 2 OK. `scripts/audit_sources.py` passes.

## For the integrator

- Shared files touched, all small: `crop_tool.py` (`_delete_pressed`, `_mask_has_keys`), `ai_masks.py` (two `except
  CancelledError: raise`), `brush_wheel.py` (4 lines), `tool_search.py` (keywords), `mask_page.py`, `mask_object.py`,
  `ui_strings.json` (+1 string), `benchmarks/integration32/walk.py` (one `hasattr`, the mask page is no scroll area).
- New: `tests/test_qa_window33.py`, `benchmarks/integration33/{walk33,looks33,settings_trip}.py`.
- OBJECT-3.3.md's owner summary still says 「物件」（快捷鍵 S）: the ledger text should lose it.

## Continued on `integration/3.3` (2027-01-02, integrator)

- Walks with the check for a held edit: seeds 11 to 16, 600 steps each: no held edit. Seed 16 met Open 2 again (a slider, step 314). Seed 11's "untouched" is the script's (Ctrl+Y among the
  mask page's keys is a step of the history). Menu entries had Simplified tool tips after a change to English once; Qt does not show them.
- Repaired, with a test (`BroughtBack`): a gradient taken by its middle, moved and brought back to exactly where it was never ended its
  edit (the release was told only when the place differed, since 2.8): preview and history waited for the next edit. It explains a held
  edit as in Open 1, but those two walks had the mask brush in hand, so that Open 1 is not shown to be this one.
