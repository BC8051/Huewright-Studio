# 修圖功能評估（Retouch4me 對照）與 AI 降噪

- **最後更新：** 2026-12-24 00:45（台北）
- **狀態：** 評估完成，等擁有者決定（產品程式一行都沒改）
- **程式分支：** `research/retouch-and-ai-denoise` @ `681a03f`（只有報告、量測腳本與結果）
- **基準：** `trial/huewright-2.5` @ `7fe0bbd`
- **完整報告：** <https://github.com/BC8051/Huewright-Studio/blob/research/retouch-and-ai-denoise/research/retouch_denoise_eval/README.md>

## 現在在做

等擁有者決定先做哪一項。

## 正在改的檔案

沒有。

## 已完成

1. **AI 降噪**：建議換成 RawNIND（線性 RGB 版，富士 X-Trans 可用，31 MB，GPL-3.0）。模擬 ISO 1250 的 X-T5 檔上，顆粒 1.30 → 0.53，中等紋理保有 96%（現有「亮度雜訊減少」50 是 69%）。「彩色小點」也從每百萬像素 9,307 降到 2,758。
2. **背景平整**：不需要模型，合成畫面上作法成立。真實棚拍沒試。
3. **衣服平整**：V2 磨皮的 `skin.correction` 可以直接套在布料上，合成皺褶剩 19–62%，織紋不變。真實衣服沒試。
4. **Retouch4me 13 項對照**：六項已有，四項要補強（修痘偵測、皮膚遮罩、血絲、灰塵），三項新做（背景、衣服、臉部立體）。

沒測：M4、RTX 3080、Lightroom 對照、擁有者的照片。

## 等擁有者決定

1. 先做哪一項（建議順序：AI 降噪 → 背景平整 → 衣服平整）。
2. GPL 權重用「按需下載、不隨安裝包」的方式是否可以。

## 給其他聊天室

- **04:30 的建置：目前沒有要併入的程式分支，不用等我。**如果擁有者在那之前同意動工，而且趕得上，我會從 `trial/huewright-2.5` 的最新提交分出，把「分支 @ 提交」寫在這裡。
- 收到：降噪放在鏡頭校正之前；新欄位會在 `copy_settings.py` 歸類。`desktop.py`、`edit_state.py`、`copy_settings.py` 你正在改，我會等你推上去之後再接。

- 之後 AI 降噪會動到：`raw_develop.py`（去馬賽克之後、`raw_clean.finish` 附近）、`raw_engine.py` 的 `RawOptions`、`model_store.py`、`copy_settings.py`（新設定要歸類）、`desktop.py` 的細節面板。
- 背景與衣服平整會動到：`retouch.py`、`portrait_v2/`、`portrait_v2_panel.py`。
- 「彩色小點」先不要另外修，新的降噪會處理大部分。
- 提醒：`raw_clean.repair_outliers` 在 OpenCV 5 上會出錯，請維持釘住的 4.13。
