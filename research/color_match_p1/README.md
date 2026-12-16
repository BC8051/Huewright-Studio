# AI Color Matching 3.0 · P1 研究報告

分支 `research/color-matching-v3-p1`，基線 `ab2af906536a38172a3a4c20dcf5f4a0490472e4`（research/raw-color-engine-v3 P0）。只處理 AI 追色；未修改 `tone_relay/` 產品程式、RAW decoder、Metal 或 Lens Blur。未合併、未發布。

## 結論

**P1 不取代現有預設。** 本輪有一項清楚的改善、一項保護機制的取捨，以及一個仍未解決的核心問題。

1. **同場景參考大幅改善（建議下一輪做成研究開關）。** 參考與原圖是同一場景時（重裁、前次編輯、同一張的重調），P1 以影像配準取得逐像素對應，再擬合全域色表。
   - 封存組背景誤差 ΔE00：P1 1.32，Scene 2.2 5.99；最差個案 7.31 對 13.57。
   - 真實 NASA 重調色配對（`demo_reference.jpg`）：P1 1.51，Scene 2.2 3.05。
   - 參考與原圖完全相同或只是未調色的裁切時，P1 的漂移為 0（Scene 2.2 為 0.45）。
2. **跨場景參考沒有改善。** P1 在此刻意沿用 Scene 2.2，背景誤差相同。
   - 未調色的跨場景參考仍會改變照片：封存組人物保護模式下漂移 1.53，B 1.38，Scene 2.2 2.16。
   - 我試過三種訊號，都無法在開發組分開「有調色」與「無調色」參考：描述子 z 值、Scene 2.2 confidence、多參考方向一致度。
   - 新估計器 E1（描述子＋未調色影像離散度門檻）在所有調色情境都比 Scene 2.2 差，已否決。
3. **語意保護是取捨，不是全面勝出。** 比較時固定同一個 Scene 2.2 色表，只換保護方法。
   - 遮罩不精確時（模擬模型誤差），P1 邊界誤差三類情境都低於 B。
   - 遮罩完美時 B 略好。P1 的柔和邊界也會讓風格滲入人物內圈 1–6 px，約 0.7–1.0 ΔE00。
4. **保護力度必須可調。** 封存組人物保護從 0% 到 100%：
   - 人物相對原圖的變化由 3.97 降到 1.12。
   - 若使用者其實想讓人物一起追色，人物相對目標的誤差由 5.97 升到 7.12。
   - 兩種意圖沒有單一正確預設，所以「受保護區 ΔE=0」不能當成成功。
5. **重複追色。** 我用產品函式重現了「拿上一輪輸出再擬合」造成的累積漂移。
   - 6 輪後，Scene 2.2 與第一次結果相差 5.7 ΔE00。
   - distribution 模式有一例中性軸反轉，是「第二次變負片」的可能機制。
   - P1 每次都從不可變原圖重播，結果逐位元一致。
   - 配方綁定原圖 SHA-256，套到其他照片會被拒絕。

## 方法

### 分層合約（`engine.py`）

| 層 | 內容 | 可否放進 33³／64³ 色表 |
|---|---|---|
| 相機描述檔 | 不在此修改。輸入是編輯器已顯影的 sRGB16，記為 `input_domain` | — |
| 白平衡 | 線性 sRGB von Kries 增益，可選擇是否被保護區排除 | 可以 |
| 全域風格 | Scene 2.2 色表、同場景配對色表，或 E1 參數化風格 | 可以 |
| 空間語意保護 | 七區獨立遮罩（臉、膚、髮、服裝、背景、天空、自訂），0–100% 力度、色調通過、邊界細化、筆刷 | **不可以**，需配方 JSON 或成品 TIFF |
| 原場景固有色 | 保護區保留原像素的 OKLab 色度（色調通過 <1 時亦保留亮度） | — |

- `export_cube` 只輸出白平衡＋全域風格。測試保證匯出色表與無保護渲染差異 ≤1 code。
- 33³／64³ 經產品 `write_cube`／`read_cube` 讀回，誤差 1e-6 以內；65³ 依現有讀取器拒絕。

### 參考分流（`match.py`、`pairing.py`）

