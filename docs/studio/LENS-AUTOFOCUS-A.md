# Lens Blur 附加任務 A · 自動主體與景深範圍 — 現況量測與預登記門檻（2026-12-18）

**照片是私人資料，不在本倉庫。** 本文件只記錄照片代號、量測方法和數值。疊圖、JSON 和原始照片都放在工作環境與專案私人文件中。這是附加任務 A，和 GPU 工作分開：獨立 commit，用可關閉的開關，不併入 GPU 的正確性驗收。

## 資料與分組（量測前固定）

- 來源：擁有者上傳 10 張照片，以及 2.4.0-beta.3 編輯目錄 `photo-edits.sqlite3`（唯讀副本）。
- 擁有者的鏡頭模糊設定：Amount 0.50、圓形光圈、Boost 0.20、DA V2 Small FP32 + U²-Net-P、沒有筆刷。
- 手動範圍（相對逆深度，1 = 最近）就是真值。目錄記錄 6 張手動、4 張自動。
- **調參組（6 張）**：DSC01498（手動 .349–.682）、DSCF0011（自動）、DSCF0013-bunny（自動）、DSCF0018（自動）、DSCF0043（手動 .475–1.0）、DSCF0349（手動 .417–1.0）。
- **凍結組（4 張）**：DSCF0013-fountain（手動 .45–1.0）、DSCF0047（自動）、DSCF0359（手動 .466–1.0）、DSCF0376（手動 .645–1.0）。只在最終驗證時開啟一次，不用來調參，也不先看結果。

## A-1 現況（只量調參組；本機 CPU 推論，分析網格與 Studio 相同）

| 代號 | 自動範圍 | 手動範圍 | 主體遮罩內被模糊（自動） | 手動後 | 主要原因 |
|---|---|---|---:|---:|---|
| DSC01498 | .667–1.0 | .349–.682 | 57.7 %（全在遠側） | 37.3 % | 焦點落在錯的部位：伸向鏡頭的手與道具是最近的峰，臉和頭部被當成背景 |
| DSCF0043 | .659–1.0 | .475–1.0 | 23.3 %（遠側） | 2.2 % | 焦點範圍太窄：遠端截斷，臉與頭髮被模糊 |
| DSCF0349 | .659–1.0 | .417–1.0 | 36.8 %（遠側） | 2.1 % | 主體遮罩包含前景欄杆，峰值落在欄杆與手；臉被模糊 |
| DSCF0013-bunny | .691–1.0 | （未調） | 9.0 %（遠側） | – | 焦點範圍偏窄（輕微） |
| DSCF0011 | .472–.786 | （未調） | 2.4 % | – | 正常 |
| DSCF0018 | .409–.708 | （未調） | 4.3 % | – | 正常 |

「被模糊」的定義：在 1560 px 預覽中模糊半徑超過 0.5 px；主體遮罩指 U²-Net-P 機率 > 0.5。

機制（程式碼 `lens_blur.focus_range`）：以主體權重直方圖的最高峰為中心，只保留 ±0.32 內的深度，再取 8–92 % 分位。當人物本身的深度跨度超過 0.32，而且最近的部分（伸出的手、腿、欄杆）是最高峰時，臉和頭部就落在範圍外被模糊。手動修正幾乎都是把下限往遠處拉。

## 預登記門檻（任何候選改法實作前寫下，之後不得修改）

量測對象：**凍結組 4 張**，候選改法以預設值開啟。分析與渲染設定與擁有者相同（Amount 0.50）。

- **M1 臉部保護**：臉框內被模糊的比例，每張都 ≤ 2 %。臉框來自 Studio 已有的 MediaPipe FaceMesh；偵測不到臉的照片改用主體遮罩最上方 20 % 的高度作為頭部區域。
- **M2 主體保護**：主體遮罩內被模糊的比例，4 張平均 ≤ 10 %。原本自動結果 ≤ 5 % 的照片，不得惡化超過 2 個百分點。
- **M3 與手動的焦點誤差**：對有手動值的 3 張（fountain、0359、0376），下限的平均絕對誤差 ≤ 0.08，上限的平均絕對誤差 ≤ 0.08。
- **M4 手動介入率**：M1 或「主體被模糊 > 5 %」任一不通過，就算需要手動。4 張中最多 1 張。
- **M5 邊緣**：主體邊界帶（遮罩邊界往內外各 8 px，1560 px 網格）被模糊的比例，不得比現況惡化超過 3 個百分點。
- **M6 不可以「不模糊」來過關**：背景（遮罩 < 0.1）被模糊的比例，至少要有現況的 70 %。
- 低可信度時，系統要明示並保守（擴大焦點範圍），不得默默猜測；UI 顯示偵測到的主體與焦點範圍，並能一鍵覆寫。
- Lightroom 截圖中的自動焦點框只作參考，不列入門檻（深度尺度不同）。
- 任何一項不通過：候選改法不預設開啟，只作為可選開關，並記錄失敗。

## A-3 調參組實驗（研究用，產品程式未改；凍結組未開啟）

候選規則都只用 2.4.0 已有的深度和 U²-Net-P 遮罩。頭部用「主體遮罩最上方 20 %」近似；產品版改用臉部偵測。

