# 3.3 — the first run of the whole suite on the hosts (sub-agent "suite", 2027-01-02)

Branch `fix/3.3-suite`, from `integration/3.3` @ `1091ab8`. Run 53255399815 was the first run of all of 3.3 on GitHub; it failed on Linux,
Windows and the Apple-silicon Mac with the same seven tests, and on Windows with four more.

## 給擁有者的摘要

3.3 第一次在 GitHub 四台主機上跑完整測試時，有十一個測試沒過。逐一查過之後分成兩類：

- **測試過時（程式是對的，依您的決定改了版面）**：遮罩搬到自己的頁面之後，「編輯」頁的摺疊區最後一個是「細節」、頁面共十頁（遮罩是第十頁）、
  相簿欄在最小視窗是 175–178 px。這些測試已改成新的版面。
- **程式要修**：
  1. 「明暗分區」下面那句話：別台電腦的字型比較寬時，英文會超出兩行被切掉。現在字寬時這句話自動多佔幾行（上面的圖相應矮一點）；
     真的放不下才以「…」結尾，滑鼠移上去會顯示整句。中文與一般字型下的樣子完全沒變。
  2. 照片下方的篩選列：字型很寬時，整列會超出右邊界。現在放不下時四個欄位按比例分配寬度、不會超出，被截短的欄位滑鼠移上去會顯示完整文字。
     一般字型下沒有變化。
  3. 一個內部檢查在「還沒有遮罩頁的視窗」上會出錯，已修正（不影響畫面）。
- **主機本身的限制（不是 3.3 造成的）**：Windows 測試主機沒有字型，每個字母都畫成一樣寬的方塊；在那裡英文介面在最小視窗本來就比面板寬
  （3.2.0 也是，寬出的量相同）。這種主機上的英文寬度不列入檢查，中文照常檢查。

照片的像素、已存的設定、目錄檔都沒有動到。

## How the hosts' letters are reproduced here

