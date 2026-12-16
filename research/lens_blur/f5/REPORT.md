# Lens Blur · F5 研究報告（研究版）

**狀態：研究版本。** 沒有真實 Lightroom 對照，沒有獨立盲評，沒有實體 M4／RTX 3080，也沒有 GPU 推論。正式 R1 預設、獨立圖庫和正式版本都沒有更動。不得合併正式版。

- 測試：完整 `unittest discover tests/test_*.py` 共 248 項通過（新增 11 項），另有 offscreen Qt F5 控制煙霧測試。
- 分支：`research/lens-blur-f5`（獨立 worktree，從 F4 `2da67b2dcbb44d0e3496b59b3674f901e9c59f18` 分出；`research/lens-blur-engine-v2` 遠端 HEAD 在開工時仍是 F4，沒有其他代理推送）。F3 程式基線為 `b6c008431863bc78fbe7d1b432c78c6587a08d5f`。
- 環境：Linux x86_64、2 核、約 7.8 GiB RAM、無 GPU、CPython 3.12.3、v2.3.2 鎖定 requirements（`pip check` 通過）、ONNX Runtime 1.23.2 CPU、`OMP_NUM_THREADS=1`、`cv2.setNumThreads(1)`。
- 模型：DA V2 Small FP32／Q4、U²-Net-P、BiRefNet Lite，取自官方 v2.3.2 Windows 完整包（ZIP SHA `d16c4ce8…` 與 Release 一致），逐檔比對 MODEL_REGISTRY 的大小與 SHA-256。MODNet 由 ModelStore 依登錄 SHA 下載。沒有新增或內嵌任何權重。
- 封存 H01–H30：本輪沒有下載，也沒有開啟。

## 0. 輸入核對（F5-D12）

| 項目 | 結果 |
|---|---|
| ToneRelay-Lens-Blur-F3-RGB16.zip | 檔案 SHA `f42f0beb…` 與 F4 紀錄一致；19 景、100 個 TIFF 的檔案 SHA、RGB16 像素 SHA、尺寸、ICC 全部符合 manifest（[kit_verify.json](results/kit_verify.json)） |
| ToneRelay-Lens-Blur-LR-Kit.zip | 檔案 SHA `114567a9…`；10 景、33 個 TIFF 全部符合 manifest |
| X-T5 LR 共同輸入 | 由 X-T5 RAF（SHA `b2a067e7…`）以 Legacy、單執行緒重建，像素陣列 SHA `f66653cd…` 與 F4 逐位相同 |
| 開發實拍來源 | Unsplash 人像／森林、COCO 多人、三個 RAW 以凍結 SHA 取得。16 張 Wikimedia 原圖在此出口 IP 持續 HTTP 429（retry-after 600 秒），沒有改用縮圖替代 |
| 主機差異 | 九張 F4 圖表的 DA V2 深度逐位相同。實拍深度有浮點差異，R1 對 F3 包原輸出最多差 1 code（track-512 有 353 像素最多差 166）。已記錄為主機差異，F4 的檔案仍是對照依據 |

## F5-A · 自動深度

### A1/A2 重現與誤差分解（[decompose.json](results/decompose.json)）

F4 的「兩張舊斜面」是 `incline` 和 `floor` 兩張解析合成圖。所有 `oracle_*` 列都用了真值，只是診斷用，不是候選方法。

| 兩張斜面平均線性 MAE（FP32） | 值 | 意義 |
|---|---:|---|
| 自動（F4 路徑） | **0.081010** | 已重現 |
| 真值深度 | **0.003225** | 已重現；渲染器下限 |
| 真值經模型網格往返 | 0.003226 | 重採樣誤差可忽略 |
| 最佳仿射（修尺度與偏移） | 0.081667 | 尺度不是問題 |
| 最佳單調重映射 | 0.076669 | 剩下的幾乎都是排序錯誤 |
| 模型自己的平面方向，再配真值範圍 | 0.055262 | 方向錯誤：角度誤差 incline 124°、floor 170° |
| 真值反向 | 0.095620 | 方向完全相反時的參考值 |