1. **配準：** 灰階梯度 ECC 仿射配準，先以 96 px 粗篩，再在 256 px 精配。
2. **同場景驗證：** 需同時符合
   - ECC ≥ 0.80，重疊 ≥ 35%；
   - 細紋理帶通相關 ≥ 0.5；
   - 配對擬合殘差 ≤ 0.035 OKLab。
3. **同場景：** 17³ 格點回歸色彩位移，由多尺度正規化卷積補洞，遠離資料處回到不變。若配對位移 < 1 ΔE（佔比加權），視為沒有調色。
4. **完全相同：** 不動原圖。
5. **跨場景：** Scene 2.2（tone=1、chroma=1、skin protect=.4）。附上參考一致度與限制說明，在介面顯示。

### 語意保護（`masks.py`、`engine.py`）

- **力度合成：** 各區 `strength × refine(mask)` 取軟聯集。
- **OKLab 混合：** 保護區保留原色度 a/b；亮度依「色調通過」決定是否跟隨參考曲線（預設跟隨，以避免輪廓亮度斷層）。`blend_space='rgb'` 可重現 P0 B 的 RGB 鎖定。
- **邊界細化：** 引導濾波貼合影像邊緣，再羽化、擴張或收縮。長度以短邊比例表示，任何尺寸重播都一致。
- **局部修正：** 加入或移除筆刷，座標正規化。另有遮罩聯集、交集、扣除。
- **模式：**
  - 人物保護：臉、膚 100%，髮 85%，服裝 80%；
  - 場景保護：背景 75%，天空 85%，人物跟隨風格；
  - 完整風格追色；
  - 自訂混合。
- **模型：** 重用 v2.3.0 已釘選的 `portrait.onnx` 與 `skyseg.onnx`，未加入新權重。
- **大圖：** 超過 12 MP 時，遮罩在工作解析度細化後以 float16 放大，色彩逐條轉換。12 MP 以下逐位元與原實作相同（已驗證）。

## 資料與驗收設計

| 組別 | 內容 | 用途 |
|---|---|---|
| 合成開發組 | 8 景 × 28 例 = 224 | 調整、除錯 |
| 合成封存組 | 10 景 × 28 例 = 280 | 清單與來源 SHA 於 `a0e85f4` 先提交，之後才跑任何封存評估；風格家族、相機 gauss、場景組合皆不同於開發組 |
| 真實照片 | NASA（公共領域）、COCO 872（CC BY 2.0）、v2.3.0 `demo_reference.jpg`（同一張 NASA 的真實重調色） | 模型遮罩、真實配對、100% 裁切 |
| P0 重現 | COCO 872、三份 raw.pixls.us RAW、凍結 TIFF | 基線重現 |

**合成場景（`synth.py`）**

- **光譜來源：** BabelColor ColorChecker 光譜、CIE 照明（D50/D65/D75/A/黑體）、Nikon 5100 與 Sigma SDMerill 的 NPL 實測感光曲線，另有一組參數化 gauss 感光（封存用）。
- **涵蓋：**
  - 五種膚色：ColorChecker 淺／深膚光譜的對數內插與外插；
  - Cosplay 彩色假髮：粉、藍、薄荷、紫、銀、紅、金、黑，帶飛髮與真實 alpha；
  - 黑白衣物；
  - 逆光：背景過曝並加輪廓光；
  - 室內／室外與混合光：左窗日光、右鎢絲燈；
  - 白平衡偏差 ±25 mired。
- **真值：** 每景另外渲染人物層與背景層，邊界、光暈、滲色以「人物原樣＋背景追色」的線性合成為理想值。
- **限制：** 這些不是真實人像。分割模型無法辨識，因此合成組使用真值遮罩，與刻意劣化（門檻化、3 px 錯位、誤判斑塊）的遮罩。

**情境：** 同場景已知風格、跨場景單參考、不同相機、三參考共識、2:1 衝突，以及三種無風格差異（同場景、跨場景、三參考）。

**指標（ΔE00）：** 純背景對已知目標、全圖、人物各類內部對原圖與對目標、邊界帶對理想合成、外圈光暈 1–8 px、內圈滲色 1–6 px、最差個案，以及 P95。

## 封存組結果（未用於調參）

