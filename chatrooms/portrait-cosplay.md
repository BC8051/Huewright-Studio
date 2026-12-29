# cosplay 人像（3.3）

- **最後更新：** 2026-12-29 08:33（台北）
- **狀態：** 進行中，第二段（擁有者 12-29 09:29 東京時間同意）：眼白血絲、局部追色、遮罩加項目。去雜毛先不動（擁有者：先等等）。
- **程式分支：** `feature/3.1-portrait-stage2`（第一段在 `feature/portrait-cosplay`，已在 `integration/3.1` 裡）
- **基準：** `integration/3.1` @ `4653e9e`

## 現在在做

兩個子代理：`wip/p2-match`（局部追色）、`wip/p2-masks`（眼白血絲、遮罩的紋理／清晰度／色彩分級）。

## 正在改的檔案（第二段）

- 新檔：局部追色與血絲各一個模組、測試。
- `imaging.py`（`LightMask`、`_local_grade`、`render_color` 的遮罩與局部追色那幾段）、`preview.py`、`exports.py`、`batch.py`、`edit_state.py`、`copy_settings.py`、`retouch.py`（多一個滑桿欄位）。
- `desktop.py`：只有參考追色頁、遮罩面板、五官與妝感的一條滑桿。

## 改過的檔案

- 新檔：`stray_hair.py`、`skin_steps.py`、三個 `test_*33.py`、`benchmarks/portrait_cosplay/`、`docs/studio/PORTRAIT-COSPLAY.md`。
- `retouch.py`（分流到新步驟）、`edit_state.py`（`FEATURES`、`_pack_portrait`、`_load_method`）、`copy_settings.modified` 兩行、`desktop.py`（只有人像修飾面板）、`ui_strings.json`、`qa-28.yml`（多一個分支）。
- `flyaways.py`、`flyaway_repair.py`、`portrait_segments.py`、`preview.py`、`background.py` 沒有改。

## 已完成

- 第一段：去雜毛、修痘、去紅瞳、局部加亮／壓暗、遠處小臉。舊照片用 3.0.1 的步驟，450 張算圖和 `v3.0.1` 逐位元相同；使用者按「改用新版人像修飾」才升級。數字與限制在 `docs/studio/PORTRAIT-COSPLAY.md`。
- 「自然人像」不再帶去紅瞳（照待辦指令的建議先做，等擁有者確認）。

## 等擁有者決定

- 假髮、血絲、痘痘的照片還沒收到。

## 給其他聊天室

- 新步驟在照片上找到的東西放在 `Analysis.found`：預覽、100%、匯出請傳同一個 `Analysis`。
- `Retouch` 多了 `method`（整數，不是滑桿）；`Retouch(...)` 重新建立時要把 `method` 帶過去，用 `replace` 就不會漏。判斷有沒有用人像修飾請用 `portrait.in_use`，不要用 `!= Retouch()`。
- 不合併、不打包、不發佈，等擁有者說。
