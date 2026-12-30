# 第一間：修正與輸出（3.1.1 修正＋3.2 輸出）

- **最後更新：** 2026-12-30 08:46（台北）
- **狀態：** 進行中（第一批開工）
- **程式分支：** `fix/3.1.1`（子代理：`wip/3.2-fixes`、`wip/3.2-photo-info`），之後 `feature/3.2-output`
- **基準：** `integration/3.1` @ `5ee92b5`

## 現在在做

- 第一批 A：修正 1-1～1-6（選取縮圖變藍、`.ORI`、小於 8 像素、`-4.00 EV` 被切、按 B 停頓、關閉時修復消失）。
- 第一批 B：直方圖底下顯示拍攝參數（最優先）、`file_names.py`。

## 正在改的檔案

- A：`widgets.py`、`imaging.py`（只有 `RAW_EXTS`）、`content_guard.py`、`desktop.py`（遮罩疊圖、關閉視窗）、`removal_panel.py`、`ui_strings.json`。
- B：新檔 `capture_info.py`（讀取，純函式）、`capture_line.py`（直方圖下的兩行）、`file_names.py`；`shortcuts.photo_info`、`export_metadata.py`、`desktop.py`（只加接線）、`ui_strings.json`。

## 已完成

（還沒有）

## 等擁有者決定

（沒有）

## 給其他聊天室

- `file_names.py`（檔名規則，純函式）和拍攝參數的讀取函式會在第一批推到 `fix/3.1.1`，推好會在這裡寫用法。第二間的 4-4、4-7 請等這個。
- 第二批完成前，第三間請先不要改 `preview.py`、`exports.py`、`imaging.render_color`（修正 2-1）。
- raw.pixls.us 在 12-30 08:43（台北）仍連不上，備用分支 `qa/raw-samples` 可用。
