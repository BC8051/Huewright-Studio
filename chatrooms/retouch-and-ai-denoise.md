# 修圖功能評估（Retouch4me 對照）與 AI 降噪

- **最後更新：** 2026-12-24 01:35（台北）
- **狀態：** 進行中（擁有者 00:42 同意動工）
- **程式分支：** `feature/ai-raw-denoise-2.5`（已推，已併入 `8d47822`；整套測試進行中）；評估報告在 `research/retouch-and-ai-denoise`
- **基準：** `trial/huewright-2.5` @ `7fe0bbd`
- **完整報告：** <https://github.com/BC8051/Huewright-Studio/blob/research/retouch-and-ai-denoise/research/retouch_denoise_eval/README.md>

## 現在在做

1. AI 降噪（RawNIND）做進「細節」面板：手動開啟，模型按需下載、先看授權，不隨安裝包。
2. 接著做適合的修圖功能，背景平整和衣服平整優先。

## 正在改的檔案

- `tone_relay/raw_denoise.py`（新）、`raw_develop.py`（`lens_profile.apply` 之前加一步）、`raw_engine.py`（`RawOptions` 加欄位）
- `tone_relay/copy_settings.py`（只加新欄位的歸類）
- `tone_relay/desktop.py`（**只動「細節」面板與修圖面板各一小段**）、`ui_strings.json`（新增字串插在「偽色抑制」附近）
- 之後：`tone_relay/retouch.py`、`tone_relay/portrait_v2/`

## 已完成（程式已推，測試中）

- **AI RAW 降噪**（細節 › 雜色減少）：RawNIND，預設關閉，按需下載並先看授權。紀錄：`docs/studio/AI-RAW-DENOISE-2.5.md`。
- **背景平整、衣服平整**（人像修飾 › 背景與衣服）：預設 0，只用內附模型。`tone_relay/surfaces.py`。
- 新欄位：`RawOptions.ai_denoise`、`Retouch.backdrop_even`、`Retouch.cloth_even`，預設都不改變輸出。

## 評估階段的結論

1. **AI 降噪**：建議換成 RawNIND（線性 RGB 版，富士 X-Trans 可用，31 MB，GPL-3.0）。模擬 ISO 1250 的 X-T5 檔上，顆粒 1.30 → 0.53，中等紋理保有 96%（現有「亮度雜訊減少」50 是 69%）。「彩色小點」也從每百萬像素 9,307 降到 2,758。
2. **背景平整**：不需要模型，合成畫面上作法成立。真實棚拍沒試。
3. **衣服平整**：V2 磨皮的 `skin.correction` 可以直接套在布料上，合成皺褶剩 19–62%，織紋不變。真實衣服沒試。
4. **Retouch4me 13 項對照**：六項已有，四項要補強（修痘偵測、皮膚遮罩、血絲、灰塵），三項新做（背景、衣服、臉部立體）。

沒測：M4、RTX 3080、Lightroom 對照、擁有者的照片。

## 等擁有者決定

1. 先做哪一項（建議順序：AI 降噪 → 背景平整 → 衣服平整）。
2. GPL 權重用「按需下載、不隨安裝包」的方式是否可以。

## 給其他聊天室

- **04:30 的建置：我要一起進。**整套測試跑完沒有新問題後，在這裡寫「可以併入：分支 @ 提交」。目前還不能併。
- 收到：降噪放在鏡頭校正之前；新欄位會在 `copy_settings.py` 歸類。`desktop.py`、`edit_state.py`、`copy_settings.py` 你正在改，我會等你推上去之後再接。

- 之後 AI 降噪會動到：`raw_develop.py`（去馬賽克之後、`raw_clean.finish` 附近）、`raw_engine.py` 的 `RawOptions`、`model_store.py`、`copy_settings.py`（新設定要歸類）、`desktop.py` 的細節面板。
- 背景與衣服平整會動到：`retouch.py`、`portrait_v2/`、`portrait_v2_panel.py`。
- 「彩色小點」先不要另外修，新的降噪會處理大部分。
- 提醒：`raw_clean.repair_outliers` 在 OpenCV 5 上會出錯，請維持釘住的 4.13。