結論：這兩張圖是固定投影尺度的紋理，沒有透視線索，單張 RGB 無法分辨斜面朝哪個方向。模型只是在猜，排序一致率 0.457／0.307。三張透視棋盤圖的情況相反：模型方向誤差 ≤5.6°，平面解釋量 ≥0.995，誤差主要來自百分位正規化造成的尺度壓縮（修仿射後 0.007→0.002）。

### A3/A4 候選（[fusion.json](results/fusion.json)）

新模組 `tone_relay/lens_confidence.py`（選用、不呼叫模型）：
- **透視紋理尺度**：多尺度 LoG 能量的 log 尺度重心。在針孔平面上，紋理波長與視差成正比，可作為獨立的方向線索。
- **分類**：`plane`（模型平面與紋理一致）、`conflict`（模型是乾淨平面，但紋理方向相反）、`stationary`（紋理均勻，但模型給出大斜面，方向無法辨識）、`scene`。
- **局部透視約束**：排除 U²-Net-P 主體後判斷背後的平面。只投影被確認的背景平面，用同一組仿射映射帶過主體，保留主體起伏。
- **原則**：永遠不翻轉方向，也不默默覆寫。低可信度只提示，或提供「套用建議方向」作為使用者修正。

開發組是 `f5/devscenes.py` 的 6 張解析針孔場景；F4 圖表只作回歸。

| 渲染 MAE（FP32） | 自動 | fit_surface（F3） | **F5 自動** | 使用者一鍵建議方向 |
|---|---:|---:|---:|---:|
| dev-floor-person | 0.006263 | 0.006263 | **0.001953** | 0.002548 |
| dev-bricks-floor | 0.001881 | 0.000862 | 0.000862 | 0.000817 |
| dev-wall-right | 0.004141 | 0.000868 | 0.000868 | 0.003602 |
| incline／floor（F4） | 0.049926／0.112095 | 不變 | **不變（標 stationary）** | 需使用者畫線 |
| 其他 F4 圖表 | — | — | 全部與自動逐位相同 | — |

Q4 的 dev-floor-person：0.007277 → 0.001867。0.081010 在自動路徑上刻意維持不變，改由提示要求使用者畫線（F3 短線延伸至全圖後為 0.002005／0.009678，那是人工輸入，不算模型成績）。

規則修訂紀錄（未隱藏）：
1. 第一版漏掉 F4 `floor`。把「紋理擬合 <0.3」改為「紋理範圍 < min_range/3」，並且先檢查 stationary 再檢查平面性。這次修改看過回歸圖，因此回歸組不再是純淨的盲測。
2. 在開發實拍上發現兩個誤報：portrait 的背景已經是失焦樹叢，被判成 stationary；70D 停車場有天空和建築，被判成 conflict。因此加入兩個條件：stationary 需要可解析的細紋理（細頻能量佔比 ≥0.3）；conflict 需要模型本身是平面（≥0.85）。兩項修改都不影響開發組和 F4 圖表的分類。

DA3：這輪沒有重跑。F4 已記錄的 DA3 Small／Base 測試結果是好壞參半，加上授權未完全釐清，所以沒有替換 V2。

## F5-B · Matting 與遮擋

新模組 `tone_relay/lens_multilayer.py`（選用）：
- `peel`：前乘解 P = I − (1−a)B。細髮絲的誤差是 (1−a)|ΔB|，不會像 straight F = P/a 那樣放大 1/a。第一版用 straight F 求解時，逆光髮絲的部分透明誤差高達 0.378，已改掉。
- 被遮擋的背景用 push-pull 從可見樣本補洞，加上「只用觀測樣本」的正規化卷積，不填黑、不借用前景顏色。
- `split_instances`：matte 中深度與焦點不同的連通塊，自成一層並保留自己的深度（例如後方行人）。
- `build_layers`：主體保留逐像素起伏，所以前伸道具比臉更近；背景的混合像素深度改由純背景樣本推得。
- `guided_alpha`（導引濾波上採樣）：在真值 alpha 上測試，帶狀區 MAE 0.1789 → 0.1886，20 組中只有 10 組變好。**拒絕作為預設**（[guided_alpha.json](results/guided_alpha.json)）。
- BiRefNet HR／matting、ViTMatte、MaGGIe：MODEL_LICENSES 記載訓練資料權利或轉換未釐清，這輪沒有下載或推論。