- **Windows (Qt's offscreen platform has no fonts: every letter a box as wide as an M)**: a fontconfig configuration whose only font directory is
  empty, and `FONTCONFIG_FILE` pointing to it:

  ```
  <?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd">
  <fontconfig><dir>/tmp/nofonts/empty</dir><cachedir>/tmp/nofonts/cache</cachedir></fontconfig>
  ```
  `FONTCONFIG_FILE=/tmp/nofonts/fonts.conf QT_QPA_PLATFORM=offscreen PYTHONPATH=. python -m unittest discover -s tests -p 'test_x.py'`.
  Qt then reports a 12 px box for every letter (`horizontalAdvance('i') == horizontalAdvance('M') == 12`, "Hello world" 132 px against 64
  with the fonts of this machine). All four Windows-only failures and the zone sentence appeared here exactly as on the host
  (`FIXES-3.1.1.md` named the method; an empty `FONTCONFIG_FILE=` does the same, by accident).
- **Linux / macOS (real fonts, wider than this machine's)**: the same with the directory of DejaVu alone. The zone sentence failed here as on the
  Linux host (34 > 31; the host said 35.6 > 30.9). This configuration has no Chinese letters, so one test that counts lit pixels of Chinese names
  fails in it and nowhere else — an artefact of the simulation, not used further.
- In the new tests the letters are made wide with `QFont.setLetterSpacing`, so they say the same on every host.

## The eleven failures

| test | hosts | verdict | what was done |
| --- | --- | --- | --- |
| `test_albums32 … two_hundred_albums_at_the_smallest_window_in_three_languages` (178 ≠ 175) | all | test outdated | In 3.2.0 the filter row under the photo asked for 441 px of a 363 px middle, so the album column was always squeezed to its least, 175. 3.3 (`FitTexts`) made the row ask for what its words need (360 px in Chinese): 3 px are over and go to the column — 178 in Chinese, 175 in English. The test took the width before the column was shown (175, its hidden width). It now measures with the column open and asks what it is about: 200 albums with long names and three languages widen nothing (window 1030 × 670, column between its least 175 and the width before the albums, 178). |
| `test_edit_feedback25 … categories_follow_the_cloud_edit_panel` | all | test outdated | Fold order ends with `detail` (owner: the masks have a page of their own). |
| `test_edit_feedback25 … each_category_resets_only_itself` (KeyError `'mask'`) | all | test outdated | The four folds by their 重設 buttons as before; the category `mask` has no fold: it is reset through `_reset_grade_group('mask')`, which still exists, and the test still proves that it takes the masks and nothing else in one step. |
| `test_ui24_beta2 … fine_panel_follows_lightroom_order` | all | test outdated | Same order. |
| `test_geometry25 … the_crop_tool_has_a_button_and_a_page` | all | test outdated | `pages.count()` is 10: the mask page is the tenth (`mask_page.MASK_PAGE == 9`); the crop page stays the ninth (index 8), which the test still checks. |
| `test_integration31_pixels … the_preview_before_the_faces_are_known` | all | **program** | `MainWindow._render_snapshot` read `self.mask_page` without asking; it now takes a window without the page as one that hides nothing (`getattr`, as other code reached by stand-ins). Test unchanged. |
| `test_scopes33 … nothing_is_cut_off_in_any_language_at_the_narrowest_panel` | all | **program** | See "The zone sentence". The test keeps its condition; its helper passes the data to `zone_scope.layout` (new third argument). |
| `test_edit_panel33 … filter_row_under_the_photo_is_not_cut…` [en] | Windows | **program** + host | See "The filter row". With boxed letters the English words of the four need 417 px + of a 363 px row: no layout can show them whole. The row no longer leaves its bar (it did: right edge 417 of 363); with boxed letters, and only then, a word may be cut. With real fonts every condition of the test stands. |
| `test_edit_panel33 … profile_list_in_english_and_the_edit_page_are_not_cut` (scrolls sideways by 192) | Windows | host, on the base | With boxed letters the English edit page of **3.2.0** scrolls sideways by the same 192 px (rows older than 3.3: 亮暗溢位 + its values 484 px, 白平衡選取器 399, 顏色分級's four buttons 397, the download button of AI RAW 降噪 430 of 323). Measured with the same script on the 3.2.0 source and on 3.3, all pages: `[193, 192, 192, 235, 0, 24, 200, 150, 130]` against `[193, 192, 192, 235, 0, 24, 200, 150, 130, 67]` (the tenth is the new mask page); Chinese 0 everywhere but one older page (32, in both). The test does not measure on a host whose letters are boxes, as `test_lens_records31`, `test_eye_view31`, `test_qa31_window`, `test_colour_templates32` do. |
| `test_mask_page33 … nothing_is_cut_off_at_the_smallest_window` (44 px in English) | Windows | host | The row 主體 / 天空 / 背景 needs 359 of 323 px with boxed letters. English is not measured on such a host (both loops); Chinese is, and passes there. `mask_page.py` was not changed. |
| `test_mask_person33 … in_english` (check box not under the point) | Windows | test helper | With boxed letters the check boxes are 405 px wide in a 360 px panel. `Driven.place` (tests/test_edit_qa28.py) scrolled the whole widget into view, which moved its left end — where the test clicks — out of the panel. It now also makes the very point visible (3 lines). The test runs whole on every host. |

## The zone sentence (`zone_scope.py`, `grade_widgets.py`)

The place under the names held two lines of 12 px letters. The English sentences need three lines at 10 px with DejaVu and five with boxed
letters. Now:

- `layout(rect, font, data=None)`: with the data, the place is as tall as the sentence needs at its smallest size (10 px), never less than the two
  lines, and the graph is that much lower, down to `GRAPH` = 48 px. Where two lines are enough (Chinese, English with the fonts of Windows and
  macOS users) the layout is exactly the old one — `test_two_lines_where_the_letters_are_common` compares the rectangles.
- `written(rect, font, data)`: the size and the words as painted: the largest of 12/11/10 px at which the sentence is whole; when even the
  tallest place is too small, the longest beginning that fits, ending in "…".
- `cut`, `sentence_at`: the widget's tip is the whole sentence while the pointer is on a sentence that is cut.
- `zone_at(rect, font, position, data=None)`: the zones are found in the lower graph too (the widget passes its data).
- With boxed letters at the narrowest panel (250 px) the graph is about 100 px instead of 132 and nothing is cut.

## The filter row (`narrow_rows.FitTexts`, 2 lines in `desktop.py`)

3.3 gave each list and the tag field the least width its words need. With letters too wide for the row that made the row wider than its bar
(3.2.0 squeezed and cut, but ended at the bar). `FitTexts(bar, widgets, room=None)`: `room()` is the widest the bar can be while the window
keeps its size — `FitTexts.widest(splitter, part, bar)`: the splitter without the least widths of the other parts that are shown. While the
words of all fit in that, nothing changes. When they do not, each gets its share of the row in proportion to its words; the tip of one that is
cut says its words first, then its own tip (an event filter, as `SignButton` does; `toolTip()` itself is untouched, so the translations are).
The room does not depend on how wide the row happens to be, so narrowing does not feed on itself.

With the fonts of this machine, English at 1030 × 670 with a column open: the words need 3 px more than the row has (366 of 363); the shares take
1 px from each list, which still has room for its words (the 2 px of padding `LIST` has over what the test asks).

## Stand-in windows

Tests call four functions of `MainWindow` on stand-ins (`SimpleNamespace`, or unbound): `_render_snapshot` (test_integration31_pixels),
`_alert` (test_stability28), `_fit_note` (test_match_ui28), `_pace_key` (test_colour_mist_panel32). 3.3 changed only the first. Everything else
3.3 added to `desktop.py` that reads `self.mask_page`, `self.scopes.marked()`, `self.pointer_rgb`, `self.mask_tint` is reached from a built
window only.

**For the integrator:** `qa/3.3-records` changes the same line (`_render_snapshot(self, shot, *, seen=True)` … `if seen: optics =
self.mask_page.viewed(optics)`). The merge conflicts there; the two together are

```python
        page = getattr(self, 'mask_page', None)     # (a window that has no mask page yet, or a stand-in, hides nothing)
        if seen and page is not None:
            optics = page.viewed(optics)            # 3.3: 「隱藏全部效果」 of the mask page, in what is looked at only
```

`qa/3.3-window` merges without conflict (checked with `git merge-tree`); it does not touch my files and I did not touch `mask_page.py`,
`mask_object.py` or `tests/test_qa_window33.py`.

## Was anything else waiting on the hosts?

The run did not stop at the first failure: the unit run is cut into parts of 7–8 modules and `--keep-going` ran them all (Linux: 32 parts, 5 of
them failed, the 7 tests above; Windows: 7 parts failed, the 11 above). So the list was complete for those two hosts. The Apple-silicon Mac,
whose log came later, failed with the same seven as Linux.

To be sure of my own changes and of the simulation, every module that builds the window and checks layout, texts, folds, pages, rail or the
smallest window was to be run here, one module a process, with the fonts of this machine and with boxed letters. The integrator stopped the
work at 18:14 for the integration, so the second half is not complete:

- **Fonts of this machine: 51 of 51 modules pass** (at `9768753`): `test_albums32`, `test_audit30a`, `test_camera_updates32`, `test_capture_line32`, `test_card_import_dialog32`, `test_client_proof_dialog32`, `test_colour_mist32`, `test_colour_mist_panel32`, `test_colour_templates32`, `test_compare32`, `test_delete_next28`, `test_edit_feedback25`, `test_edit_panel33`, `test_edit_qa28`, `test_edited_filter28`, `test_export_versions_window32`, `test_eye_look32`, `test_eye_view31`, `test_fuji_settings32`, `test_geometry25`, `test_glow2_31`, `test_group_view32`, `test_integration31_window`, `test_languages28`, `test_lens_database32`, `test_lens_records31`, `test_mask_decisions33`, `test_mask_list33`, `test_mask_numbers33`, `test_mask_page33`, `test_mask_person33`, `test_mask_scopes33`, `test_narrow_rows32`, `test_new_cameras301`, `test_open_rules32`, `test_photo_filter32`, `test_portrait_v2`, `test_qa32_window`, `test_raw22`, `test_rays_panel31`, `test_relight2_wiring31`, `test_scopes33`, `test_shortcuts25`, `test_social_window32`, `test_stability28`, `test_steps32`, `test_suite33`, `test_ui24_beta2`, `test_value_column32`, `test_virtual_copies32`, `test_workspaces25`.
  (`test_narrow_rows32` failed once in between — my own helper `widest` was counted as an eleventh sign; it became `FitTexts.widest` and the
  module passes.)
- **Boxed letters (the Windows host), passed — 13 modules in the inventory run**: `test_albums32`, `test_audit30a`, `test_camera_updates32`, `test_capture_line32`, `test_card_import_dialog32`, `test_client_proof_dialog32`, `test_colour_mist32`, `test_colour_mist_panel32`, `test_colour_templates32`, `test_compare32`, `test_delete_next28`, `test_edit_feedback25`, `test_edit_panel33`.
- **Boxed letters, passed when run singly while repairing, before the last commit** (which only moved `widest` into `FitTexts`; not run
  again with boxed letters after it): `test_mask_page33`, `test_mask_person33`, `test_scopes33`, `test_suite33`.
- **Boxed letters, failed: none** of those that ran.
- **Boxed letters, NOT reached (34 modules)**: `test_edit_qa28`, `test_edited_filter28`, `test_export_versions_window32`, `test_eye_look32`, `test_eye_view31`, `test_fuji_settings32`, `test_geometry25`, `test_glow2_31`, `test_group_view32`, `test_integration31_window`, `test_languages28`, `test_lens_database32`, `test_lens_records31`, `test_mask_decisions33`, `test_mask_list33`, `test_mask_numbers33`, `test_mask_scopes33`, `test_narrow_rows32`, `test_new_cameras301`, `test_open_rules32`, `test_photo_filter32`, `test_portrait_v2`, `test_qa32_window`, `test_raw22`, `test_rays_panel31`, `test_relight2_wiring31`, `test_shortcuts25`, `test_social_window32`, `test_stability28`, `test_steps32`, `test_ui24_beta2`, `test_value_column32`, `test_virtual_copies32`, `test_workspaces25`. All of these passed on the Windows
  host in run 53255399815 except the ones in the table above, and I changed nothing they use but `Driven.place` (tests/test_edit_qa28.py,
  used by `test_edit_qa28` and the 3.3 mask tests), `narrow_rows.FitTexts` and `zone_scope`; still, not run is not passed.

The command, one module a process (never several at once on the work machine):

```
mkdir -p /tmp/nofonts/empty
printf '<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n<fontconfig><dir>/tmp/nofonts/empty</dir><cachedir>/tmp/nofonts/cache</cachedir></fontconfig>\n' > /tmp/nofonts/fonts.conf
for m in test_edit_qa28 test_edited_filter28 test_export_versions_window32 test_eye_look32 test_eye_view31 test_fuji_settings32 test_geometry25 test_glow2_31 test_group_view32 test_integration31_window test_languages28 test_lens_database32 test_lens_records31 test_mask_decisions33 test_mask_list33 test_mask_numbers33 test_mask_scopes33 test_narrow_rows32 test_new_cameras301 test_open_rules32 test_photo_filter32 test_portrait_v2 test_qa32_window test_raw22 test_rays_panel31 test_relight2_wiring31 test_shortcuts25 test_social_window32 test_stability28 test_steps32 test_ui24_beta2 test_value_column32 test_virtual_copies32 test_workspaces25 test_mask_page33 test_mask_person33 test_scopes33 test_suite33; do
  FONTCONFIG_FILE=/tmp/nofonts/fonts.conf QT_QPA_PLATFORM=offscreen PYTHONPATH=. python -X faulthandler -m unittest discover -s tests -p "$m.py" 2>&1 | grep -E '^(FAIL|ERROR|Ran|OK|FAILED)'
done
```
(without `FONTCONFIG_FILE` for the fonts of the machine).

Already failing on the base: nothing in these modules fails on 3.3 with the fonts of this machine. What the base has and 3.3 keeps, seen only
with boxed letters: the sideways scroll of every English page (above). On the work machine two tests of `test_edit_feedback25` failed at first
because the film assets (git-ignored) were not linked into this worktree — the environment, not the program; linked, they pass.

## Not verified

- No run on GitHub: `qa-28.yml` runs on pushes to `feature/3.3-*` and `integration/3.3` only, not on `fix/*`. Everything above was run on the work
  machine (Linux, aarch64, PySide6 6.10.2) with its fonts and with the two simulated font sets. macOS' real fonts are not simulated; the zone
  sentence holds at any width of letter by construction (tested with letter spacings 1–14 px).
- The whole suite was not run here (the machine cannot); the modules run are listed above, and the boxed-letter run stopped after 13 of 51.
- The mask page and the page of one person in English with boxed letters still scroll sideways (67 / 76 px), as every older page does on such a
  host. Not repaired: it needs changes in `mask_page.py`, which two other agents are changing, and no real Windows or Mac has such letters.

## Open questions for the owner

None that block. One to note: on a computer set to much larger text than usual (Windows "make text bigger" well above 100 %), English rows of
the edit page and of the mask page can become wider than the panel and scroll sideways — this was so in 3.2.0. If that matters, it is a task of
its own (the rows would give up words for signs, as the rows above the photo do).