- **C1**：信心主體（機率 > .5；保留面積 ≥ 最大塊 10 % 的連通區）內，以 subject³ 加權取深度 3 %–99.5 % 分位，各加 ±.04。
- **C2**：2.4.0 的範圍再擴大到包含頭部深度的 5 %–95 %。
- **C3**：C1 和 C2 的聯集。**這是候選方案。**

| 代號 | 2.4.0 範圍 → C3 | 主體被模糊 2.4.0 → C3 | 頭部被模糊 2.4.0 → C3 | 背景被模糊 2.4.0 → C3 | 下限誤差（相對手動）2.4.0 → C3 |
|---|---|---|---|---|---|
| DSC01498 | .667–1.0 → .359–1.0 | 57.7 → 1.1 % | 100 → 2.4 % | 97.7 → 71.9 % | +.318 → +.010（上限 +.318 不變）|
| DSCF0011 | .472–.786 → .432–.861 | 2.4 → 1.1 % | 2.8 → 2.1 % | 65.4 → 55.3 % | – |
| DSCF0013-bunny | .690–1.0 → .524–1.0 | 9.0 → 1.1 % | 3.6 → 2.9 % | 84.3 → 66.5 % | – |
| DSCF0018 | .409–.708 → .387–.824 | 4.3 → 0.9 % | 2.6 → 2.4 % | 65.2 → 53.4 % | – |
| DSCF0043 | .659–1.0 → .476–1.0 | 23.3 → 2.2 % | 91.0 → 3.2 % | 99.0 → 86.8 % | +.184 → +.001 |
| DSCF0349 | .659–1.0 → .413–1.0 | 36.8 → 2.1 % | 100 → 2.9 % | 93.9 → 83.6 % | +.242 → −.004 |

觀察：
- 擁有者手動後的頭部數值也是 2.3–3.2 %。這代表頭部近似區域本身含有髮梢外的背景像素，而不是頭部真的被模糊。M1 的 2 % 門檻要用臉框量，不能用這個近似值。
- DSC01498 的上限仍是 1.0。擁有者選擇模糊伸向鏡頭的手和道具，C3 則保留它們清晰。這是取捨，不是錯誤；UI 的一鍵覆寫可以處理。
- 背景模糊量是現況的 74–92 %，在 M6 的 70 % 以內。

下一步（產品候選，獨立 commit）：
- 在 `LensBlur` 新增 `auto_focus`（預設 1 = 2.4.0 行為，舊編輯逐位元不變；2 = C3）。
- 加入臉部偵測取代頭部近似。
- 低信心時提示：主體深度跨度 > .6，或沒有主體。
- UI 顯示自動範圍，並可一鍵覆寫。
- 之後才用凍結 4 張做一次 M1–M6 驗證。

## A-4 Product candidate and single frozen-set validation (2026-12-18, `b254d5b`)

Product: `LensBlur.auto_focus` (1 = 2.4.0, default; 2 = C5, the C3 rule plus the inner half of each YuNet face box). It is a per-photo checkbox in the Lens Blur panel 「自動對焦 v2：臉部優先＋完整主體（實驗性）」. A note under the focus range shows the number of faces and any low-confidence reason (subject depth span > .6, no subject, no face). On the 6 tuning photos the product rule reproduces the research C5 intervals exactly.

Frozen set, run once with the pre-registered metrics (`tools/frozen_validation.py`, private output):

| Photo | 2.4.0 range → v2 | Face blurred | Subject blurred | Edge band | Background blurred | Error vs manual (low, high) |
|---|---|---|---|---|---|---|
| DSCF0013-fountain | .722–1.0 → .322–1.0 | 0.2 → 0.0 % | 6.7 → 0.0 % | 64 → 0 % | **90.7 → 22.1 %** | +.272 → **−.129**, 0 |
| DSCF0047 | .441–.755 → .409–.779 | 1.9 → 0.0 % | 1.7 → 1.4 % | 27.5 → 22.0 % | 83.5 → 77.3 % | – |
| DSCF0359 | .495–.864 → .481–.904 | 0 → 0 % | 1.5 → 1.5 % | 37.8 → 37.1 % | 73.5 → 71.4 % | +.029 → +.015, −.136 → −.096 |
| DSCF0376 | .776–1.0 → .667–1.0 | **8.6 → 0.0 %** | 3.1 → 1.0 % | 57.1 → 43.7 % | 94.9 → 84.0 % | +.131 → +.022, 0 |

| Gate | Result |
|---|---|
| M1 face ≤ 2 % on each photo | **pass** (all 0 %) |
| M2 subject mean ≤ 10 %; no regression where 2.4.0 ≤ 5 % | **pass** |
| M3 mean abs error vs manual ≤ .08 | **pass** (low .055, high .032) |
| M4 manual needed ≤ 1 of 4 | **pass** (0 of 4) |
| M5 edge band not worse by > 3 points | **pass** |
| M6 background ≥ 70 % of 2.4.0 | **FAIL**: DSCF0013-fountain keeps 22 % vs 91 % (ratio .24) |

