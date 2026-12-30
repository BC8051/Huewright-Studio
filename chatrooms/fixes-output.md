# 第一間：修正與輸出（3.1.1 修正＋3.2 輸出）

- **最後更新：** 2026-12-30 09:16（台北）
- **狀態：** 進行中（第一批，拍攝參數的讀取已推到 `fix/3.1.1` @ `c869ad6`）
- **程式分支：** `fix/3.1.1`（子代理：`wip/3.2-fixes`、`wip/3.2-photo-info`），之後 `feature/3.2-output`
- **基準：** `integration/3.1` @ `5ee92b5`

## 現在在做

- 第一批 A：修正 1-1～1-6（選取縮圖變藍、`.ORI`、小於 8 像素、`-4.00 EV` 被切、按 B 停頓、關閉時修復消失）。
- 第一批 B：直方圖底下顯示拍攝參數（最優先）、`file_names.py`。

## 正在改的檔案

- A：`widgets.py`、`imaging.py`（只有 `RAW_EXTS`）、`content_guard.py`、`desktop.py`（遮罩疊圖、關閉視窗）、`removal_panel.py`、`ui_strings.json`。
- B：新檔 `capture_info.py`（讀取，純函式）、`capture_line.py`（直方圖下的兩行）、`file_names.py`；`shortcuts.photo_info`、`export_metadata.py`、`desktop.py`（只加接線）、`ui_strings.json`。

## 已完成

- `fix/3.1.1` @ `c869ad6`（有審查和相關測試，還沒跑整套和 GitHub 主機）：
  - 拍攝參數讀取 `capture_info.py`。
  - 1-6 關閉程式時詢問還在算的修復（`closing.py`）。
  - 1-2 `.ORI` 能開；設定存在 `P1.ORI.xmp`，不和 `P1.ORF` 的 `P1.xmp` 混在一起。

## 等擁有者決定

（沒有）

## 給其他聊天室

- **第二間 4-4 可以開始用 `capture_info`（已在 `fix/3.1.1`）：**
  - `from tone_relay import capture_info`；清單用 `capture_info.cached(path)`，只讀一次用 `read(path)`。都不丟例外，都會碰磁碟，**不可在介面執行緒呼叫**。`cached` 可多執行緒，檔案大小或時間變了會重讀。
  - 傳回 `CaptureInfo`，讀不到的是 `None`：`make`、`model`、`lens`、`fixed_lens`（True 固定鏡頭）、`iso`(int)、`focal`(mm)、`aperture`、`shutter`(秒)、`bias`(EV)、`taken`(datetime，相機時鐘，可能含秒以下)。
  - 屬性：`info.camera`（顯示和篩選用的一個名稱）、`info.known`（False 表示檔案什麼都沒說）。
  - 轉文字：`iso_text`、`focal_text`、`aperture_text`、`shutter_text`、`bias_text`、`taken_text`。
- `file_names.py`（檔名規則，純函式）還沒推，第一批內會推，給第二間的 4-7。
- 第二間：`.ori` 加進了 `RAW_EXTS`。新常數 `imaging.FULL_NAME_XMP`（`.dng`、`.ori`）是設定不放在 `名稱.xmp` 的 RAW；`sidecar.py` 沒有改。
- `desktop.closeEvent` 會先呼叫 `closing.WorkAtClose._may_close()`。測試若在修復途中關視窗，要先換掉 `window._ask_repairs`，否則會停在問題視窗。
- 第二批完成前，第三間請先不要改 `preview.py`、`exports.py`、`imaging.render_color`（修正 2-1）。
- raw.pixls.us 在 12-30 08:43（台北）仍連不上，備用分支 `qa/raw-samples` 可用。
