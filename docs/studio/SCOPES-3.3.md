# Huewright 3.3 — 示波器（PLAN B），子代理 scopes 的紀錄

分支 `feature/3.3-scopes`（從 `integration/3.3` @ dea2fbb）。日期 2027-01-02。

## 給使用者看的摘要

1. **RGB 直方圖改成填色**（編輯頁上方那張，以及追色頁的「效果直方圖」）：每個色版的曲線下面有一層淡淡的顏色，三個色版
   重疊的地方是灰色，兩個重疊的地方是它們混出來的顏色（紅＋綠是黃、綠＋藍是青…），最上面是一條細線。跟 Lightroom 桌面版的
   畫法一樣，顏色是 Huewright 自己的。
2. **新的示波器「明暗分區」**（示波器選單的第五項）：一條填滿的亮度曲線，下面分成五區：黑色、陰影、中間調、亮部、白色，
   名字跟「亮度」的滑桿一樣，哪一區就是拉哪一支滑桿會動到的地方。下面有一句話只描述、不評論，例如
   「畫面有 7% 已經全黑，4% 已經全白，都沒有細節。」或「沒有全黑或全白的地方，畫面最多的是中間調（46%）。」
   滑鼠移到某一區，照片上那些地方會標出來；已經辨識過人臉的照片，每張臉有一條橘色的記號，標出那張臉落在哪一區
   （不會為了這個去跑辨識）。裁切、轉正之後算的是畫面上看到的那一塊；拉滑桿時即時跟著動。
3. **直方圖左上、右上角的小三角形**：畫面有全黑的地方時左邊亮起來，有顏色到頂的地方時右邊亮起來；按一下等於勾
   「亮暗溢位」，再按一下關掉。
4. **游標在照片上時，直方圖下面那一行改顯示該點的 R G B**（0–255，是編輯後畫面上看到的顏色；在「原圖」或「比較」
   左半邊則是原圖的顏色）。游標離開照片，就回到拍攝資料。放大、移動、裁切、旋轉之後都對得上。
5. 業主 2027-01-02 12:09 的決定已照做：中間調放寬（九成，L 0.415–0.641）；一句話的「全白」與旁邊的「白 y%」各自保留，
   句子改成「畫面有 x% …」，不會再讓人以為是「亮部的 x%」。

Ctrl+0 照舊把整塊收起來；原有的波形、分列波形、向量圖一個像素都沒變。

## What was done

| Checkpoint | Commit | Files |
| --- | --- | --- |
| B1 filled RGB histogram | 3802520 | `tone_relay/grade_widgets.py` (`fill_curves`, `HISTOGRAM_FILLS`), `tone_relay/widgets.py` (`Histogram.paintEvent`) |
| B2 scope 明暗分區 | f712014 | new `tone_relay/zone_scope.py`; `grade_widgets.ColorScopes` (mode `'zones'`, `set_shown`, `zone_data`, `marked`, `zone_hovered`); `desktop.py`; `ui_strings.json` |
| B3 clipping triangles | 72da890 | `grade_widgets.ColorScopes` (`corners`, `clip_clicked`, `set_clip_shown`); `desktop.py` 2 lines |
| Owner's answers: wider 中間調, sentence wording, R G B under the pointer | the commit after 4acfb13 | `zone_scope.py`, new `tone_relay/pointer_rgb.py`, `desktop.py` 3 lines, `ui_strings.json` |

### B1: the fill
One polygon a channel, drawn with `CompositionMode_Plus` in a dark tint of the channel; the three tints
(60,16,16) (16,60,16) (16,16,60) sum to a neutral (92,92,92), two of them to their mix. No overlap is worked out.
The fill is drawn without antialiasing (the antialiased line on top is its edge).

Paint time (offscreen raster, device pixel ratio 2, median of 380 paints, generated 1560×1040 picture;
script kept outside the repository, `eval-scopes/paint_time.py` on the work machine):

| Widget | before (dea2fbb) | after |
| --- | --- | --- |
| `ColorScopes` histogram 300×150 | 1.82 ms | 2.24 ms (2.30 ms with the triangles) |
| `widgets.Histogram` 300×76 | 0.87 ms | 1.19 ms |

With an antialiased fill it was 2.72 / 1.60 ms; that is why it is not. Counting (`ScopeData.sample`,
`Histogram.set_samples`) is unchanged.

### B2: where the zones end
The sliders 黑色 陰影 亮部 白色 act on the OKLab lightness L of a colour, in `color._cube_points`
(`tone_relay/color.py`, the four lines `l[:] += fine.highlights * .24 * smoothstep(.38, .88, l) * (1 - l)` …
`fine.blacks * .14 * (1 - smoothstep(.02, .49, l))`). `imaging.py` has only the local (mask) versions of 亮部/陰影,
on another luma with other ranges; the global sliders of the same names are the ones in `color.py`, and the zones go by those.
`zone_scope.EFFECTS` repeats the four weights; `tests/test_scopes33.Limits` measures the real sliders through
`build_cube` (129-point cube, greys on its lattice) and compares: the weights within 0.004 of L, the limits
that come out of the measured curves within 0.012 (0.03 for the last, where 白色 at +1 is cut at white).