| holdout | method | bg | all | person vs orig | person vs target | worst bg |
|---|---|---:|---:|---:|---:|---:|
| same | none | 8.30 | 8.16 | 0.00 | 7.71 | 16.57 |
| same | Scene 2.2 | 5.99 | 5.55 | 3.44 | 6.02 | 13.57 |
| same | B fixed | 5.99 | 6.51 | 0.00 | 7.71 | 13.57 |
| same | P1 person | 1.32 | 1.82 | 3.80 | 5.32 | 7.31 |
| same | P1 full | 1.31 | 1.34 | 6.64 | 1.41 | 7.31 |
| same | E1 | 7.75 | 7.92 | 1.10 | 7.42 | 14.36 |
| cross | none | 8.30 | 8.16 | 0.00 | 7.71 | 16.57 |
| cross | Scene 2.2 | 6.80 | 6.94 | 3.71 | 7.27 | 14.01 |
| cross | B fixed | 6.80 | 7.07 | 0.00 | 7.71 | 14.01 |
| cross | P1 person | 6.80 | 7.01 | 0.39 | 7.54 | 14.03 |
| cross | P1 full | 6.80 | 6.94 | 3.71 | 7.27 | 14.01 |
| cross | E1 | 7.64 | 8.06 | 2.79 | 7.95 | 14.03 |
| xcam | none | 8.30 | 8.16 | 0.00 | 7.71 | 16.57 |
| xcam | Scene 2.2 | 6.27 | 6.53 | 3.47 | 6.89 | 14.04 |
| xcam | B fixed | 6.27 | 6.80 | 0.00 | 7.71 | 14.04 |
| xcam | P1 person | 6.24 | 6.66 | 0.83 | 7.62 | 14.03 |
| xcam | P1 full | 6.23 | 6.50 | 3.83 | 7.09 | 14.04 |
| xcam | E1 | 8.19 | 8.28 | 3.60 | 7.78 | 15.35 |
| consensus | none | 8.30 | 8.16 | 0.00 | 7.71 | 16.57 |
| consensus | Scene 2.2 | 6.50 | 6.54 | 3.10 | 6.88 | 13.83 |
| consensus | B fixed | 6.50 | 6.80 | 0.00 | 7.71 | 13.83 |
| consensus | P1 person | 6.50 | 6.75 | 0.32 | 7.52 | 13.83 |
| consensus | P1 full | 6.50 | 6.54 | 3.10 | 6.88 | 13.83 |
| consensus | E1 | 7.62 | 8.19 | 3.34 | 8.37 | 14.45 |
| conflict | none | 8.30 | 8.16 | 0.00 | 7.71 | 16.57 |
| conflict | Scene 2.2 | 7.05 | 7.06 | 2.58 | 7.21 | 14.40 |
| conflict | B fixed | 7.05 | 7.27 | 0.00 | 7.71 | 14.40 |
| conflict | P1 person | 7.05 | 7.23 | 0.27 | 7.59 | 14.41 |
| conflict | P1 full | 7.05 | 7.06 | 2.58 | 7.21 | 14.40 |
| conflict | E1 | 8.29 | 8.84 | 2.95 | 8.93 | 16.20 |

無風格差異時的漂移（理想值 0）：

| holdout | method | drift | worst drift |
|---|---|---:|---:|
| id_same | Scene 2.2 | 0.45 | 1.06 |
| id_same | B fixed | 0.35 | 1.06 |
| id_same | P1 person | 0.00 | 0.00 |
| id_same | E1 | 0.00 | 0.00 |
| id_cross | Scene 2.2 | 2.16 | 4.08 |
| id_cross | B fixed | 1.38 | 3.31 |
| id_cross | P1 person | 1.53 | 3.30 |
| id_cross | E1 | 1.35 | 6.40 |
| id_multi | Scene 2.2 | 1.93 | 3.16 |
| id_multi | B fixed | 1.32 | 3.15 |
| id_multi | P1 person | 1.47 | 3.12 |
| id_multi | E1 | 1.94 | 11.93 |

保護方法比較（固定同一個 Scene 2.2 色表；`_deg` 為劣化遮罩；`P1lock` 為色調通過 0%）：

