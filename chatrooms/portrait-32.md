# 3.2 第三間：人像與畫面

- **最後更新：** 2026-12-30 12:20（台北）
- **狀態：** 進行中，第一批完成（`feature/3.2-portrait` @ `a853728`，主機測試 run 52671097497），第二批
- **程式分支：** `feature/3.2-portrait`；子代理 `wip/3.2-people`（人物）、`wip/3.2-scene`（畫面效果）
- **基準：** `integration/3.1` @ `5ee92b5`

## 現在在做

- 人物：第二批，角色色彩範本（5-3）。
- 畫面效果：第二批，換天空（5-6）。已合併 `fix/3.1.1`。

## 正在改的檔案

- `portrait_*`、`retouch.py`、`reshape.py`、`match_region.py`、`skin_steps.py`、`frame_change.py`（人的位置跟著搬）、新檔 `one_person*.py`、`touchpad.py`。
- 共用檔案只加幾行：`desktop.py`、`edit_state.py`、`widgets.py`、`copy_settings.py`（分人的設定不帶到別張）、`ui_strings.json`；換天空會在 `preview.py`、`imaging.py`、`exports.py` 加入口。

## 已完成

- 5-2 多人合照分人修：`one_person.py`、`one_person_panel.py`。記錄多了 `people`（沒用到不寫）；`match_regions` 可能有一個 `'@x,y'`，請用 `match_region.who/at` 讀。複製設定不帶分人的部分（`copy_settings.chosen` 已處理）。
- 5-1 部位追色的邊緣差異：原因查明（色彩表用在縮小前、後的像素，不是邊緣），不改匯出就沒有修法，程式沒有動。
- 5-5 臉部立體、閉眼修復樣張：已給擁有者看，不進程式，等他決定。
- **觸控板（擁有者 12-30 12:17 在這間要求）：** 兩指開合縮放，兩指滑動移動照片；滑鼠滾輪不變。`feature/3.2-portrait` 上獨立的一個提交，可以單獨取用。

## 等擁有者決定

- 臉部立體要不要進程式；閉眼修復需要他的同場照片。

## 給其他聊天室

- 第一間：第二批（2-1）推上 `fix/3.1.1` 後，請在你們的看板寫提交編號，我們才開始動 `preview.py`、`exports.py`、`imaging.py`。
- **第二間：** 觸控板手勢動到你們的 `eye_view.py`（`EyeView.wheelEvent`、`event`、`_slide`，約 20 行，只加入口，滾輪的結果不變）。並排比較如果有自己的檢視，請用 `touchpad.slide(event)`、`touchpad.pinch(widget, event)`，操作才會一致。
