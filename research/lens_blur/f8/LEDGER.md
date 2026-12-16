# Lens Blur F8 · 研究帳本

- 擁有者：Claude agent（Lens F7／F8 聊天室）
- 分支：`research/lens-blur-f8`，從 F7 `ac734a5` 分出（2026-12-17 04:30 台北時間以 `git ls-remote` 核對：F7 遠端 HEAD 仍為 `ac734a5`）
- 產品線另行處理：`product/lens-native-2.3.3`，草稿 PR #18。F8 與它分開提交、分開判定。

| # | 時間 | 內容 | 測試 |
|---|---|---|---|
| 1 | 2026-12-17 06:40 | 消融階梯、對焦／深度尺度診斷、重複模糊防護、局部 alpha refinement（`551849e`） | 完整 unittest 通過（1 項為預期的跳過） |
| 2 | 2026-12-17 08:00 | 修正：分層路徑的不連續 view 會讓原生合成丟出錯誤，改走 NumPy＋回歸測試；R2／hybrid 40 MP、61 MP 效能；視覺包與檢視頁；REPORT | 見 REPORT |

## 判定

- **採用為研究結論**：深度形狀是主瓶頸；舊點選評測有偏差；在 AI 深度下 ±0.04 平台仍較好；hybrid 在 AI 深度下 −14%。
- **不採用**：F8 alpha refinement（沒有收益）；flip TTA（沒有收益）。
- **選用、不預設**：重複模糊防護（−2.7%，估計器接受 9/25 景，清晰原圖誤判 2/25）。
- **不能進產品**：hybrid 在 61 MP 放大樣本上峰值 5.8 GiB、需 371 s。

## 沒有做的項目

- Lightroom 對照、H01–H30 盲評。
- 實體 GPU 與 M4／RTX 3080。
- Studio 介面整合（低可信度顯示、100% 比較）。
- 建築與文字的真值場景。

## 重現

1. 先依 F7 REPORT 準備模型與 X-T5 work 資料夾。
2. 執行：

```bash
python -m research.lens_blur.f8.ablation MODELS OUT
python -m research.lens_blur.f8.focus_ablation OUT.json
python -m research.lens_blur.f8.depth_scale MODELS OUT.json
python -m research.lens_blur.f8.hybrid_perf WORK MODELS OUT.jsonl --pipeline r2|hybrid --size 40|61
python -m research.lens_blur.f8.package KIT MODELS PKG && python -m research.lens_blur.f8.viewer PKG viewer.html
```
