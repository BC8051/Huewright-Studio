# Lens Blur F7 · 研究帳本

- 擁有者：Claude agent（Lens F7 聊天室）
- 分支：`research/lens-blur-f7`
- 基準：F6 `825de965aa1e7f2aa7c809b5b2db79ae5ef2dce7`（2026-12-16 23:10 台北時間以 `git ls-remote` 核對，遠端 `research/lens-blur-f6` 與 `research/lens-blur-f5` = `ddb0ae0` 皆未變動）
- 範圍：A. Depth Intelligence；B. Native Optical Acceleration（可替換卷積後端）。R2 核心不換。R1 預設不變。不合併、不發布。
- 不重複：BokehMe、Dr.Bokeh 選型（F6 已完成）。DA3、MoGe、Depth Pro 先查既有結果。

## Checkpoints

| # | 時間 | 內容 | 測試 |
|---|---|---|---|
| 0 | 2026-12-16 23:15 | 開分支、建立帳本 | 無程式變更 |
| 1 | 2026-12-16 23:45 | 預先登記卷積門檻 `GATES.md`；`tone_relay/lens_convolve.py`（opencv／fft／direct／span／auto，預設 opencv）；C 參考 `tone_relay/native/lens_conv.c`；`bokeh_renderer` 改經後端呼叫（預設輸出不變） | 259 項 unittest 通過（1 項為「無原生庫」回退測試，另以 `TONERELAY_LENS_NATIVE=/nonexistent` 單獨執行通過）；F6 2560 px 重現：總 20.47 s、filter2D 16.78 s（82%），F6 記錄 20.86／15.89 s |