| holdout | guard (same Scene 2.2 cube) | edge | halo out | bleed in |
|---|---|---:|---:|---:|
| cross | B | 5.40 | 6.88 | 0.00 |
| cross | P1lock | 5.51 | 6.87 | 0.95 |
| cross | B_deg | 5.84 | 6.93 | 0.00 |
| cross | P1_deg | 5.56 | 6.88 | 0.99 |
| cross | P1noref_deg | 5.78 | 6.91 | 0.82 |
| consensus | B | 5.06 | 6.48 | 0.00 |
| consensus | P1lock | 5.20 | 6.50 | 0.81 |
| consensus | B_deg | 5.48 | 6.51 | 0.00 |
| consensus | P1_deg | 5.25 | 6.52 | 0.85 |
| consensus | P1noref_deg | 5.40 | 6.51 | 0.70 |
| conflict | B | 5.53 | 7.05 | 0.00 |
| conflict | P1lock | 5.60 | 7.06 | 0.67 |
| conflict | B_deg | 5.79 | 7.07 | 0.00 |
| conflict | P1_deg | 5.65 | 7.07 | 0.70 |
| conflict | P1noref_deg | 5.75 | 7.07 | 0.58 |

開發組與完整逐例數據：`benchmarks/results/color-match-p1/dev.json`、`holdout.json`。

### 封存組失敗（保留，不在封存組上改門檻）

- **3/50 不同相機參考被誤判為同場景**，全部來自 s9001（相同銀髮與白衣）。
  - 原因：合成器的髮絲明暗使用固定條紋圖樣，帶通紋理相關達 0.72。
  - 實拍中「同一套服裝、同一背景的連續照」可能產生類似誤配。
  - 結果混合：兩例比 Scene 2.2 好，一例變差（背景 5.41 對 2.76）。
- **1/50 同場景參考漏判**：強烈褪色（pastel）把紋理相關壓到 0.49，安全退回 Scene 2.2。
- **下一輪：** 必須用新的獨立資料驗證修正，例如人物區與背景區的分區殘差，或要求非人物區的紋理一致。

## 真實照片

`benchmarks/results/color-match-p1/real.json`。人物與背景指標使用 P0 的人工內部框，不用模型遮罩評分。

| 案例 | Scene 2.2 背景 | P1 背景（人物保護） | P1 全圖（完整風格） | Scene 2.2 全圖 |
|---|---:|---:|---:|---:|
| NASA demo_reference（真實重調色） | 3.05 | 1.51 | 1.23 | 2.71 |
| NASA 同場景 4 種風格平均 | 3.90 | 1.29 | 0.78 | 3.80 |
| COCO 872 同場景 4 種風格平均 | 3.47 | 1.36 | 0.93 | 4.06 |
| NASA／COCO 同場景未調色（漂移） | 0.26／0.15 | 0.00／0.00 | 0.00／0.00 | — |

跨場景真實案例中，P1 背景與 Scene 2.2 相近（多數略低 0.1–0.5，少數略高，最多 0.16），人物內部變化 0.15–1.37（色調通過）。未調色跨場景參考的漂移仍存在：NASA 1.45、COCO 4.68（人物保護模式）。

## P0 基線重現（`p0_rerun.json`）

- **輸入：** 凍結 TIFF 重建後 SHA 與 P0 完全相同（b763932a…）；P0 `verify` 16 份收據通過；44 tests + 3 subtests 通過。
- **捨入差異：** P0 `guard.py` 在本機因 Scene 2.2 輸出雜湊不同而中止。15 例中有 4 例不同，原因是 Intel 與 AMD EPYC 的 numpy SIMD 浮點捨入。
- **數值重現：** 以相同計算重跑，所有 ROI 中位數與 P95 最大差 0.0；B 背景 5.4011、人物 4.1051→0、identity 2.7169，與 P0 完全一致。
- **結論：** 跨 CPU 時逐位元雜湊不是可攜的驗收方式，應改用數值容差。

## 效能（`perf.json`，Linux x86-64，2 vCPU，無 GPU，每種尺寸獨立程序）

