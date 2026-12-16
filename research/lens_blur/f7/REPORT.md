# Lens Blur · F7 深度研究與原生光學加速（研究版）

**狀態：研究版。** 沒有 Lightroom 輸出、獨立盲評，也沒有在實體 GPU 或 M4／RTX 3080 上執行。R1 預設、正式版本與其他分支都沒有更動。本文不對 Lightroom 相似度作任何結論。

- 分支 `research/lens-blur-f7`，從 F6 `825de965aa1e7f2aa7c809b5b2db79ae5ef2dce7` 分出。開工時以 `git ls-remote` 核對：F6、F5 的遠端 HEAD 都沒有變動，也沒有其他執行中的工作。
- 環境：Linux x86_64、2 核 AVX2、無 GPU、CPython 3.12.3、鎖定依賴（v2.3.2 `requirements.txt`）、ONNX Runtime 1.23.2 CPU。
- 模型：只使用登錄於 `MODEL_REGISTRY.json` 的權重，以 `scripts/stage_models.py` 及 ModelStore 下載並核對 SHA-256。沒有新增任何權重。
- X-T5 輸入：raw.pixls.us #6122 RAF（SHA `b2a067e7…`，CC0），解碼後像素雜湊與凍結值 `f66653cd…` 一致。
- F3 包 9 張實拍：取自專案檔案，SHA 逐一與 manifest 核對一致。
- 封存 H01–H30：未下載、未開啟。
- 測試：完整 `unittest discover` 共 **260 項：259 項通過、1 項跳過**。跳過的是「無原生庫」回退測試（原生庫存在時會跳過）；另以 `TONERELAY_LENS_NATIVE=/nonexistent` 單獨執行並通過，此時跳過的改為原生合成測試。F7 新增 8 項，都在 `tests/test_lens_convolve.py`。

## 結論

1. **卷積加速：完成並通過預登記門檻。** 新的 `exact` 後端在每個尺寸、每種光圈形狀下，與 OpenCV 參考輸出的差異最多 1 code（RGB16）。40 MP 從 127 s 降到 32 s，520 px 拖曳 p50 從 87 ms 降到 30 ms。
2. **兩條「看起來可行」的捷徑被門檻否決。**
   - FFT：單看卷積核心的誤差只有 3×10⁻⁷，但渲染結果最多差 679 code。原因是 FFT 有固定的絕對誤差底線，而合成器會除以覆蓋率；在覆蓋率趨近 0 的地方，這個誤差被放大。
   - float32 直接卷積：最多差 4 code，超過 ≤ 2 的門檻。
   - 因此最後採用 float64 累加，或 float64 前綴和的「span」分解。
3. **深度：本輪沒有找到可採用的自動改善。**
   - 兩階段分塊深度（全圖＋高解析度分塊）在 F6 hybrid 上平均變差（0.019887 對 0.019656），25 景中 10 景變差。不採用。
   - 水平翻轉測試時增強（flip TTA）讓 R2 降 3.5%，但 hybrid 不變。
   - 信心圖有效但只是中度訊號：信心最低的 10% 像素，平均深度誤差是其餘像素的 1.9–2.0 倍（Spearman 0.21–0.26）。可作為 UI 提示，不足以自動修正。
   - 真值深度仍可使誤差減半。瓶頸沒有改變。
4. **GPU**：WGSL 核心在本機軟體轉譯器 llvmpipe（OpenGL）上實際執行，與 OpenCV 差 2.4×10⁻⁷，脈衝響應完全正確。這只是正確性證據，**沒有任何 GPU 效能數字**。

## 一、Convolution Backend Arena

### 門檻（[GATES.md](GATES.md)，於量測前提交，commit `319ee23`）

精確類後端：
- 渲染輸出 RGB16 最大差 ≤ 2 code、平均 ≤ 0.02 code、≥ 99.99% 像素差 ≤ 1 code。
- 卷積核心：相對誤差 ≤ 1×10⁻⁵；PSF 誤差 ≤ 1×10⁻⁶；能量誤差 ≤ 1×10⁻⁵。

近似類後端另有門檻，本輪沒有提出近似類後端。

### 後端

全部位於 `tone_relay/lens_convolve.py`。C 實作在 `tone_relay/native/lens_conv.c`。

