# Lens Blur 原生 CPU 核心（產品候選，來自 F7 研究）

**狀態：候選版，草稿 PR。** 尚未在實體 Apple M4、RTX 3080 主機上驗收，也還沒有打包成桌面 ZIP 並重新下載驗證。不合併、不發布。

- 分支：`product/lens-native-2.3.3`，從 v2.3.3（`548f3a0`）分出。
- 研究來源：`research/lens-blur-f7` 的 `ac734a5`。核心演算法、預登記門檻與否決紀錄見該分支的 `research/lens_blur/f7/`。

## 內容

| 檔案 | 作用 |
|---|---|
| `tone_relay/native/lens_core.c` | C99、無相依套件、無全域狀態、無 OpenMP。包含 `lc_direct64`、`lc_span`，以及三個節點合成步驟。依列帶（row band）處理，所有函式都可重入 |
| `tone_relay/lens_native.py` | ctypes binding，負責：載入、ABI 檢查、CPU 能力偵測、啟動自我測試、執行緒池、取消與回退 |
| `tone_relay/bokeh_renderer.py` | 光圈卷積與每節點合成改經 `lens_native` 呼叫；原生核心無法使用時，自動走原本的 OpenCV／NumPy 程式 |
| `scripts/build_lens_native.py` | 為本機平台編譯，並寫出 `lens_core.json`（SHA-256、編譯器、旗標） |
| `scripts/build_desktop.py` | 打包前先編譯並自我測試原生核心，結果寫入 `BUILD_INFO.json` 的 `lens_native` 欄位。來源 ZIP 不含二進位檔 |
| `.github/workflows/lens-native.yml` | 5 個 hosted runner 上的編譯、測試與計時 |
| `tests/test_lens_native.py` | 9 項測試：數值等價、回退、取消、執行緒數不影響輸出 |
| `tests/lens_native_studio.py` | 選用的主程式測試：真實 MainWindow 上的預覽、Amount 連續調整，以及完整 TIFF 匯出 |
| `benchmarks/lens_native_bench.py` | 不需要模型的計時，每個平台用相同的合成輸入 |

## 設計

- **CPU 分派**：
  - x86-64 各編兩份：基準版（SSE2）與 `lens_core_avx2`（`-mavx2 -mfma`，MSVC 用 `/arch:AVX2`）。執行時由 `lc_features()` 回報 CPU 能力（cpuid／`__builtin_cpu_supports`），支援 AVX2＋FMA 才載入 AVX2 版。
  - arm64：NEON 是 AArch64 的基本指令集，只編一份。
- **數值**：
  - 卷積以 float64 累加（direct64），或用 float64 列前綴和（span）。
  - 所有編譯器都關閉浮點合併（`-ffp-contract=off`，MSVC 用 `/fp:precise`），讓節點合成在各平台都與 NumPy 逐位相同。
- **執行緒**：在 Python 端把列帶分給執行緒池（ctypes 呼叫期間會釋放 GIL）。不使用 OpenMP，所以 macOS 不需要 libomp。輸出與執行緒數無關（有測試）。
- **取消**：每次渲染各自一個權杖（`lens_native.cancel_scope(event)`）。事件被設定後，排隊中的列帶會被取消，並在下一個列帶邊界拋出 `LensCancelled`；拋出前會等所有已開始的列帶結束，不會有任何列帶繼續寫入呼叫端記憶體。App 原本在 tile 邊界、經 progress callback 取消的機制不變。
- **錯誤處理與回退**：以下任一情況都改走原本的程式碼，原因記錄在 `lens_native.status()['error']`：
  - 找不到函式庫；
  - 函式庫是 symlink 或位於套件目錄之外；
  - ABI 不符；
  - CPU 缺少 AVX2；
  - 自我測試失敗；
  - 設定 `TONERELAY_LENS_NATIVE=0`。
  - 另外，列帶配置不到記憶體時會拋出 `MemoryError`。
- **自我測試**：第一次使用時，在本機與 `cv2.filter2D`、NumPy 公式比對。比對期間只有測試中的執行緒能使用該函式庫，其他執行緒看不到未通過測試的版本。

## 驗收結果

### 數值一致性（RGB16，門檻：最大差 ≤ 2 code）

| 測試 | 結果 |
|---|---|
| `tests/test_lens_native.py`：circle、five、ring、bubble、anamorphic、cat-eye、boost，即時預覽與靜止預覽 | 最大差 ≤ 2，節點合成逐位相同；1／2／5 執行緒輸出完全相同 |
| 只用基準版（非 AVX2）函式庫，同一組設定 | 最大差 0 |
| Studio：white-1200 TIFF 預覽 | 最大差 1 |
| Studio：X-T5 RAW 預覽，Amount 30／45／60／75／90（同一視窗內切換） | 每一步最大差 1；同一視窗內原版對原版重跑為 0 |
| Studio：X-T5 RAW 完整匯出（7752×5178，16-bit TIFF） | 原生對原版最大差 1（平均 1×10⁻⁵）；原版對原版為 0 |

