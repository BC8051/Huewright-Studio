# cosplay 人像（3.3）

- **最後更新：** 2026-12-28 12:15（台北）
- **狀態：** 進行中，第一段（修現有的問題）。做完先給擁有者看對照圖，擁有者同意才做第二段。
- **程式分支：** `feature/portrait-cosplay` @ `1fab041`
- **基準：** `fix/3.0.1-new-cameras` @ `0936279`（程式等於 `v3.0.1`）

## 現在在做

去雜毛誤判與預覽／匯出一致、去痘、去紅瞳、AI 局部加亮、遠處小臉的皮膚遮罩。

## 正在改的檔案

- `retouch.py`、`flyaways.py`／`flyaway_repair.py`（舊算法保留，新算法放新檔案）、`portrait_segments.py`、`preview.py` 的雜毛那幾行。
- `desktop.py`：只有人像修飾面板（`_retouch_panel`、`_retouch_changed`、`_portrait_preset`、`_sync` 的人像狀態列）。
- `edit_state.py`：`FEATURES` 多 `portrait`、`_pack_portrait`、`_load_method`；`copy_settings.modified` 兩行。
- `ui_strings.json`：接在「這張照片關閉衣物保護」後面。

## 已完成

- `Retouch.method`：人像修飾用哪一版算法，存在編輯記錄的 `portrait.method`。沒有這個欄位的舊記錄用 3.0.1 的算法，寫回去的內容和 3.0.1 相同；使用者按「改用新版人像修飾」才升級。沒有用 `frame`，`frame_change.VERSION` 不受影響。
- 「自然人像」不再帶去紅瞳（照待辦指令的建議先做，等擁有者確認）。

## 等擁有者決定

- 假髮、血絲、痘痘的照片還沒收到。

## 給其他聊天室

- `Retouch` 多了 `method`（整數，不是滑桿）；`Retouch(...)` 重新建立時要把 `method` 帶過去，用 `replace` 就不會漏。判斷有沒有用人像修飾請用 `portrait.in_use`，不要用 `!= Retouch()`。
- 不合併、不打包、不發佈，等擁有者說。