**Decision (pre-registered rule): v2 stays opt-in, default 1.** The fountain photo's interval reaches .32, below the owner's manual .45, so most of the background stays sharp. The frozen photos are now spent for tuning purposes. The cause has to be found on other photos (or new owner photos), and the fix validated on a fresh frozen set, not on these four.

## A-5 Owner feedback on v2 and a new candidate (2026-12-18 20:2x, research only)

**Owner** (turned v2 on for DSCF0393 / 0411 / 0422 / 0425 in build gpu.3, then adjusted by hand):
- 0411 (umbrella): odd transition between the clothes and the background. This is a rendering problem at sheer fabric and the transparent umbrella, not the focus range.
- 0422: the hat and the outstretched right hand are blurred while the body is sharp.
- 0425: the foreground objects and the person were treated as one plane; the owner separated them by hand.

**New measurements** (DSCF0007 and DSCF0027, owner originals with manual ranges; measured, then used for diagnosis, so they now belong to the tuning side):

| Photo | Manual | 2.4.0 | v2 |
|---|---|---|---|
| DSCF0007 | .562–.770 | .550–.771 | .404–.808 |
| DSCF0027 | .543–1.0 | .636–1.0 | .314–1.0 |

**Cause** (overlays): the U²-Net-P mask is tight, but pixels on its rim (hair strands, sheer fabric, hem) carry the background's depth. v2 takes the 3 % depth quantile over the whole mask, so it reaches the background. The same mechanism explains the fountain M6 failure.

**Candidate C6**:
- Erode the kept components by 2 % of the short side; take the subject³-weighted depth from 10 % to 99.5 % of this core, ±.04.
- Union with the 2.4.0 interval and the inner-face 10–90 % depth. No head proxy.

Results on the 8 photos with saved planes:
- Faces: 0 % blurred everywhere.
- Background blur: close to 2.4.0.
- Mean |low error| on the 5 manual photos: 2.4.0 .172, v2 .080, **C6 .057**.
- DSCF0007 −.012, DSCF0027 +.093: C6 equals 2.4.0 on these two.
- DSCF0013-bunny is unchanged from 2.4.0 (9 % of the subject blurred).

**Validation set**: DSCF0393, 0411, 0422 and 0425. Their depth has not been analysed; the originals have been requested. Disclosure: the owner's descriptions of these four have been read.

## A-6 Pre-registration for candidate C6 on the new validation set (written before running it)

- Validation set: owner originals DSCF0393, 0411, 0422 and 0425, as uploaded through chat (downscaled by the app to 1717 px on the long side; the analysis grid is 1560 px, so the focus measurement is unaffected).
- Truth: the owner's manual ranges from `photo-edits.sqlite3`: .464–.856, .226–.918, .722–1.0, .461–.815.
- Gates (same definitions as M1–M6, Amount .5):
  - M1: face (YuNet box) ≤ 2 % blurred on each photo.
  - M2: subject mean ≤ 10 %.
  - M3: mean |error| vs manual ≤ .08 for each end.
  - M4: ≤ 1 photo needing manual work.
  - M5: edge band not worse than 2.4.0 by > 3 points.
  - M6: background blurred ≥ 70 % of 2.4.0.
- C6 becomes the product's auto_focus 2 only if all pass; otherwise it stays research and the result is reported as it is.
- The C6 rule is frozen as tested in A-5 (`tools/autofocus_c6.py`), with no change after seeing these photos.

## A-7 C6 validation result (run once, as pre-registered in A-6)

| Photo | Manual | 2.4.0 | v2 | C6 | Note |
|---|---|---|---|---|---|
| DSCF0393 | .464–.856 | .464–.825 | .419–.915 | **.464–.879** | all close; C6 best |
| DSCF0411 | .226–.918 | .503–.825 | .470–.914 | .499–.852 | owner opened the range very wide to hide the umbrella / sheer-fabric transition: a rendering problem no focus rule reproduces |
| DSCF0422 | .722–1.0 | .808–1.0 | **.712–1.0** | .808–1.0 | v2 right; C6's erosion drops the hat and the outstretched hand → face 4.5 % blurred |
| DSCF0425 | .461–.815 | .573–**.927** | .543–1.0 | .568–1.0 | owner blurs the near foreground; v2 / C6 keep it sharp (the saliency mask includes the objects) |

Mean |error| low / high:
- 2.4.0: .119 / .059
- v2: .095 / .062
- C6: .117 / .069

Gates for C6:
- **M1 fail**: DSCF0422 face 4.5 %.
- **M3 fail**: low error .117.
- M2, M4, M5 and M6 pass.

**C6 is not adopted.** No single rule wins: the photos want opposite things.
- DSCF0422 needs the range widened to thin parts.
- DSCF0425 needs a near foreground excluded that the saliency mask calls "subject".
- DSCF0411 is a rendering issue at semi-transparent materials.

Directions, none validated:
1. A person-specific mask (people segmentation instead of salient-object detection), so props and luggage are not "subject".
2. Edge handling for sheer and transparent materials in the renderer.
3. Keep making the one-click override easy.

auto_focus 2 (v2) stays opt-in as it is.