### 合成失敗族（7 族，`f5/layerscenes.py`，獨立逐光線真值）

**幾何用真值時**（只比較合成光學，[layers.json](results/layers.json)），線性 MAE／主體外環誤差：

| 場景 | R1 | 現有 R2 單層 | F3 split | gather | F5 多層 |
|---|---|---|---|---|---|
| wig-window | 0.00248／0.0098 | 0.00241／0.0099 | **0.00168／0.0046** | 0.00713／0.0769 | 0.00269／0.0110 |
| backlit-hair | 0.00132 | **0.00127** | 0.00510 | 0.01124 | 0.00172 |
| staff-forward | 0.00155 | **0.00151** | 0.00161 | 0.00260 | 0.00158 |
| glasses | 0.00133 | **0.00124** | 0.00155 | 0.00173 | 0.00130 |
| rail-front | 0.00166 | 0.00167 | 0.00167 | 0.00337 | 0.00169 |
| bystander | 0.00148 | **0.00136** | 0.00150 | 0.00278 | 0.00149 |
| reach-forward | 0.00179 | **0.00171** | 0.00173 | 0.00258 | 0.00178 |

在幾何完美的前提下，現有 R2 節點切片合成已經是遮擋感知的 scatter，F5 多層沒有勝過它。gather 的外環誤差是其他方法的 5–15 倍，確認 gather 是亮邊和溢色的來源。

**自動輸入時**（DA V2 FP32 + MODNet + U²-Net-P，單點對焦，[auto.json](results/auto.json)），12 景平均：MAE R1 0.019197、F3 0.018154、**F5 0.017962**；外環誤差 0.0443／0.0409／**0.0386**。F5 有 7 景優於 F3，例如 backlit-hair 0.023083 → 0.017798、backlit-strands、bystander、reach-forward、staff。F5 較差的場景：white-antler 0.007617 → 0.011321、glasses、rail-front、near-rail、overlap。

### 實拍（F3 對照包 9 景，[kit.json](results/kit.json)）

F5 與 Studio 的 BiRefNet 路徑相同：先做 F1 深度支持細件，再做多層合成。以下數字是相對原圖的 RGB16 平均變動，只衡量「保留了多少」，背景本來就需要模糊，所以這不是畫質分數。

| white-1200 視窗 | R1 | F3 | F1 | F2（手動） | F5 |
|---|---:|---:|---:|---:|---:|
| 右角飾 | 2559.8 | 2449.0 | **775.3** | 915.4 | 904.6 |
| 左上角尖 | 4235.2 | 4120.6 | 4121.1 | 5043.4 | **5349.3（更差）** |
| 手杖 | 0 | 0 | 2.5 | 4.3 | 1.6 |

elf 和 ornament 觸發了三層（matte 中有與主體深度不同的連通塊）。但 ornament 的後方行人仍然清楚：manifest 的焦段 0.40–0.76 本身就涵蓋了他的深度，這不是合成方法能解決的。

## F5-C · 光學

- CoC 與焦內過渡沿用 F3 的連續半徑（`map_radius` C1 肩部）、有限面積圓形 PSF、五種光圈、貓眼和亮點增強，F5 多層對每一層都使用同一套 `_filter_layer`。
- 高光：F5 在 straight 色彩上計算 boost 增益，再乘回前乘色彩；切片散射以 5 通道（RGB、覆蓋、密度）正規化，單點能量守恆誤差 <1%（單元測試）。
- 沒有新的 HDR 高光重建；sRGB16 輸入的剪裁高光能量仍然受限，這是與實拍散景差距的主要來源之一，待 Lightroom 對照確認。

## F5-D · Lightroom

尚未取得 Adobe 輸出，正式 parity **待驗**。最小匯出清單見 [LR_EXPORT_CHECKLIST.md](LR_EXPORT_CHECKLIST.md)：X-T5 控制組、X-T5 Lens Blur、白假髮各一張，比較時以焦面和等效散景直徑配準，不以滑桿數字配準。

## F5-E · 效能（Linux CPU 單執行緒，[latency](results/latency/)、[xt5](results/xt5/)）

