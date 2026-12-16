# Bayer FP32 預覽一致性 · 產品整合候選（2.3.3 候選，未發布）

- 基線：`studio/2.3.2` = `f05168e82cf0f208415b1396915064cb8e2d7af5`（v2.3.2 / Build 20302），未修改。
- 整合分支：`product/raw-bayer-preview-parity-2.3.2`。研究來源：`research/raw-bayer-preview-parity` 修正提交 `9373692`（checkpoint `29d49bf`）。
- **只移植** `tone_relay/raw_engine.py` 的 Bayer 預覽修正與 `tests/test_raw22.py` 的 3 項回歸測試；研究分支的其他檔案（`research/`、帳本、合成 probe）沒有合併。版本號仍是 2.3.2 / 20302：這不是發布。
- 沒有混入 Native RAW H、Lens Blur、Lighting 或任何私人 RAW Lab 內容。

## 1. 程式變更

| 變更 | 來源 | 說明 |
|---|---|---|
| `_bayer_area_preview` / `_bayer_preview_scene` / `_area_weights` | 研究 `9373692`（原樣） | 2×2 Bayer、縮小 ≥2 倍的 FP32 預覽：各色依真實 CFA 位置在同一個 INTER_AREA 範圍內面積平均（R/B 以對雙線性綠色差平均），不再分相位縮小後重新 demosaic。縮小 <2 倍改走原生顯影再縮小。 |
| `recover_highlights(..., reduction=1.)` | 研究（原樣） | 預覽倍率下高光鄰域維持與全尺寸相同的實際範圍；預設 1 = 全尺寸行為不變。 |
| 預覽逐條進度與取消 | **產品整合新增** | 研究版只在開始/結束回報進度，編輯器只能在整張預覽算完後取消。改為每 512 列回報一次（與原生路線同一個階段名稱），`CancelledError` 可在條帶之間中止。新增測試 `test_bayer_preview_reports_strips_and_can_be_cancelled`。 |
| 預覽暫存記憶體 | **產品整合新增** | 相同的逐元素運算改為 in-place，`clipped` 累加器只在出現飽和時才配置。6 個 Bayer RAW 的預覽像素雜湊與修改前逐位元相同；70D 預覽函式 Python 配置峰值 245.8 → 181.1 MiB。 |

不受影響（程式路徑未改，且以下證據逐位元確認）：全尺寸顯影、100%／ROI 細節視圖（`load_photo` 不帶 `preview_side`，走全尺寸）、匯出、Legacy、X‑Trans、Quad/Nona Bayer、Monochrome、Linear DNG、LibRaw AHD/LMMSE 路線、Native F。`RawOptions` 結構沒有變，舊 catalog／XMP 設定可直接讀。

## 2. 真實產品路徑證據（Linux x86‑64，2 vCPU，Python 3.12.3，requirements.txt 鎖定版本）

`benchmarks/raw_preview_parity_product.py` 以 `tone_relay.imaging.load_photo` 在 2.3.2 基線與候選兩棵樹上各跑一次：編輯器縮圖 `PREVIEW=1560`（fit-to-screen）、全尺寸 render（100%/ROI 與匯出），以及 `export_photo` 的 TIFF／JPEG／Rendered Linear DNG。RAW 皆為 raw.pixls.us CC0，SHA-256 鎖定（四個沿用凍結 fixture，四個新增見 `EXTRA-FIXTURES.tsv`），執行前後 SHA 不變。

**縮圖對縮小全尺寸 PSNR（dB，顯示 RGB16，FP32 預設）**

