# 柔和風格建議（保留內容）｜P2 區域保護可選模式候選（基於 v2.3.3）

**狀態：候選，未合併，未發布。** 模式預設關閉；關閉時渲染路徑與 2.3.3 相同。
**分支：** `product/color-match-content-guard-2.3.3`，基線 `studio/2.3.3` = `548f3a01f5847440db6e342fce4bae31ca76a16e`（v2.3.3）。與同場景候選（`product/color-match-same-scene-2.3.3`，PR #16）互相獨立。
**來源研究：** P2 `5799bd2` 的凍結候選 `s22_content75`（`research/color_match_p2/route.py`）＋ P1 保護渲染與遮罩細化（`research/color_match_p1/engine.py`、`masks.py`）。
**負責：** Claude（AI 追色）。

## 為什麼是「柔和風格建議」而不是「精準追色」

P2 盲測（只評一次）與真實照片顯示：單張不同場景的參考，任何方法（含現行 Scene 2.2）的全圖誤差都只和「不編輯」打平（盲測 5.56／5.85 vs 不編輯 5.59；真實 5.12／5.86 vs 5.13 ΔE00）。P2 候選能可靠改善的是**保留原有顏色**：材質固有色偏差 3.85 → 1.69、膚色 4.96 → 0.49、參考未調色時的漂移 3.83 → 1.98。

所以介面這樣區分：

| 名稱 | 何時用 | 本分支 |
|---|---|---|
| **柔和風格建議（保留內容）** | 單張或少數不同場景的參考；要保留人物、衣物、天空等原本顏色 | 新增，選用 |
| **精準參考配對** | 參考是同一張照片（重裁、重調色），或多張參考的共識 | 同場景部分在 PR #16；多參考在 P3 研究 |

面板說明文字直接寫明：「單張不同場景的參考只能做柔和的風格建議…要精準追色，請用同一張照片的參考或多張參考。」

## 控制

追色面板新增勾選「柔和風格建議（保留內容）」，勾選後顯示 10 個滑桿，每次調整是一個獨立的歷史項目：

| 控制 | 預設 | 類型 |
|---|---:|---|
| 全局追色強度 | 75% | 追色層與「不含追色的同一編輯」之間的線性混合（P2 的 75%） |
| 區域保護強度 | 100% | 所有區域的總倍率 |
| 人物及膚色 | 90% | 空間（portrait.onnx）；臉 = 值，身體皮膚 = 值 × 8/9（P2：.9／.8） |
| 頭髮 | 50% | 空間（portrait.onnx） |
| 衣物 | 50% | 空間（portrait.onnx 的衣物＋配件類） |
| 天空 | 50% | 空間（skyseg.onnx × 背景） |
| 植被 | 40% | 空間，**色相／彩度啟發式**（沒有釘選的植被模型） |
| 中性灰 | 0% | 逐像素色彩類（OKLab 彩度 < 0.02–0.055） |
| 深色 | 0% | 逐像素色彩類（OKLab L < 0.22–0.40） |
| 高飽和材質 | 0% | 逐像素色彩類（OKLab 彩度 > 0.10–0.17） |

預設值逐項重現 P2 凍結候選；後三項為新增，預設 0，因此預設輸出就是 P2 候選。

## 渲染語義

- 保護只撤回**追色層**：同時建立「含追色」與「不含追色」（保留使用者自己的調色與底片）的兩個色表；受保護像素在 OKLab 把色度拉回後者、**保留追色的亮度變化**（P2 tone pass 100%，避免亮度斷層）。使用者的調色在所有地方都保留（測試 `test_protection_withdraws_only_the_match_chroma`）。
- 區域聯集採加法（P1 Round 2），細化為引導濾波＋羽化＋保護核心（P1 預設）。
- 空間權重在最多 12 MP 的工作解析度計算，渲染時逐條放大；色彩類權重在全解析度逐像素計算。
- 空間權重**不寫入**全域色表；匯出 `.cube` 仍只有全域部分。
- 遮罩從要渲染的影像本身計算（預覽與匯出各自計算），不跨照片沿用。
- 模型缺檔：只套整體強度與色彩類保護，面板顯示缺少哪個模型。