The curve is drawn over L (not over the sRGB value as the RGB histogram is), so a zone is a straight piece.
A lightness belongs to the slider that moves it most, each slider measured against its own peak:

| Limit | L | as an 8-bit grey | Rule |
| --- | --- | --- | --- |
| 黑色 / 陰影 | 0.187 | 19 | 黑色 and 陰影 equally strong (each against its peak) |
| 陰影 / 中間調 | 0.415 | 76 | 陰影 falls below 9/10 of its peak |
| 中間調 / 亮部 | 0.641 | 140 | 亮部 reaches 9/10 of its peak |
| 亮部 / 白色 | 0.838 | 201 | 亮部 and 白色 equally strong |

**The nine tenths (`zone_scope.MIDDLE`) are the owner's decision of 2027-01-02** (the first version had three
quarters, L 0.467–0.594, the narrowest zone by far). The tone code has no slider of the middle: 陰影 and 亮部 meet at
L = 0.533 with half their strength each. 中間調 is "where neither 陰影 nor 亮部 is at its strongest" (曝光度 and 對比 are
its sliders). The five zones are now 19 / 23 / 23 / 20 / 16 % of the axis.

### B2: the rest
- **What is counted**: the same sample the match page's histogram gets in `desktop._follow_histogram` (every 4th pixel
  of the developed frame, through the geometry, inside the crop; while the crop tool is open, the window being drawn).
  `ColorScopes.set_shown` only keeps it; nothing is counted until 明暗分區 is the scope in view
  (`zone_data()` at paint). Cost when it is in view: 3.4 ms a frame for a 390×260 sample (lightness by two tables:
  `np.cbrt` alone took 4 of the first version's 10 ms) + 1.1 ms paint, on the interface thread, as
  `Histogram.set_samples` is.
- **The sentence** (`zone_scope.sentence`): seven forms, by `black` (all three channels 0), `white` (all three at the
  limit) and `topped` (any channel at the limit). `black` and `topped` are the definitions of `ScopeData.blacks` /
  `.whites`, counted on the part of the picture that is shown (so after a crop they differ from the read-out
  「黑 x% 白 y%」 beside 亮暗溢位, which is of the whole frame as before). Below 0.1 % it says 幾乎沒有; at 0, 沒有.
  The shares are of the picture and the sentence says so (「畫面有 3% 已經全白…」; the first version's 「亮部有 3%」
  could be read as 3 % of the highlights). 全白 is all three channels; one or two at the limit is
  「畫面有 x 的地方有顏色到頂，還不是全白。」. The read-out 「黑 x% 白 y%」 is as it was (owner: keep both).
  Then the zone with most of the picture and its share. A test goes through all forms in three languages
  against a list of judging words.
- **Hover**: `ColorScopes.zone_hovered` → `desktop._refresh_grade_overlay`, which takes `zone_scope.cover`
  (the zone of `preview_pixels`, on a copy of at most 750 px) as its `covers` when no point-colour range or mask
  overlay is shown: the same teal tint, the same `_grade_tint` cache, and 亮暗溢位 stays on top of it. Leaving the
  widget, another scope, or hiding it (Ctrl+0) takes the mark away.
- **Faces**: `shot.analysis.faces` when an analysis exists; never a detection (the window tests patch
  `desktop.analyze` to fail). The median lightness of the inner 60 % of a face's box, taken in the picture as shown
  (`zone_scope.Faces` puts the box through the geometry and the crop; a face with less than half of it in view
  has no tick). The places are kept while faces, geometry and crop are the same (a drag only brings new pixels).
  A tick is a line with a small head; a number beside it when there are several; the tooltip names the zone.
- **Narrow panel**: at the smallest window (1030×670; the scope is 293 px wide) the English names fit, the middle
  zone as "Mid" (new catalogue key 中間); the sentence is kept two lines and is set in 12, 11 or 10 px to fit
  (tested at 250 px in three languages).

### R G B under the pointer (`tone_relay/pointer_rgb.py`)
- `pointer_rgb.Watch(window, canvas)` is an event filter on the canvas (MouseMove, Leave, Hide, Paint): **no line of
  `widgets.py` is changed**, so nothing meets the other agents' changes to `Canvas.wheelEvent` and the canvas menu.
  It emits `changed((r, g, b) | None)`; `Watch.show_on(host)` puts a `Readout` (a label, transparent for the mouse)
  over the first row of `host` — the capture line — while there is a value, and hides it when the pointer leaves.
  `CaptureLine` itself is not changed.
- The point: `Canvas.image_point(position)` (zoom, moving, crop, geometry; None outside the photo or the crop).
  The pixels: `window.preview_pixels` (the settled preview's, in memory anyway); the photo as opened
  (`shot.photo.image`) in 原圖 and left of the line in 比較. 0–255, rounded from 16 bits. Nothing is rendered, no file
  is read (a test moves the pointer with `builtins.open` patched to fail and counts previews and jobs).
- A pointer that rests sees an edit: the canvas's repaint asks again.
- The tests compare the read-out with the pixel the canvas itself painted under the pointer (`canvas.grab()`), within
  3 of 255, at fit, zoomed to 3× and moved, cropped, turned a quarter, and in the three views.
- Limits, said plainly: at 100 % the canvas draws the full-size render and the value is of the preview-size
  frame at that place (the same picture, a reduced pixel); while a slider is held the value is of the last settled
  preview (the pointer is on the slider then, not on the photo). The numbers are of the working sRGB picture, not
  of the display profile.
- 0–255 as asked. Lightroom desktop shows percent; I think 0–255 is the better fit here because the rest of the
  program (取色, the tests, exports) speaks in 8-bit values. No text to translate: the letters R G B only.

### desktop.py (16 lines added, 1 changed)
`from . import zone_scope`, `from . import pointer_rgb`; in `_fine_panel` the picker's fifth item, three `connect`s and the two
lines that make `self.pointer_rgb` after `self.capture_line`; in
`_refresh_grade_overlay` two lines before `warning = …`; in `_follow_histogram` the cropped sample gets a name and
is also given to `self.scopes.set_shown(...)`.

## Tests run (this machine, one module at a time, `QT_QPA_PLATFORM=offscreen PYTHONPATH=.:tests python -m unittest <module>`)

| Module | Result |
| --- | --- |
| `test_scopes33` (new, 39 tests; the six of `PointerRGB` by real mouse moves in the window: pixels of both histograms, triangles, limits against the measured sliders, counts, sentence ×7 ×3 languages, marking, faces with crop/turn/straighten, widget pixels and hover, and in the real window: picker in three languages, another photo, crop, hover by mouse event → overlay on the canvas, triangle click, Ctrl+0 by key event, faces without detection, live while a slider is held) | 39 pass |
| `test_histogram_crop28` | 11 pass |
| `test_live_scopes28` | 4 pass |
| `test_languages28` | 2 pass |
| `test_capture_line32` | 22 pass |
| `test_shortcuts25` | 28 pass |
| `test_fuji_settings32` | 11 pass, 10 errors that are this worktree's, not the change's: `tone_relay/assets/demo_source.jpg` is not here (the same 10 on the commit before) |
| `test_edit_qa28` | **not completed here**: the process was ended by the system for lack of memory twice (exit 137). Its one test about this area, `Controls.test_the_histogram_key_on_the_edit_page`, run alone: pass |

Waveform, parade and vectorscope: the widget painted with the base commit's package and with this branch, same
picture, 300×150: SHA-256 of the pixels equal for all three (script `eval-scopes/modes.py` on the work machine, not in the repository).

## Not verified
- The whole suite (left to qa-28 on GitHub, as the brief says). `test_edit_qa28` in particular.
- A real screen: everything was painted by the offscreen raster engine. `CompositionMode_Plus` on a widget is
  expected to behave the same on macOS and Windows backing stores (both raster), but nobody has looked at it there,
  nor at 1x against 2x.
- Real photos and real faces: only generated pictures and hand-made face boxes. With a lens correction that moves
  the picture, a face box (found on the uncorrected photo) is off by what the correction moves; the inner 60 % and the
  median make that harmless in the cases I can think of, untested.
- The scope follows a RAW photo as any other (nothing in it looks at the file), untested with a RAW.
- Rule 3 of the brief (both workspaces): the classic workspace is gone since 2.8 (`desktop.py`, "Never shown: the
  tab row of the classic workspace"); there is one edit page and it is the one tested.

## For the integrator
- **Mask page** (`tone_relay/mask_page.py` on feature/3.3-mask-page, a second place with the graph and the line on top):
  for R G B there, one call where its capture line is made: `window.pointer_rgb.show_on(that_line)` (any widget; a
  `CaptureLine` gets the read-out over its row of four). For 明暗分區 there, see the next point but one.
- `ui_strings.json`: 14 new keys appended at the end of both language sections (明暗分區, 中間, seven sentences, two
  tooltips of the zones, two of the triangles, one of a face). The other branches append there too: a conflict
  at the two section ends is to be expected; keep both sides.
- `desktop.py`: the four places above. `edit-panel` moves the RAW look out of 細節: no overlap with these lines.
  `mask-page` keeps "histogram and capture line on top" of its page: if it builds a second `ColorScopes`, it needs
  the same `set_shown` call and the `zone_hovered` / `clip_clicked` connections; if it re-parents `self.scopes`,
  nothing else is needed.
- `_refresh_grade_overlay` requires `pages.currentIndex() == 1` (the edit page). If the mask page is another index,
  the hover mark and the clipping warning do not show there until that condition knows the new page.
- No record, no setting, no pixel of a photo is touched: nothing to check for 3.2.0 compatibility.

## Questions for the owner
None open. Answered 2027-01-02 12:09: 中間調 wider (done), R G B under the pointer (done), 全白 and 「白 y%」 both kept (sentence reworded).