| 後端 | 作法 | 判定 |
|---|---|---|
| `opencv` | `cv2.filter2D` 參考。11×11 以上的核心改走單執行緒、逐通道 float64 DFT，第二條執行緒沒有幫助（40 MP：1 執行緒 127 s、2 執行緒 129 s） | 參考 |
| `fft` | NumPy float32 overlap-save，分塊 192 px，快取頻譜 | **否決**：520 px 最多差 75 code，1560 px 最多差 679 code |
| `auto` | 小核心用 OpenCV，大核心用 FFT | **否決**（同上） |
| `direct` | C，L1 分塊、每次處理 4 個 tap、AVX2/FMA、OpenMP，float32 累加 | **否決**：2560 px、40 MP 最多差 4 code（只有 1 個像素） |
| `direct64` | 同上，float64 累加 | 通過 |
| `span` | 每列核心拆成「位元相同的常數段＋殘餘 tap」。常數段用 float64 列前綴和的一次相減完成，成本 O(r) | 通過 |
| **`exact`** | 核心小於 11×11 時用 OpenCV（它本身就是參考）。其餘依校正成本模型（span ≈ 1.3·段數＋0.65·tap 數；direct64 ≈ 0.255·非零 tap 數）選 span 或 direct64 | **通過，建議採用** |
| `webgpu` | `native/lens_conv.wgsl`，透過 wgpu。每個乘積以 fma 求出精確誤差，再以 Neumaier 補償累加（dot2）。啟動時先與 OpenCV 自我比對，失敗就回退 | 只在軟體轉譯器上驗證正確性 |

此外把 `bokeh_renderer.composite` 每個節點的 NumPy 運算改寫成 C 的三個融合步驟：`lc_node_prepare`、`lc_node_resolve`、`lc_node_blend`。這些函式禁止編譯器合併成 FMA。在 10 種設定下（X-T5 520／1560；circle、five、boost、cat-eye、bubble）與 NumPy 版**逐位相同**，並有回歸測試。

加速後實測發現瓶頸已經轉移：1560 px 的總時間中，卷積只占 0.39 s / 1.83 s，其餘是 composite 的 Python 運算，所以才做了這一步。

### 卷積核心驗證（`tests/test_lens_convolve.py`）

涵蓋項目：
- 光圈形狀：circle、five、ring、bubble、anamorphic、cat-eye 偏移、精確圓 `lens_pupil.circle`。
- 資料：HDR 高光（64）、單通道與 5 通道。
- 單點脈衝響應：必須等於翻轉後的核心，總能量為 1。
- 常數場、四邊斜坡（複製邊界）。
- FFT 分塊 64／100／192 px 的接縫。
- span 分解能逐位重建原核心。

全部後端都通過。FFT 在這一層也通過，它是在渲染層才失敗。

### 端到端（X-T5，R2，凍結輸入；[收據](results/backend-arena-round2.jsonl)）

量測方式：
- 520 px 與 1560 px：9 個 Amount（0.3–0.9）× 2 輪，暖機一次。
- 2560 px：3 輪；40 MP：3 輪（1 執行緒為 1 輪）；61 MP：1 輪。
- 61 MP 的輸入是把 40 MP 以 Lanczos 放大到 9504×6336。
- 峰值 RSS 在比對參考圖之前取樣。
- 「最大差」與「平均差」都是相對同尺寸 OpenCV 1 執行緒輸出的 RGB16 差異（單位：code）。

| 尺寸 | 後端 | 執行緒 | p50 | p95 | 峰值 RSS | 最大差 | 平均差 |
|---|---|---:|---:|---:|---:|---:|---:|
| 520 拖曳 | opencv | 1 | 87 ms | 96 ms | 284 MiB | 參考 | — |
| 520 拖曳 | **exact** | 1 | **32 ms** | 50 ms | 284 MiB | 1 | 0.0014 |
| 520 拖曳 | **exact** | 2 | **30 ms** | 43 ms | 284 MiB | 1 | 0.0014 |
| 1560 靜止 | opencv | 1 | 6.23 s | 8.81 s | 293 MiB | 參考 | — |
| 1560 靜止 | **exact** | 1 | 1.59 s | 2.39 s | 293 MiB | 1 | 0.00004 |
| 1560 靜止 | **exact** | 2 | **1.10 s** | 1.61 s | 293 MiB | 1 | 0.00004 |
| 1560 靜止 | direct（否決） | 2 | 0.83 s | 1.16 s | 293 MiB | 1 | 0.003 |
| 2560 | opencv | 1 | 20.17 s | — | 308 MiB | 參考 | — |
| 2560 | **exact** | 2 | **3.76 s** | 3.97 s | 379 MiB | 1 | 0.00002 |
| 40 MP | opencv | 1 | 126.95 s | — | 816 MiB | 參考 | — |
| 40 MP | **exact** | 1 | 44.72 s | — | 835 MiB | 1 | 0.00001 |
| 40 MP | **exact** | 2 | **32.18 s** | 33.72 s | 1072 MiB | 1 | 0.00001 |
| 40 MP | direct（否決） | 2 | 25.88 s | — | 793 MiB | **4** | 0.003 |
| 61 MP | **exact** | 2 | 52.30 s | — | 1119 MiB | 無參考 | — |