| RAW | CFA | 2.3.2 | 候選 | Legacy（兩邊相同） |
|---|---|---:|---:|---:|
| Sony a7R V ARW | Bayer | 29.31 | **43.59** | 40.47 |
| Canon 70D CR2 | Bayer | 31.09 | **42.78** | 38.71 |
| Nikon Z 6 NEF（14bit lossless） | Bayer | 39.71 | **53.20** | 47.33 |
| Canon EOS R5 CR3 | Bayer | 37.54 | **50.26** | 42.07 |
| OM System OM‑1 ORF | Bayer | 28.91 | **39.44** | 34.67 |
| Panasonic GH6 RW2（1:1） | Bayer | 26.73 | **39.19** | 35.76 |
| Fujifilm X‑T5 RAF #6122 | X‑Trans | 49.99 | 49.99（像素相同） | 44.93 |
| Fujifilm X‑T5 RAF #7271 | X‑Trans | Studio FP32 拒絕此 CFA，兩邊都回退 Legacy（像素相同） | | 41.15 |

四個主要 RAW 另外測 linear 方法、高光 0/1、降噪 0.5、陰影 0.3、色溫 3200K／7500K：所有 Bayer 組合候選都高於 2.3.2（例：70D 3200K 29.16 → 40.01；Sony 7500K 28.04 → 41.77），X‑Trans 所有組合像素相同。

**逐位元相同（`compare-main.json`、`compare-other.json` 狀態 pass，0 問題）**
- 8 個 RAW × 所有設定的全尺寸 render 像素。
- 4 個主要 RAW 的 TIFF、JPEG、Rendered Linear DNG 匯出解碼像素。
- 所有 Legacy 縮圖；X‑Trans 所有 FP32 縮圖。
- 候選縮圖重跑可重現（同一樹兩次雜湊相同）。

方向／CFA phase：本輪 8 個真 RAW 的 flip 都是 0、CFA 都是 RGGB，所以方向與其他三種相位只由合成回歸測試覆蓋（四種 Bayer 排列 × flip 0/5，R/B 重心偏移 ≤0.02 px）。帶旋轉或 BGGR/GRBG 的真 RAW 是待補項。

## 3. 編輯器流程（offscreen Qt，`benchmarks/raw_preview_parity_qt.py`）

真 `MainWindow`、獨立設定檔，70D、X‑T5、Z 6：匯入 → 逐張切到 FP32 → 不等待地快速切換 9 次（舊預覽被取消）→ RAW 降噪編輯 + undo/redo → 引擎 undo 回 Legacy + redo。兩棵樹都 0 錯誤；快速切換後顯示的是正確快取；undo/redo 每一步都回到完全相同的像素；Legacy 與 X‑Trans 預覽像素兩邊相同。既有 `tests/qt_smoke.py --raw 70D`（含真 RAW 引擎切換、undo/redo）與 `tests/color22_smoke.py` 通過。

GUI 批次匯出沒有在這個 offscreen 腳本裡驅動（`_run_batch` 在此環境卡在一個 modal 步驟），批次與匯出改由上面的 `export_photo` 像素比對與單元測試覆蓋。

## 4. 已知行為變化（請審查者決定）

1. **RAW 降噪在 fit-to-screen 縮圖上不再改變像素。** 新路線不對縮圖做降噪；100%/ROI 細節視圖與匯出仍套用。量測（`NOISE-AT-PREVIEW-SCALE.json`）：縮小全尺寸在降噪 0 與 0.5 之間只差 47–55 dB，0 與 1 之間 39.6–48.4 dB；候選縮圖對「縮小後的降噪 1 全尺寸」仍有 35.7–45.0 dB，高於 2.3.2 縮圖對「降噪 0.5」的 27–40 dB（同一批 RAW 之外另含 Sony、Z 6）。可選方案：降噪 >0 時改走原生顯影再縮小（與全尺寸完全一致但較慢，本輪未量測），或接受目前行為。
2. **參考追色的縮圖統計會跟著變。** 批次追色與參考分析用 `load_photo(…, 1560)` 的縮圖取統計，Bayer FP32 來源的 cube 可能有小差異。本輪未量測，屬於待驗項。
3. **縮圖解碼時間與記憶體增加。** 同一台機器、新程序、基線／候選交替 5 輪（`PREVIEW-TIMING-ALTERNATING.json`）：

