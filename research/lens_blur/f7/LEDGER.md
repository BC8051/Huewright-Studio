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
| 2 | 2026-12-17 00:00 | 原生 exact（span／direct64）、融合節點合成、WebGPU 核心、arena 腳本、兩階段深度模組 | 測試同下 |
| 3 | 2026-12-17 00:45 | 後端 arena（520／1560／2560／40 MP／61 MP）、F3 包 9 景門檻（41/41 通過）、深度 arena（25 景）、REPORT | 完整 unittest 260 項（259 通過、1 跳過）；回退變體通過 |

## 判定摘要

- 通過：exact、span、direct64（最大差 1 code）。否決：fft、auto（最大差 679）、direct float32（最大差 4）。
- 深度：兩階段分塊不採用（hybrid 0.019887 對基準 0.019656）；flip TTA 讓 R2 改善 3.5%、hybrid 持平；信心圖最低 10% 像素的誤差約為其餘的 2 倍。
- 沒有：GPU 效能、實體 M4／RTX 3080、Lightroom、盲評、hosted CI。

## 環境備註

- 模型以 `scripts/stage_models.py` 及 ModelStore 依登錄的 SHA 下載（DA V2 FP32／Q4、BiRefNet Lite、LaMa、U²-Net-P、MODNet）。權重沒有進 Git。
- `tone_relay/assets/u2netp.onnx`（gitignored）由已核對的模型庫複製而來，供 `test_engine2` 使用；缺少這個檔案時，該測試在淺層 clone 中會失敗，這與 F7 無關。