F6 重現：2560 px 總時間 20.47 s，其中 `filter2D` 16.78 s（82%）。F6 的紀錄是 20.86 s／15.89 s。

#### 與目標比較（本機 CPU）

| 目標 | 結果 |
|---|---|
| 520 px 拖曳 p50 ≤ 100 ms、p95 ≤ 150 ms | **達成**：30／43 ms |
| 1560 px CPU 靜止 ≤ 1.5 s | **p50 達成**（1.10 s）；p95 1.61 s 略超（Amount 0.9 時最慢） |
| 40 MP CPU ≤ 60 s | **達成**：32.2 s |
| 61 MP 不崩潰、記憶體合理 | **達成**：52.3 s、1.12 GiB |
| 1560 px GPU ≤ 0.3 s、40 MP GPU ≤ 10 s | **未量**：沒有 GPU |

注意事項：
- 以上只是這台 2 核雲端機器的結果，不代表 M4、RTX 3080 主機的 CPU，或一般 Windows 筆電。
- cat-eye 較慢：1560 px 約 3.6 s。原因是 7×7 的格狀光瞳要逐塊卷積。
- F6 hybrid、F5 也都經由同一個 `_filter_layer`，所以同樣受益。但 hybrid 的 matte 分層路徑（`split is not None`）仍使用 NumPy 的節點運算。

### 實拍門檻（F3 包 9 景；[kit-gate-exact.json](results/kit-gate-exact.json)）

- 9 景 × 4 種 R2 設定（circle、boost 0.6、cat-eye 0.8、five），另加 5 張人像的 F6 hybrid（BiRefNet Lite），共 41 張輸出。
- **全部通過**：最大差 1 code，最大平均差 0.0014 code，100% 像素差 ≤ 1。
- 夜景 boost（高光能量與色彩）也包含在內。

## 二、GPU 移植

- `native/lens_conv.wgsl` 與 `lens_conv_gpu.py`：wgpu 是既有的鎖定依賴（v2.3.2 已用於色彩 LUT）。在 Mac 上對應 Metal，在 Windows 上對應 D3D12 或 Vulkan，不需要另外維護 Metal 與 CUDA 兩份程式碼。
- 在 llvmpipe 上實際執行的結果：
  - 啟動自我比對的最大相對誤差 3.7×10⁻⁹。
  - circle 15.9、精確圓 12.3、bubble、ring 的最大絕對誤差 2.4×10⁻⁷。
  - 脈衝 PSF 誤差 0，能量 0.999999997。
- 預設只接受真實 GPU adapter。軟體 adapter 只能透過 `TONERELAY_LENS_GPU_ALLOW_CPU=1` 開啟，用於正確性測試。
- **尚未完成**：
  - 沒有 GPU 效能數字。
  - 每節點的合成步驟還沒移到 GPU，每次卷積都要上傳與讀回。
  - 沒有分塊上傳。單一 binding 的上限會限制最大 tile。
  - 沒有在 Metal、D3D12、Vulkan 實體裝置上執行。
- 原生 CUDA：本輪沒有寫。wgpu 已經涵蓋 NVIDIA（D3D12／Vulkan），除非實測證明 wgpu 不足，否則不另外維護 CUDA。

## 三、Depth Intelligence

### 既有研究與授權（不重複下載）

| 模型 | 授權 | F7 決定 |
|---|---|---|
| DA V2 Small FP32／Q4 | Apache-2.0，已登錄 | 唯一可用於產品的深度模型，本輪全部實驗都只用它 |
| DA V2 Base／Large | CC BY-NC 4.0 | 排除 |
| DA3 Small／Base | 模型卡標 Apache-2.0；轉換忠實度、資料來源未查證（`MODEL_LICENSES.md`、`da3-models.json`） | F4 已測過，結果好壞參半。F7 不重測、不下載 |
| Depth Pro／Depth Pro 2 | Apple AMLR，限制部署 | 排除 |
| MoGe／MoGe-2 | 權重 CC BY-NC-SA 4.0 | 排除 |