| 尺寸 | 遮罩 s | 擬合·跨場景 s | 擬合·同場景 s | 保護渲染 s | 僅色表 s | 峰值 RSS MiB |
|---|---:|---:|---:|---:|---:|---:|
| 2MP | 1.44 | 0.46 | 2.57 | 1.73 | 0.32 | 1171 |
| 12MP | 1.89 | 0.62 | 0.82 | 10.34 | 1.65 | 2383 |
| 24MP | 1.83 | 0.44 | 0.93 | 17.33 | 3.76 | 2522 |
| 40MP | 2.03 | 0.50 | 1.15 | 22.73 | 5.25 | 2727 |

- 修正前，24 MP 需 27.5 s／5.0 GiB，40 MP 因記憶體不足被系統終止。
- 2 MP 的同場景擬合比較慢，是配準在較小測試圖上的路徑差異。只有 2 次重複，作診斷用。
- **未測：** Apple Silicon、Intel Mac、Windows、RTX 3080、Metal／CUDA。保護渲染是純 NumPy；GPU 化只能在實機量測後宣稱。

## 研究介面與批次

- **`app.py`：** PySide6，沿用產品 `STYLE` 與 `Knob`。
  - 控制：模式、整體強度、色調通過、七區力度、邊緣貼合／羽化／擴張、加入／移除筆刷、配方層級的復原／重做、33³／64³。
  - 視圖：追色結果、原圖、分割比較、保護區疊圖、ΔE00 熱圖、保護力度圖。
  - 匯出：從原圖全解析度重新擬合並渲染，輸出 TIFF、配方 JSON、全域色表。
- **`batch.py`：** 每張照片獨立重算遮罩與擬合，配方綁定各自 SHA。
- **`ui_smoke.py`（Linux offscreen）：** 以下項目全部通過：模式切換、筆刷、復原／重做、重新分析逐位元一致、匯出配方逐位元重播、原檔不變、批次順序無關。這不構成原生桌面驗收（Gate D）。

## 重現

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r research/color_match_p1/requirements.txt   # numpy 2.3.5, opencv 4.13.0.92, colour-science 0.4.7
export PYTHONPATH=. OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 QT_QPA_PLATFORM=offscreen
# 模型：從 v2.3.0 原始碼包（SHA b645620e…）取出已釘選資產，不進 Git
python -m research.raw_color_v3.stage ToneRelay_2.3.0_Source.zip           # portrait.onnx
# skyseg.onnx 等同法依 SOURCE_ASSETS.json 驗證後放入 tone_relay/assets/
python -m research.color_match_p1.verify                                   # 收據稽核，免資料
python -m pytest -q research/color_match_p1/test_p1.py                     # 13 tests
python -m research.color_match_p1.bench holdout --out ../holdout-new.json  # 約 30 分鐘（2 vCPU）
python -m research.color_match_p1.bench dev --out ../dev-new.json
python scripts/fetch_raw_qa.py ../fixtures                                  # COCO 872 與三份 RAW
python -m research.color_match_p1.realeval ../real-new.json
python -m research.color_match_p1.p0_rerun ../fixtures ../p0-new.json       # 需先依 P0 重建 fixed.tif
python -m research.color_match_p1.repeat_probe ../repeat-new.json
python -m research.color_match_p1.perf ../perf-new.json --sizes 12MP --repeats 2
python -m research.color_match_p1.app photo.jpg --ref ref1.jpg --ref ref2.jpg
python -m research.color_match_p1.batch --ref ref.jpg --out ../batch-out a.jpg b.jpg
python -m research.color_match_p1.report ../report.html --shots ../shots    # 需本機影像快取
```

新增依賴：`colour-science 0.4.7`（BSD-3-Clause），只供合成基準使用光譜資料與感光曲線；引擎與介面不依賴它。

## 限制

- 單張 RGB 無法唯一還原反射光譜、光源與相機響應。白平衡層與保護層是可分離的影像處理合約，不是光譜重建。本輪沒有做 intrinsic decomposition 或照明估計模型的實測。E1 的描述子方法是最接近「先分離光源再轉風格」的嘗試，結果為否決。
- 合成資料的光譜來源為實測，但幾何與材質是程序化生成，不能代表真實皮膚次表面散射、布料或髮絲。
- 真實照片只有 NASA 與 COCO 872 兩位人物，且無不同膚色、彩色假髮、逆光的真實受授權樣本。這部分需要使用者提供授權照片。
- 介面只經 Linux offscreen 測試；計時只有 Linux CPU。
