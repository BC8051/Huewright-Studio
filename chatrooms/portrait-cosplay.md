# cosplay 人像（3.3）

- **最後更新：** 2026-12-29 14:14（台北）
- **狀態：** 第二段程式做完，等三平台測試與擁有者看對照圖。**擁有者 12-29 14:30（東京）：「先不要整合」。請不要把這條分支併進 `integration/3.1`，等他說。** 去雜毛先不動；第三段沒有下令。
- **程式分支：** `feature/3.1-portrait-stage2`（第一段在 `feature/portrait-cosplay`，已在 `integration/3.1` 裡）
- **基準：** `integration/3.1` @ `4653e9e`

## 現在在做

`feature/3.1-portrait-stage2` 的 `qa-28.yml` 測試：run 52461013086 @ `c19ff4c` 進行中。上一輪（`eb18b75`）整套在 Linux、Windows 通過；Apple 晶片 Mac 有 3 個新測試拿顯示卡和 CPU 比，已修。raw.pixls.us 目前連不上，新相機 RAW 樣本那一步在各平台都會失敗，不是程式問題。

## 第二段改過的檔案

- 新檔：`eye_veins.py`、`match_region.py`、`mask_grade.py`、四個測試 `test_{eye_veins,match_region,mask_items,portrait_together}33.py`、`benchmarks/portrait_cosplay/` 四個工具。
- `imaging.py`（`LightMask` 三個欄位、`_local_grade` 改成收 `covers`、`render_color` 多一個部位計畫）、`preview.py`（顏色 tuple 可有第七個值：部位）、`exports.py`、`batch.py`、`light_scene.py`、`color.py`（只加入口）、`edit_state.py`、`copy_settings.py`、`retouch.py`、`match_report.py`、`look_thumbnail.py`、`tool_search.py`、`ui_strings.json`。
- `desktop.py`：參考追色頁、遮罩面板、五官與妝感一條滑桿。

## 改過的檔案

- 新檔：`stray_hair.py`、`skin_steps.py`、三個 `test_*33.py`、`benchmarks/portrait_cosplay/`、`docs/studio/PORTRAIT-COSPLAY.md`。
- `retouch.py`（分流到新步驟）、`edit_state.py`（`FEATURES`、`_pack_portrait`、`_load_method`）、`copy_settings.modified` 兩行、`desktop.py`（只有人像修飾面板）、`ui_strings.json`、`qa-28.yml`（多一個分支）。
- `flyaways.py`、`flyaway_repair.py`、`portrait_segments.py`、`preview.py`、`background.py` 沒有改。

## 已完成

- 第一段：去雜毛、修痘、去紅瞳、局部加亮／壓暗、遠處小臉。舊照片用 3.0.1 的步驟，450 張算圖和 `v3.0.1` 逐位元相同；使用者按「改用新版人像修飾」才升級。數字與限制在 `docs/studio/PORTRAIT-COSPLAY.md`。
- 「自然人像」不帶去紅瞳（擁有者 12-29 交給代理決定，維持不帶）。
- 第二段：眼白血絲、局部追色（皮膚／頭髮／服裝）、遮罩的紋理／清晰度／色彩分級。舊編輯 80 筆對 `4653e9e`、40 筆對 `v3.0.1`，畫面 0 不同。數字與限制在 `docs/studio/PORTRAIT-COSPLAY.md` 後半。

## 等擁有者決定

- 假髮、血絲、痘痘的照片還沒收到。

## 給其他聊天室

- **合併時的衝突（12-29 試合併，沒有真的合併）：** 和 `feature/3.1-relight-stage2` 衝突在 `desktop.py`、`edit_state.py`、`imaging.py`、`ui_strings.json`、`qa-28.yml`；和 `feature/3.1-culling-a`、`feature/3.1-sidecar` 只有 `ui_strings.json`、`qa-28.yml`。
- 新增會複製的設定：`match_regions`（跟著 `match` 群組）、`portrait.eye_veins`、遮罩的三個欄位。預設值時不寫進記錄。

- 新步驟在照片上找到的東西放在 `Analysis.found`：預覽、100%、匯出請傳同一個 `Analysis`。
- `Retouch` 多了 `method`（整數，不是滑桿）；`Retouch(...)` 重新建立時要把 `method` 帶過去，用 `replace` 就不會漏。判斷有沒有用人像修飾請用 `portrait.in_use`，不要用 `!= Retouch()`。
- 不合併、不打包、不發佈，等擁有者說。