### 兩階段深度（`tone_relay/lens_depth_tiles.py`）

- 第一階段：全圖在 518 px 推論，另可做翻轉 TTA。
- 第二階段：以 518 px 的重疊分塊，涵蓋 `scale`×518 px 的工作解析度。每塊以加權 Huber 仿射對齊到第一階段（深度只有相對尺度，斜率限定 ≥ 0），再以 raised-cosine 視窗融合。
- 頻率融合：低頻取自第一階段（排序、透視），高頻取自第二階段（邊緣）。
- 信心圖由三項組成：第一、二階段的低頻差異；翻轉不一致；每塊的仿射殘差。另附 `edge_roi`，只在深度或 matte 邊緣跑第二階段。

### 固定渲染器比較（25 景，與 F6 stage 3 相同場景、點擊與評分；[depth-arena.json](results/depth-arena.json)）

全部平均線性 MAE：

| 深度來源 | R2 | F6 hybrid | 深度 MAE（仿射後） | 邊緣帶深度 MAE | 排序正確率 | 推論時間 |
|---|---:|---:|---:|---:|---:|---:|
| fp32（基準） | 0.023908 | **0.019656** | 0.0757 | 0.183 | 0.854 | 本表未量（F6 記錄約 0.5 s） |
| q4 | 0.023333 | 0.019709 | **0.0713** | **0.168** | **0.879** | 0.57 s |
| flip | **0.023081** | 0.019689 | 0.0764 | 0.182 | 0.856 | 0.98 s |
| ts2 | 0.023305 | 0.019887 | 0.0768 | 0.186 | 0.856 | 5.97 s |
| ts2-roi | 0.023334 | 0.019916 | 0.0768 | 0.186 | 0.856 | 5.76 s |
| ts3 | 0.023264 | 0.019960 | 0.0774 | 0.193 | 0.856 | 9.64 s |
| 真值 | 0.011780 | 0.012302 | 0 | 0 | 1 | — |

基準數字與 F6 完全相同（R2 0.023908、hybrid 0.019656、white-antler hybrid 0.005076）。

F6 hybrid 各失敗族的平均 MAE：

| 失敗族（場景） | fp32 | q4 | flip | ts2 | 真值 |
|---|---:|---:|---:|---:|---:|
| 地面／建築透視（floor、incline、pavement、tilted、opposite、bricks、tilted-tiles、wall-right） | **0.02417** | 0.02517 | 0.02511 | 0.02480 | 0.02073 |
| 髮絲、角飾、欄杆（white-antler、backlit-strands、wig-window、backlit-hair、near-rail、rail-front） | 0.01453 | **0.01313** | 0.01443 | 0.01543 | 0.00303 |
| 前伸物體（staff-forward、reach-forward） | 0.00333 | 0.00391 | **0.00328** | 0.00332 | 0.00248 |
| 背景人物（bystander、floor-person） | 0.00489 | 0.00486 | **0.00484** | 0.00596 | 0.00268 |
| 眼鏡／半透明（glasses、transparent-frame） | 0.02883 | **0.02526** | 0.02934 | 0.02908 | 0.00323 |
| 低紋理／夜景（ortho-noise、ortho-tiles、night-edge、night-spot） | 0.02837 | 0.03034 | 0.02658 | **0.02626** | 0.02413 |
| 多層重疊（overlap） | 0.02322 | **0.02316** | 0.02350 | 0.02446 | 0.01013 |

傾斜焦面（tilted、tilted-tiles、opposite）已併入「透視」。遠近景連續性由 incline、floor、pavement 代表。

#### 判讀

- **分塊深度不採用。** 它只在低紋理場景有幫助（0.02837 → 0.02626），但在背景人物（＋22%）、細件與重疊場景變差，而且慢 6–10 倍。
  - 限制：合成場景只有 384 px 寬，第二階段等於把小圖放大後重新推論，不代表 40 MP 實拍的情形。實拍沒有像素真值，本輪沒有做實拍深度評估。
