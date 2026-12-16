# 驗證紀錄 · Lens Blur Lab 研究分支

## 2026-12-16 · F3 實作與 F4 證據

程式 [b6c0084](https://github.com/BC8051/ToneRelay-Studio/commit/b6c008431863bc78fbe7d1b432c78c6587a08d5f)，[GitHub Actions 四項通過](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49746045437)。最終報告與離線工具不修改 Studio 或測試。[F 系列完整紀錄](continuation/followup/REPORT.md)。

|環境|驗證範圍|
|---|---|
|Linux x86_64 本機|237 項測試、離屏 Qt 雙層與延伸、雙圖重開與 TIFF 一致、依賴與來源審計。重播 74 個光學輸出、23 組實拍共 58 份輸出逐位吻合預期|
|[Ubuntu 24.04](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49746045437/job/153245820882)|基準、光學、合成、CPU 壓力、Studio 和 Qt|
|[macOS 26 arm64](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49746045437/job/153245820673)|光學、鎖版環境、Studio 和離屏 Qt|
|[macOS 15 Intel](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49746045437/job/153245820830)|僅 NumPy 光學，無 Studio 和 Qt|
|[Windows Server 2022](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49746045437/job/153245820327)|光學、鎖版環境、Studio 和離屏 Qt|

離線頁 41 項，348 張唯一圖，371 個圖像選項與 214 個快速比較均有配對。19 組 100 份 RGB16 TIFF 核對 ICC、SHA-256、CRC 並完成第二次組包的像素核對。沒有 Lightroom 原始輸出、真人盲評、GPU 驗收或完整安裝包。GitHub hosted runner 成績限於實際工作範圍。

## E3 舊版

## 2026-12-16 · 桌面候選

桌面與渲染程式為 [1e35ab0](https://github.com/BC8051/ToneRelay-Studio/commit/1e35ab0dd1f03ba2fcdc39ebdf36f280cb3af46b)。[GitHub Actions](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49710489136) 四項成功。後續只更新重播、離線評圖和文件。見[結果與反例](continuation/REPORT.md)、[分階段計時](continuation/PERFORMANCE.md)和[整合條件](continuation/INTEGRATION.md)。

|環境|通過範圍|仍缺|
|---|---|---|
|Linux x86_64 本機|227 項測試，內含 29 項光學與 51 項 Lens。舊版與研究版實圖、批次 TIFF 與預覽逐位一致、復原、貼上、重啟、獨立圖庫、實際白髮遮罩視圖、40 MP X-T5|Qt offscreen，缺硬體呈現及完整包|
|[Ubuntu 24.04](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49710489136/job/153129603357)|鎖版、參照、合成回放、NumPy、CPU 壓力測試、Studio 和 Qt|無真機 GPU 證明|
|[macOS 26 arm64](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49710489136/job/153129603816)|NumPy 光學、鎖版、Studio 和離屏 Qt 測試|未驗 M4、Metal、簽章及公證|
|[macOS 15 Intel](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49710489136/job/153129603846)|NumPy 光學|矩陣明確跳過 Studio 與 Qt|
|[Windows Server 2022](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49710489136/job/153129603649)|NumPy 光學、鎖版、Studio 和離屏 Qt 測試|未驗 RTX 3080、CUDA 和最終封裝|

- 最終頁面以隔離的 Chromium 158、Playwright 在 1366 × 850 和 390 × 840 視窗檢查。39 項，266 張唯一內嵌圖，288 個內建選項加一張測試空白 PNG，逐一解碼及核對大小。另測分隔線、交換、放大、保留紀錄、匯出 JSON、拒絕不符尺寸、符合尺寸載入、無水平溢出和無外連。空白 PNG 只用來測上傳介面，不屬於交付檔和 Adobe 證據。系統 chromium 啟動器缺主程式，改用隔離的臨時測試安裝，產品依賴未改。
- 10 組 TIFF 同圖包，33 個圖像、說明和清單。逐檔核對 SHA-256、RGB16、ICC 與 ZIP 完整性。沒有匯入授權版 Lightroom。沒有使用合成選票當人評。原圖、權重、私人附件都沒有上傳到 Git。
- 登入 GitHub 的寫入使用 Git Data API 及預期父提交、完整 tree 比對、非強制快轉，回讀再核對。殼層初次推送缺認證，後期本機公開讀取遇到憑證鏈錯誤，只將匿名讀取作為比對來源。寫入及可信提交 SHA 由連接器確認。未修改 Git 的持久 TLS 設定。

## 第一輪封存驗證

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

## F5（2026-12-16，research/lens-blur-f5）

Linux x86_64、CPython 3.12.3、v2.3.2 鎖定依賴、ONNX Runtime 1.23.2 CPU、單執行緒。實際執行並通過：`tests/test_f5_confidence.py`（4 項）、`tests/test_f5_multilayer.py`（7 項）、`test_l*.py`（125 項）、offscreen Qt F5 控制煙霧測試（含 Undo/Redo 逐位一致與圖庫儲存）。完整 `python -m unittest discover -s tests -p "test_*.py"` 共 248 項通過（F4 為 237 項，新增 11 項）。F4 圖表深度逐位重現；實拍深度有主機浮點差異（R1 最多差 1 code，track-512 例外）。未執行：F5 提交的 hosted CI、實體 M4／RTX 3080、Lightroom、盲評。詳見 [f5/REPORT.md](f5/REPORT.md)。

## F6（2026-12-16，research/lens-blur-f6）

Linux x86_64 CPU、CPython 3.12.3、ORT 1.23.2。完整 `unittest discover` 252 項通過（新增 `tests/test_f6_hybrid.py` 4 項：hybrid 在無 matte 邊緣時與 R2 逐位相同、只改動邊緣帶、BokehMe kernel 保持平坦場、分層原型在零 CoC 的已知 soft-disk 洩漏上限）。BokehMe CPU 移植對作者輸出驗證見 f6/THIRD_PARTY.md。未執行：GPU、實體硬體、Lightroom、封存盲評、hosted CI。
