# F5 · Lightroom 最小匯出清單（待使用者執行）

正式 Lightroom parity 仍為 **待驗**。本輪沒有任何 Adobe 輸出，所有對照只有 ToneRelay 自己的方法。請只在有授權的 Lightroom Classic 上執行，不要用滑桿數字當成等效條件。

## 1. 共同輸入（已在 F5 核對）

| 檔案 | 尺寸 | 位深／色彩 | 像素陣列 SHA-256 | 狀態 |
|---|---|---|---|---|
| ToneRelay-XT5-LR-Input.tif | 7752×5178 | RGB16、內嵌 sRGB ICC | f66653cd336c69ea75cef23fbf839d405f3c5564b3e4f532b0f594bbc34a137e | F5 由 X-T5 RAW（SHA b2a067e7…）以 Legacy、單執行緒重建，逐位相同 |
| F3 RGB16 對照包內 19 組 input.tif | 依 manifest | RGB16、sRGB ICC | 依 manifest.json | 本輪未取得 ZIP，未重新核對 |

容器 SHA 會因 ICC 時戳與壓縮不同而改變，請以回讀的 RGB16 陣列比對。

## 2. 最少需要的 Lightroom 輸出（先做這 3 張就能開始）

1. **X-T5 控制組**：匯入上面的 TIFF，不套 Lens Blur，直接匯出 16-bit TIFF、sRGB、無輸出銳化、同尺寸。用來確認色彩、亮度、方向沒有被 Lightroom 改動。
2. **X-T5 Lens Blur**：點選畫面中心 (0.50, 0.50) 對焦，圓形光圈、Boost 0、無貓眼、不手修。匯出設定同上。
3. **白假髮 cosplay/input.tif（901×1200）**：點選眼睛附近 (0.47, 0.36) 對焦，其他同上。

每張請記錄：Lightroom 版本、作業系統、GPU、Process Version、點選座標、Focal Range 範圍、Blur Amount、Bokeh 形狀、Boost、Cat Eye，以及深度視圖截圖一張。

## 3. 對照條件：比的是相同焦面與相近散景直徑，不是相同滑桿值

- 焦內區：先在兩邊各選三處明顯清晰的固定框，確認同一處在焦內。
- 散景直徑：找輪廓清楚、未剪裁的高光，以背景扣除後的線性二階矩算等效直徑 2√(2E[r²])。相差超過 5% 就列「未配準」，調整 ToneRelay Amount 後重算，不調整 Lightroom。
- 沒有點光源時，用三處固定背景邊緣的 10–90% 展寬配準，分組報告。
- 四個 100% 固定框：臉／焦內、細件（髮絲、角飾）、前景遮擋、背景高光。X-T5 沿用 benchmarks/lens_blur_xt5.py 的 crane / roof / focus / grid。

## 4. 匯入 ToneRelay 對照頁

把 Lightroom TIFF 放進 `D/` 目錄，檔名與 ToneRelay 端相同，執行既有的盲評包裝：

```bash
python -m benchmarks.lens_blur_panel_study ../sealed --pair ../B ../D ../panel-j01
```

工具會檢查 16-bit、方向、ICC、尺寸，並去除可識別軟體的 TIFF 說明。F5 對照頁（viewer.py）也可直接載入同尺寸外部圖做目視比較。

## 5. 判定

- 未取得上面第 2 節的輸出前：F5 一律標「研究版，Lightroom parity 待驗」。
- 30 景封存組 H01–H30 只在盲評時開封，不用來調參或挑演算法。F5 本輪沒有下載或開啟封存組。
