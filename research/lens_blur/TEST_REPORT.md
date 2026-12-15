# 驗證紀錄 · Lens Blur Lab 研究分支

以 [0f4a866](https://github.com/BC8051/ToneRelay-Studio/commit/0f4a866d32b1f7c25e28492ba04b99c72c07a05c) 的原始碼為本地封存點。最後一次跨平台光學核心為 [31da613](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49585573324)。後續增加評圖工具、兩個測試和文件，未更動這次跨平台測過的光學核心。

| 環境 | 實際測試 | 結果與限制 |
|---|---|---|
| 隔離的 Linux x86_64，Python 3.12.16 | python -m unittest discover -s tests -p 'test_*.py' | 201 項通過。包括 22 個 NumPy 核心案例與 2 個盲評工具案例。非整套平台驗收 |
| Linux 本地，Qt offscreen | 原版 tests/lens_blur_smoke.py | 2 張實際模型測試。改參數重用分析、筆刷 Undo/Redo、圖庫重開、跨圖貼上不沿用筆刷、批次 TIFF 與預覽完全相同，原始檔雜湊未變。存在無螢幕平台的 Qt 警告 |
| [Ubuntu 24.04](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49585573324/job/152688492291) | 14 項原版光學、22 項 R2、30 項 test_lens*、18 張真值比較、三個尺寸與小圖壓測 | 全過，14 包含在 30 內，不能重複相加。只上傳合成 [CI 成品](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49585573324/artifacts/16902343196)，保留期 14 天 |
| [macOS 26 arm64](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49585573324/job/152688492623) | Darwin 25.6.0，Python 3.12.10，NumPy 2.3.5 | 22 項通過，僅 CPU 函式，不具實機 M4 或 Metal 效力 |
| [macOS 15 Intel](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49585573324/job/152688492678) | Darwin 24.6.0 x86_64，同上 | 22 項通過，未建置 RAW 原生套件 |
| [Windows 2022](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49585573324/job/152688492646) | Windows Server AMD64，同上 | 22 項通過，未使用 RTX 3080、CUDA 或 DirectML |

## 數值回放

- 54 筆 RGB16 圖表重跑，除了耗時，結果與量測逐項一致。另有 36 筆固定深度交叉測試、24 次斜面焦點和取樣切換。數值與反例見 [畫質報告](LENS_BLUR_QUALITY_REPORT.md)。
- 11 張實拍代理圖的來源 SHA-256、模型輸出、TIFF 和逐幀 NPZ 有限性已檢查。原圖、兩版與裁切的 44 張 TIFF 逐張寫回核對。額外兩個輸出尺寸由同一來源重做。第二版局部修正完成八個配對，與不受範圍限制的失敗版本分開記錄。
- X-T5 原尺寸 TIFF 讀回與 Legacy 輸出逐元素相同。未做原尺寸多層 R2 驗收。30 張新保留原圖已驗證並解碼，尚未開盲。另以 30 對合成 TIFF 測試亂序、配平、來源中繼資料移除及拒絕位元深度、ICC、尺寸不一致。
- 兩份離線報告驗證圖檔雜湊、圖像解碼與 Node DOM 模擬。合成圖 3×9 選項、誤差檢視及同步捲動，實拍四個切換按鈕與鍵盤選擇皆正常。沒有 Chromium 執行檔，未做真瀏覽器視覺驗收。
- `pip check`、`scripts/audit_sources.py`、編譯、Git 差異檢查均通過。鎖版與輸入摘要見 [實驗清單](LENS_BLUR_EXPERIMENTS.json)。

## 同機、同圖、圓形固定半徑特例

基準使用 [6992ec9 / 49582107951](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49582107951/job/152676049866) Linux Xeon 6975P-C，RGB16 含線性化和回編碼，單一深度平面，Amount 0.5、焦點 0.6、Boost 0。表格不含解碼、推論和檔案輸出，R2 欄僅為 disk.py，並未替代一般積分器。

| 影像 | R1 | 解析圓盤 FFT | 比值 |
|---|---:|---:|---:|
| 1920×1080，暖機 7 次的中位數 | 732.95 ms | 185.81 ms | 3.94× |
| 7752×5178，一次 | 10340.14 ms | 4183.72 ms | 2.47× |
| 9566×6374，一次 | 19580.15 ms | 7540.61 ms | 2.60× |

1080p 未達 50 ms。61 MP 專項測試等效直徑 133.36 / 132.01 px，理論 132.01 px，兩者點光源紅色能量 1.00132 / 1.00218。行程高水位約 4.06 GiB，VmHWM 包含較早測試，無法當成單一 kernel 增量。100 張 128×64 隨機輸入，PSF 快取 32 項，最後三個 RSS 取樣皆為 147256 KiB。這只能排查小圖持續增長，未完成 100 張實際相片壓測。

本地 Linux EPYC 9V74 的獨立 FP32 圓盤中位數為 125.30 ms，40 / 61 MP 初次為 2622.67 / 5036.59 ms。格式及硬體不同，不併入上述速度比。本地 11 張 512 代理圖中，R1 中位數 124.16 ms，R2 一般積分 2314.80 ms，R2 另有精修 17.42 ms、matting 151.37 ms。各自包含的前後處理不同。FP32 深度、Q4、U²-Net-P、BiRefNet Lite、MODNet 分別為 491.55、443.04、207.45、7658.68、499.55 ms。首次初始化可能包含模型載入，沒有獨立的冷啟動量測。

## 失敗、未跑與不可推論的項目

- 先前兩次 CI 依序遇到產物路徑與 Qt EGL 環境失敗。輸出移到 runner 暫存區並補足與產品一致的 Linux 系統前置項後重跑通過。前次 macOS 15 arm64 排程未用於驗收，新一輪 macOS 26 成功。沒有取消或清除他人的工作。
- 首次光斑實驗因中心留黑不足而把旁邊紋理算進能量，已重建固定黑邊。初版白髮失敗、固定平面切換取樣的遠方變化、未限範圍的配件修正均保留失敗摘要。
- 既有 tests/lens_blur_combined.py 依賴額外臉部與姿態資產，本輪未跑。未驗證形體、打光、物件移除之後的完整 R2 重新分析。缺測 LPIPS、40/61 MP 多層、整批真實相片、跨解析度正式輸出與原生 App 的取消流程。
- 沒有明確權利與實測的模型不列為產品候選。沒使用 Lightroom、實體大光圈配對、付費原生核心或私人資料。未建置、簽署、公證或發布 App。