## 變更檔案

- `tone_relay/content_guard.py`（新）：設定、記錄、區域平面、細化、權重、`GuardPlan.mix`。
- `tone_relay/imaging.py`：`render_color(..., guard=None)`；沒有計畫時不進入新程式碼。
- `tone_relay/preview.py`：`color` 元組第 6 項為保護設定；快取不含追色色表與權重。
- `tone_relay/exports.py`：由 `state.match_guard` 建立計畫後渲染。
- `tone_relay/edit_state.py`：`EditSettings.match_guard`（`tonerelay.colormatch.guard/1`）；壞記錄只關閉此模式。
- `tone_relay/batch.py`、`tone_relay/desktop.py`：面板、同步、Undo／Redo、批次範本（重新擬合的照片沿用錨點照片的保護設定）。
- `tone_relay/ui_strings.json`：16 條簡中／英文字串。
- `tests/test_content_guard233.py`（新，14 項）、`benchmarks/content_guard_perf.py`（新）。

## 證據（Linux x86-64、2 vCPU、CPython 3.12.13、offscreen；非原生平台）

**測試**：193 項通過，0 skip（新增 14，含真實人像遮罩、批次 TIFF 匯出、Qt 開關／旋鈕／Undo／Redo／存檔重開）；`color22_smoke.py`、`qt_smoke.py` 通過。

**與 P2 研究版對等**（同一組 SOURCE_ASSETS 釘選模型；COCO 872、v2.3.0 示範圖、scikit-image astronaut × coffee／chelsea／rocket 參考，共 9 組）：平均差 0.006／65535，99 百分位 0；最大 36／65535（約 8-bit 的 0.14 級，取整與插值差異）。腳本 `research/color_match_p3/parity_product_guard.py` 在研究分支 C。

**全尺寸效能**：見 `benchmarks/results/color-match-content-guard-2.3.3/perf.json` 與下表。

| RAW | 像素 | 無保護渲染 | 有保護：分割＋細化 | 有保護：總計 | 峰值 RSS 無／有 |
|---|---:|---:|---:|---:|---:|
| Canon 70D | 20.2 MP | 1.62 s | 8.83 s | 15.27 s | 0.56／1.84 GiB |
| Fujifilm X-T5 | 40.1 MP | 3.74 s | 11.47 s | 26.03 s | 0.95／1.95 GiB |
| Sony a7R V | 61.0 MP | 4.99 s | 10.83 s | 31.41 s | 1.35／2.07 GiB |

Linux x86-64、2 vCPU、渲染 2 執行緒、不用 GPU；每列獨立程序；不含 RAW 解碼（4.77–22.35 s）。輸出皆為 RGB16。對照 P2 研究版 61 MP P2 渲染 23.4 s／峰值 4.0 GiB（遮罩另計）。

## 已知限制

1. 植被是啟發式（綠色相＋彩度），會把綠色衣物以外的綠色物體當植被；人物區已排除。
2. 沒有遮罩疊圖與手動筆刷（P1 研究介面有）；本模式只能用滑桿調整。
3. 多人照片的各人物不能分開設定。
4. 單張不同場景參考本質上無法精準；本模式不宣稱精準追色。
5. 原生 Mac／Windows、實體 M4／RTX 3080、GPU 路徑未驗。

## 回退

- 使用者端：取消勾選（一個歷史項目）。
- 程式：還原本分支相對 `548f3a0` 的變更，或繼續使用 v2.3.3。
- 目錄：舊版忽略 `match_guard`，以完整追色重現（不含保護）。

## 重現

```bash
git worktree add ../content-guard origin/product/color-match-content-guard-2.3.3
cd ../content-guard
# 模型：從 v2.3.3 Source.zip 取出 portrait.onnx、skyseg.onnx 並依 SOURCE_ASSETS.json 驗證
python scripts/fetch_raw_qa.py ../fixtures
export PYTHONPATH=. QT_QPA_PLATFORM=offscreen OMP_NUM_THREADS=1
python -m unittest discover -s tests -p 'test_*.py'
python benchmarks/content_guard_perf.py ../fixtures ../perf.json
```