| 影像 | 方法 | 首次分析 ms | 首次渲染 | 拖曳 p50／p95 | 靜止 p50／p95 | 取消最壞 | 峰值 RSS MiB |
|---|---|---:|---:|---:|---:|---:|---:|
| 白假髮 1200 | R1 | 2253 | 2117 | 1264／1696 | 1678／2813 | 450 | 592 |
| 白假髮 1200 | F3 | 2622 | 7210 | 705／1038 | 6516／10140 | 3077 | 688 |
| 白假髮 1200 | F5 | 2517 | 8105 | 782／1088 | 8036／10411 | 1377 | 804 |
| 人像 960 | R1 | 2170 | 1511 | 804／883 | 1032／1640 | 280 | 551 |
| 人像 960 | F3 | 2371 | 5731 | 362／533 | 4721／7202 | 2549 | 670 |
| 人像 960 | F5 | 2423 | 3705 | 372／496 | 3614／5705 | 959 | 675 |

- 拖曳與靜止都是在整張測試影像上量測，不是編輯器的縮小預覽。F5 拖曳時使用 R2 近似預覽，放開後才算 F5。第一版在拖曳時也跑多層，p50 為 3.9–8.0 秒，已修正。
- 「取消最壞」是兩次進度回呼之間的最長間隔；在回呼中拋出例外確實會中止（`cancel_aborts=true`）。
- 這組量測用 U²-Net-P。BiRefNet Lite 加上 F1 細件的首次運算在 512 實拍約 16–19 秒，白假髮 1200 約 27 秒（kit.json）。
- **X-T5 7752×5178 全尺寸**：R1 渲染 109.1 s、F3 140.6 s、F5 344.0 s；峰值 RSS 1585／1487／1502 MiB；解碼約 29 s。R1 量測時有另一個評估程序同時佔用另一個核心。三份 TIFF 都已回讀核對 ICC 與像素。
- GPU：此環境沒有 GPU 或 Apple Silicon。沒有做 Metal、Core ML、CUDA 或 DirectML 推論，也沒有把模型轉換當成 GPU 成果。CPU reference 保留為 oracle。

## 失敗與限制（全部保留）

1. 自動深度無法辨識無透視紋理斜面的方向（incline／floor／兩張 ortho 開發圖），只能提示使用者修正。
2. 白假髮左上角尖與窗框交疊：F5 比 F1 更差（5349 對 4121）。
3. ornament 後方行人仍清楚（焦段過寬）；elf 細絲下的後方色塊，本輪未逐像素驗證。
4. 自動輸入時 F5 較差的場景：white-antler、glasses、rail-front、near-rail、overlap。在幾何為真值的條件下，F5 多層也沒有勝過現有 R2。
5. 導引 alpha 上採樣被拒絕；透明鏡片與三層以上的薄片沒有真正的 matting 模型可用。
6. F5 靜止渲染比 F3 慢，40MP 約 5.7 分鐘；首次 BiRefNet 運算很慢。
7. 實拍沒有像素真值；本輪的目視判讀是作者看的，不是盲評。

## 重播

```bash
export PYTHONPATH=. OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 QT_QPA_PLATFORM=offscreen
python -m unittest tests.test_f5_confidence tests.test_f5_multilayer
python -m unittest discover -s tests -p 'test_l*.py'
python -m research.lens_blur.f5.depth_decompose ../models ../out/decompose
python -m research.lens_blur.f5.depth_fusion ../models ../out/fusion
python -m research.lens_blur.f5.layer_eval ../out/layers
python -m research.lens_blur.f5.auto_eval ../models ../out/auto
python -m research.lens_blur.f5.fetch_dev ../images            # 開發組，不含封存
python -m research.lens_blur.f5.photo_eval ../models ../images ../out/photos
python -m research.lens_blur.f5.kit_eval ../ToneRelay-Lens-Blur-F3-RGB16 ../models ../out/kit
python -m research.lens_blur.f5.xt5_full ../images/X-T5.RAF ../models ../out/xt5 f5   # r1 / f3 / f5 各一個程序
python -m research.lens_blur.f5.latency ../kit/white-1200/input.tif 1200 ../models f5 ../out/latency
python -m research.lens_blur.f5.gui_smoke ../out/photos/portrait-512 ../out/gui
python -m research.lens_blur.f5.viewer ../F5.html --kit ../kit --kit-f5 ../out/kit --photos ../out/photos --charts ../out/auto --xt5 ../out/xt5
python -m research.lens_blur.f5.package ../deliver --kit ../out/kit --photos ../out/photos --charts ../out/auto --xt5 ../out/xt5
```

