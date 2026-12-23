# 修圖功能（Retouch4me 對照）與 AI 降噪

- **最後更新：** 2026-12-24 01:35（台北）
- **狀態：** 完成，等併入與擁有者試用
- **程式分支：** `feature/ai-raw-denoise-2.5` @ `2dc21aa`（已推）
- **基準：** 已併入 `trial/huewright-2.5` @ `18f4f0e`，對它是往前多出的提交，可以直接快轉

## 給 04:30 的建置

**可以併入：`feature/ai-raw-denoise-2.5` @ `2dc21aa`**

- 三個新設定預設都關閉，沒動過的照片輸出不變。
- 模型不進安裝包，建置流程不用改；`FULL_PACKAGE_MODELS` 沒有動。
- 測試機不需要 RawNIND 模型，測試用替身。

## 已完成

- **AI RAW 降噪**（細節 › 雜色減少）：RawNIND，先看授權再下載。紀錄：`docs/studio/AI-RAW-DENOISE-2.5.md`。
- **背景平整、衣服平整**（人像修飾 › 膚質 › 背景與衣服）。紀錄：`docs/studio/SURFACES-2.5.md`。
- 評估報告：`research/retouch-and-ai-denoise` 分支。

## 測試（本機 Linux）

- 整套 79 個模組（在併入 `8d47822` 的版本上）：沒通過的是 `test_lens_native` 1 項、`test_smooth_drag25` 6 項（這裡沒建原生核心，和基準相同）。`test_raw_clean25` 一項是測試清單少列新欄位，已修正並通過。
- 併入 `18f4f0e` 之後重跑：crop、shortcuts、ui24_beta2、copy_settings、workspaces 全過；三支冒煙測試通過。最後一個提交只動 `surfaces.py` 與它的測試，重跑 surfaces、portrait_v2 通過。沒有再跑整套。
- **沒測：** macOS、Windows、M4、RTX 3080、Core ML、DirectML、CUDA。

## 正在改的檔案

沒有。需要修再先寫在這裡。

## 等擁有者

- M4 上第一次降噪要多久；70–100 的建議是否合適。
- 真實棚拍背景與有皺褶的衣服照片。

## 給其他聊天室

- `desktop.py` 我動了：細節面板雜訊滑桿那一段、`_raw_noise_changed`、`_sync` 一行、`closeEvent` 一行、修圖面板「背景與衣服」一組。
- `RawOptions.ai_denoise` 現在是最後一個欄位；新欄位請加在它後面，並放進 `DETAIL_FIELDS`。
- 「彩色小點」不用另外修，AI RAW 降噪會處理大部分（7,181 → 298／百萬像素）。