- **Q4 的深度本身反而比較準**（仿射 MAE、邊緣、排序三項都較好），但渲染結果差異不一致：hybrid 0.019709 對 0.019656，25 景中 9 景較好、7 景較差。
- **翻轉 TTA**：R2 平均改善 3.5%，主要來自低紋理場景；hybrid 持平。成本是多一次推論。
- **信心圖**：信心最低 10% 的像素，平均深度誤差 0.134–0.141，其餘像素 0.070。可以用來標示「此區深度不可靠」，配合 F5 既有的方向畫線、雙層與筆刷修正。依原則，不得用它自動假造三維結構。
- **多人物實例的相對深度**：沒有實作。原因是以平面擬合把整個人物壓平，會破壞「前伸物體」這個失敗族。這是刻意的取捨。
- **BiRefNet 局部高解析度 alpha refinement**：沒有實作，延到下一輪。

## 四、Lightroom 驗收

專案中仍然**沒有** Lightroom 同圖輸出（已查專案檔案清單），所以本節沒有進行。H01–H30 維持封存。

`exact` 後端的輸出與 OpenCV 最多差 1 code，因此 F6 的 RGB16 對照包對 F7 加速版仍然有效。本輪沒有重新打包 RGB16。

## 五、產品整合與回退方案（建議，尚未執行）

1. 以 `lens_convolve` 作為唯一卷積入口。R1 預設不變。
2. 原生庫隨平台打包：
   - Windows／Intel Mac：x86-64 版本加 AVX2/FMA 版本，執行時依 CPU 選擇。
   - Apple Silicon：`-O3`，NEON 自動向量化，搭配 libomp。
3. 啟動時用 `tests/test_lens_convolve.py` 中的同一組比對做自我檢查，失敗就回退 OpenCV，並在裝置報告中記錄原因（`lens_convolve.status()`）。
4. GPU（`webgpu`）維持選用，並沿用色彩 LUT 的 adapter 篩選。必須在實體 M4 與 RTX 3080 上完成三件事後才能預設啟用：
   - 通過本報告的門檻；
   - 量到效能；
   - 把節點合成也移到 GPU。
5. 深度：產品維持 DA V2 Small FP32。可考慮把翻轉 TTA 加入「高品質分析」選項，信心圖作為 UI 提示，但都需要在實拍上盲評後才能決定。
6. 回退路徑：
   - 設定 `TONERELAY_LENS_CONV=opencv`（或不設定，預設就是 opencv）；
   - 或刪除 `tone_relay/native/liblens_conv.*`，會自動回退；
   - 或改回 F6 `825de96`。

所有資料格式、目錄、XMP 都沒有變動。

## 研究測試版：如何使用

在 Python 3.12 與鎖定依賴下：

```bash
PYTHONPATH=. python -c "from tone_relay import lens_convolve as L; print(L.build(flags=('-O3','-mavx2','-mfma')))"   # Apple Silicon: flags=('-O3',)
export TONERELAY_LENS_CONV=exact   # 之後 Studio 的 Lens Blur（R2、F5、F6 hybrid）都會走原生後端
python -m unittest tests.test_lens_convolve
python -m research.lens_blur.f7.backend_arena prepare XT5.RAF ../f7-work ../models
python -m research.lens_blur.f7.backend_arena run ../f7-work ../f7-out --side 1560 --backend opencv --amounts
python -m research.lens_blur.f7.backend_arena run ../f7-work ../f7-out --side 1560 --backend exact --threads 2 --amounts
python -m research.lens_blur.f7.kit_gate ../kit ../models ../f7-out --backend exact
python -m research.lens_blur.f7.depth_arena ../models ../f7-depth
TONERELAY_LENS_CONV=webgpu python ...   # 實體 GPU 驗證；啟動自我比對失敗會回退
```

Studio 介面中沒有新增切換開關；本輪只用環境變數切換。

## 失敗與限制

- 沒有 GPU 效能數字，也沒有 M4／RTX 3080、Intel Mac、Windows 的實測。原生庫只在 Linux x86-64 上用 gcc 編譯過，macOS 的 `-Xpreprocessor -fopenmp -lomp` 路徑尚未驗證。
- 深度改善沒有達標，瓶頸依然是深度品質。真值深度可使誤差減半，但目前可商用的模型無法取得這部分改善。
- 合成場景是開發用代理，尺寸小，與真實鏡頭有差距。
- 1560 px 的 p95（1.61 s）略超目標；cat-eye 仍較慢。
- 本輪沒有啟動 hosted CI。