`../models` 的結構為 `family/version/檔名`，與 ModelStore 相同。ZIP 的時間戳記會讓容器 SHA 每次不同，請以 manifest 中的逐檔 SHA 與像素 SHA 核對。

## 回退

- 在 Studio 取消「多層景深合成」，回到 F3 進階路徑；取消「進階景深」則回到 R1。舊圖庫解碼時 `layers` 預設為 False；舊版程式不認得這個欄位，因此要先在 F5 中取消再以舊版開啟。
- 完整回退：在獨立 worktree 檢出 F4 `2da67b2` 或 F3 `b6c0084`，或直接使用正式 v2.3.2。

## F5.1 · 退步修正（安全檢查點，F6 開始前）

**原因**：F5 在同一層裡把各深度切片相加，而不是由遠到近疊合。matte 漏掉的細小近物（角尖、欄杆、鏡框）留在背景層，被同層大半徑的遠景模糊洗掉。

**修正**（`tone_relay/lens_multilayer.py`）：
- 背景層改用 `scatter_ordered`：有號切片由遠到近 over 疊合，與 R2 相同的正規化。matte 層維持原本的加總 scatter，因為對平滑表面做疊合會把同一邊緣計算兩次；這點在 bystander 上試過，0.00149 → 0.00216。
- 背景深度依影像邊緣導引（F3 refiner 的第一步，`GUIDED_BACKING`）。
- 已拒絕：深度與顯著度一致的 matte 修正。開發組平均 0.007375 → 0.007515 反而變差（`f5_1_matte_tol*.json`），預設關閉。

**同圖前後數字**：

| 白假髮 1200（kit，相對原圖平均變動） | F1 | F5 | F5.1 |
|---|---:|---:|---:|
| 左上角尖 | 4121.1 | 5349.3 | **4197.1** |
| 右角飾 | 775.3 | 904.6 | 882.1 |
| 手杖 | 2.5 | 1.6 | 1.5 |

以下為自動輸入的線性 MAE（[f5_1_auto_delta.json](results/f5_1_auto_delta.json)），F3 一欄供參照：

| 場景 | F3 | F5 | F5.1 | Δ |
|---|---:|---:|---:|---:|
| rail-front | 0.005866 | 0.006241 | 0.005862 | −0.000379 |
| near-rail | 0.057977 | 0.058504 | 0.058186 | −0.000319 |
| overlap | 0.024669 | 0.025384 | 0.025121 | −0.000263 |
| backlit-hair | 0.023083 | 0.017798 | 0.017596 | −0.000201 |
| backlit-strands | 0.012878 | 0.012254 | 0.012058 | −0.000196 |
| wig-window | 0.013877 | 0.013648 | 0.013666 | **+0.000018** |
| transparent-frame | 0.056628 | 0.055897 | 0.055907 | **+0.000009** |
| glasses | 0.002397 | 0.002404 | 0.002408 | **+0.000004** |
| reach-forward | 0.003639 | 0.003375 | 0.003377 | **+0.000002** |
| staff-forward | 0.002972 | 0.002724 | 0.002725 | **+0.000001** |
| white-antler | 0.007617 | 0.011321 | 0.011322 | **+0.000001** |
| bystander | 0.006244 | 0.005994 | 0.005993 | −0.000001 |
| 12 景平均 | 0.018154 | 0.017962 | **0.017852** | |

**沒有完全達成「其他場景都不變差」**：有 6 景出現 1×10⁻⁶ 至 1.8×10⁻⁵ 的微小退步，如上表粗體。white-antler 仍落後 F3（MAE 0.0113 對 0.0076），原因是 MODNet matte 有空洞和錯誤斑塊；matte 不一致指標（空洞／斑塊比例）無法把它與 F5 勝出的場景分開，因此不加開關。F4 九張圖表走的是 `render_lens` 路徑，這次沒有修改，248 項測試全部通過。

40MP 耗時分布尚未量測，移到 F6 效能段處理。