### 效能（本機 Linux x86-64 雙核雲端 VM，**不代表 Mac 或 Windows 實機**）

| 量測 | 原版 | 原生 |
|---|---:|---:|
| Studio white-1200 預覽，每次調整 Amount（p50） | 2.04 s | 0.47 s |
| Studio X-T5 RAW 1560 px 預覽，每次調整 Amount | 2.2–3.5 s | 0.9–1.4 s |
| Studio X-T5 40 MP 完整匯出（含解碼、分析、寫檔） | 99.7 s | 54.0 s |
| 合成場景 1560 px（`lens_native_bench.py`） | 1.48 s | 0.42 s |

- X-T5 是原生 40 MP 照片。本分支只測 2.3.3 的 R2 渲染器；hybrid 管線只存在於研究分支，另行量測。
- 本表沒有 61 MP 數字。F7 的 61 MP 結果是放大樣本，見研究報告。

### Hosted CI（run 49899559093 `8341fc7`、49907025079 `894471b`，全部通過）

`benchmarks/lens_native_bench.py` 的合成場景，各 runner 取 p50（秒）。runner 是共用 VM（標示為 Virtual 或雲端 Xeon），**不是實機效能**：

| Runner | CPU | 載入的版本 | 520 px | 1560 px | 2560 px | 最大差 |
|---|---|---|---:|---:|---:|---:|
| ubuntu-24.04 | Xeon 6973P-C，4 vCPU | avx2 | 0.027 → 0.025 | 0.483 → 0.347 | 1.992 → 1.191 | 1 |
| ubuntu-24.04-arm | aarch64，4 vCPU | 基準版（NEON） | 0.042 → 0.040 | 0.614 → 0.415 | 2.173 → 1.289 | 0 |
| macos-15 | Apple M1（Virtual），3 vCPU | 基準版（NEON） | 0.036 → 0.038 | 0.854 → 0.587 | 2.636 → 1.769 | 0 |
| macos-15-intel | i7-8700B，4 vCPU | avx2 | 0.099 → 0.089 | 1.854 → 1.353 | 6.140 → 4.123 | 1 |
| windows-2022 | Intel Family 6 Model 207，4 vCPU | avx2（MSVC） | 0.080 → 0.063 | 1.610 → 0.786 | 6.366 → 2.396 | 1 |

這些 runner 有 3–4 個 vCPU，原版的 OpenCV 也能用到多執行緒，所以倍率比本機雙核的 X-T5 測試小。520 px 時兩者差不多（大多數核心小於 11×11，本來就走 OpenCV 路徑）。

### Hosted CI 檢查項目

ubuntu-24.04（x86-64）、ubuntu-24.04-arm（arm64）、macos-15（arm64）、macos-15-intel（x86-64）、windows-2022（x64，MSVC）全部通過：編譯、自我測試、`test_lens_native`、x86 上的非 AVX2 測試、完整 unittest、計時。各 runner 的計時摘要以 check annotation 發布。hosted runner 是共用 VM，不能當作實機效能。

## 發現的既有問題（與本變更無關）

- **2.3.3 的 RAW 解碼在多執行緒下不可重複。** 同一個 X-T5 RAF 在 `OMP_NUM_THREADS=2` 下連續解碼 3 次，有 4.5% 的值不同，最大差 4913 code；`OMP_NUM_THREADS=1` 時完全相同。因此 2.3.3 兩次匯出同一張 RAW 的結果可能不同，跨視窗的 RAW 預覽也是如此。
- 這會影響所有逐位比對，所以本變更的 Studio 測試以 `OMP_NUM_THREADS=1` 執行，並在同一視窗內比較。
- 建議另開議題處理，例如鎖定 LibRaw 的 demosaic 執行緒，或改用可重複的演算法。

## 回退方式

- 設定 `TONERELAY_LENS_NATIVE=0`；
- 或從 `tone_relay/native/` 刪除 `lens_core*` 函式庫；
- 或回到 v2.3.3 `548f3a0`。

不影響目錄、XMP、設定或影像格式。

## 尚未完成

- 在實體 M4 與 RTX 3080 主機上，用打包好的 ZIP 驗收，並量 Windows／Mac 實機效能。
- 用 `release-*.yml` 實際打包，確認 `BUILD_INFO.lens_native` 寫入，並重新下載 ZIP 驗證。
- 偏好設定中的開關（目前只有環境變數）。
- 匯出進度文字可加註「原生 CPU」。