| RAW | 2.3.2 中位數 | 候選中位數 | 2.3.2 峰值 VmHWM | 候選峰值 |
|---|---:|---:|---:|---:|
| 70D | 0.875 s | 1.215 s | 192 MiB | 303 MiB |
| a7R V | 2.070 s | 2.526 s | 288 MiB | 471 MiB |
| Z 6 | 1.110 s | 1.208 s | 200 MiB | 329 MiB |
| OM‑1 | 1.357 s | 1.481 s | 197 MiB | 315 MiB |
| R5 | 0.811 s | 0.834 s | 187 MiB | 304 MiB |
| GH6 | 0.864 s | 0.970 s | 203 MiB | 315 MiB |
| X‑T5／#7271（未變） | 7.55／3.49 s | 7.38／3.53 s | 600／318 MiB | 600／318 MiB |

   Bayer 縮圖多 0.02–0.46 s、峰值多 111–184 MiB（只在解碼縮圖時），仍低於 X‑T5 FP32 縮圖本來就有的 600 MiB；全尺寸 render 的峰值本輪未另行量測。Legacy 時間與記憶體不變。

## 5. 測試

| 檢查 | 2.3.2 | 候選 |
|---|---|---|
| `python -m unittest discover -s tests` | 173 執行、1 error、1 skipped | 177 執行（+4 新增全過）、同一個 1 error、1 skipped |
| `tests/qt_smoke.py --raw 70D` | — | 通過 |
| `tests/color22_smoke.py` | — | 通過 |
| `compileall`、`scripts/audit_sources.py` | — | 通過 |

那 1 個 error 在基線一樣存在：`test_engine2.ModelTests.test_corrupt_import_is_rejected_and_pause_is_explicit`（本環境沒有主體模型）。skipped 1 項同基線。

## 6. 封裝驗收流程（待執行，本輪未觸發任何 workflow）

1. 審查並合入後，由維護者建立 2.3.3 整合分支，更新版本號與 `BUILD_INFO`，沿用 `release-232.yml` 的三平台建置矩陣（Mac Apple Silicon、Mac Intel、Windows x64）另立 `release-233.yml`。
2. 每個 ZIP 從 Release／Actions 重新下載到乾淨資料夾，核對 SHA-256，執行 `tests/packaged_smoke.py`，並至少用 70D、a7R V、X‑T5 開啟 RAW → 切 FP32 → fit 與 100% 檢視 → 調整 → 匯出 TIFF → 關閉重開 catalog。
3. 實機：Apple M4 與 RTX 3080 依 AGENTS.md 另外驗收；hosted runner 結果與實機分開記錄。發布維持 draft／prerelease 直到驗收完成。

## 7. 回退

- 程式回退：還原 `tone_relay/raw_engine.py` 到 `f05168e` 的版本即可，沒有資料格式或設定欄位變更。
- 使用者側：切回 Legacy 引擎（縮圖、全尺寸、匯出都和 2.3.2 一致），或使用正式 v2.3.2 安裝包。

## 8. 重現

```bash
git checkout product/raw-bayer-preview-parity-2.3.2
python3.12 -m venv venv && venv/bin/pip install -r requirements.txt
git worktree add --detach ../studio-base f05168e82cf0f208415b1396915064cb8e2d7af5
export QT_QPA_PLATFORM=offscreen OMP_NUM_THREADS=1
venv/bin/python benchmarks/raw_preview_parity_product.py run --studio ../studio-base --raw <RAWs> --exports --time 3 --output base.json
venv/bin/python benchmarks/raw_preview_parity_product.py run --studio . --raw <RAWs> --exports --time 3 --output cand.json
venv/bin/python benchmarks/raw_preview_parity_product.py compare base.json cand.json --output compare.json
PYTHONPATH=. venv/bin/python benchmarks/raw_preview_parity_qt.py 70D-full.CR2 X-T5.RAF Z6.NEF
```
