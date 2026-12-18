# 同場景精準追色＋非破壞重播｜產品整合候選（基於 v2.3.3）

**狀態：候選，未合併，未發布。** 開關預設關閉。不改版本號（仍為 2.3.3 / 20303）。
**分支：** `product/color-match-same-scene-2.3.3`，基線 `studio/2.3.3` = `548f3a01f5847440db6e342fce4bae31ca76a16e`（v2.3.3，2026-12-16 發布）。
**來源研究：** P1 `a6ce454`（route-2、合約草案）＋ P2 `5799bd2`（route-3 子像素配準）。依 `research/color_match_p1/SAME_SCENE_TOGGLE_CONTRACT.md` 實作。
**負責：** Claude（AI 追色）。

## 範圍

| 包含 | 不包含 |
|---|---|
| 同一張照片判定（route-3：粗配準 → ECC → 紋理 → 子像素校正後的雜訊指紋） | 跨場景演算法（照舊 Scene 2.2，逐位元不變） |
| identity：完全相同或未調色的裁切／縮放／RAW↔JPEG → 不改色 | P2 區域保護（另一個 PR，分支 B） |
| 配對色表 33³／64³ 擬合，存進既有 `match.lut` | P3 跨場景風格分解（研究分支 C） |
| 配方 `match_p1`：證據、原檔 SHA、解碼摘要、色表 SHA | 新模型、GPU、Lightroom 匯入 |
| 批次逐張判定與擬合、貼上設定隔離、Undo／Redo、存檔重開、拒用失效配方 | |

## 變更檔案

- `tone_relay/same_scene.py`（新）：P1 route-3 的產品版。常數與研究版相同，版本 `p1-route-3`、規則 `v3`。
- `tone_relay/edit_state.py`：`EditSettings.match_p1`（選用）。無法讀取的記錄只丟棄標記，`match.lut` 照常重播。
- `tone_relay/desktop.py`：追色面板開關「同場景精準追色（研究）」（QSettings `color_same_scene`，預設 False）；`_match` 分流；`_effective_match` 拒用失效配方（預覽、匯出、批次快照三處）；貼上設定隔離；提示文字。
- `tone_relay/batch.py`：`SameSceneBatch`（只帶參考，不帶色表）；每張照片從自己的原圖判定並擬合，結果附 `match_p1`。
- `tone_relay/scene_match.py`：`ReferenceGroup` 增加 `paths`、`weights`（預設空，舊呼叫不受影響）。
- `tone_relay/ui_strings.json`：15 條簡中／英文字串。
- `tests/test_same_scene233.py`（新，19 項）、`benchmarks/same_scene_repeat_matrix.py`（新）。

## 行為

| 判定 | 產品行為 | 歷史標題 |
|---|---|---|
| `same-scene-paired` | 套配對色表；亮度／色彩匹配 100%、保護膚色 0%（與 LUT 相同語義） | 同場景追色 |
| `identity` | 清除追色，照片不改色，提示「沒有可追的風格」 | 同場景追色 |
| `cross-scene` | 走既有路徑（Scene 2.2／色彩分布／同構圖），提示「不是同一張照片，已改用一般追色」 | 參考追色 |

- 多參考：只要有一張判為同場景，就只用同場景那幾張（權重平均位移）；其餘列入 `reasons`。
- 開關關閉：完全走 2.3.3 原路徑，`match_p1` 為 None。測試 `test_toggle_off_matches_the_existing_path`、`test_toggle_off_batch_is_unchanged` 比對色表逐位元相同。
- 重複按「分析並追色」：參考與開關沒變時不新增歷史項目。

### 與合約草案的一處差異（原圖綁定）

合約要求以「解碼後像素 SHA」綁定原圖。P0 已量到 X-T5 Legacy 多執行緒解碼在不同次執行間像素不同，若以像素 SHA 決定是否拒用，重新開啟目錄可能誤拒。因此：

- **拒用判斷**：原檔 SHA-256（`source_file`）＋解碼設定摘要（`decode`，RAW 選項與負片設定）＋色表 SHA 與 `match.lut` 一致＋ `route_version` 受支援。
- **像素 SHA**（`source_sha`）仍記錄，只作證據。
- 目錄本身以檔案簽章（大小、修改時間）配對設定；原檔改變後舊設定不會載入（測試已確認）。

## 證據（Linux x86-64、2 vCPU、CPython 3.12.13、offscreen Qt；非原生平台）

**產品測試**
- 基線 v2.3.3：179 項通過（已放入依 SOURCE_ASSETS.json 驗證的模型）。
- 本分支：198 項通過，0 skip（新增 19 項）。
- `color22_smoke.py`、`qt_smoke.py` 通過。
- `harness/tools/verify.py --raw X-T5.RAF`：unit PASS（198）、qt_offscreen PASS。

**與研究版對等**：P1 pairdev 全部 132 例，判定 132/132 一致，配對色表最大差 0.0。腳本 `research/color_match_p3/parity_product_route.py` 在研究分支 C。

**Repeat matrix**（`benchmarks/results/color-match-same-scene-2.3.3/repeat_matrix.json`，只用產品 API）

| 情境 | 結果 |
|---|---|
| v2.3.0 示範圖（同一張 NASA 的真實重調色） | same-scene-paired，3 次結果逐位元一致 |
| COCO 872：同一參考連續 3 次／identity 3 次 | 逐位元一致 |
| A → B → A | 最後與第一次 A 相同；B 不同 |
| 輸出再分析 | identity（不疊加）；中性軸單調 |
| 對照：舊作法以上一輪輸出再擬合 distribution | 每輪仍改色 2.10% → 0.94% → 0.44% → 0.21%（平均絕對變化） |
| 配方存檔後在新程序重播 | 雜湊相同 |
| 批次兩次＋反向順序 | 每張判定與色表雜湊相同；原檔 SHA 不變 |
| X-T5／a7R V／70D：RAW vs 未調色 JPEG、JPEG 為原圖 RAW 為參考 | 三台都 identity |
| 同上：RAW vs 裁切＋已知調色 JPEG | 三台都 same-scene；相對已知調色的平均誤差 0.32%／0.59%／0.28%，不編輯為 4.21%／4.15%／4.13% |

**Qt 流程（`EditorTests`）**：預設關閉；identity 不改像素；同場景配對後 Undo／Redo 還原像素；存檔重開記錄與預覽相同；改 RAW 設定後拒用並顯示原因；原檔改變後舊配方不載入。

**截圖**：`docs/studio/benchmarks/color-same-scene-2.3.3/same-scene-{zh-Hant,zh-Hans,en}.png`（程序生成的測試圖）。

**效能**（1560 px 預覽解析度，單參考）：判定＋擬合 0.2–2.7 s；匯出沿用既有色表路徑，不增加像素處理。

## 已知限制與待決

1. **實拍同服裝連拍**：只有合成反例與 P1 的 3／50 封存失敗；需要使用者提供授權連拍組。
2. **強烈褪色風格**可能漏判同場景：安全退回一般追色。
3. 預覽解析度 1560 px 上擬合；色表與解析度無關，匯出直接套用。合約「匯出時從全解析度重新擬合」**未實作**，理由：配對色表是全域對應，P1 研究在 2–61 MP 量測差異來自取樣，非必要；若審查者要求，可在匯出前以全解析度重跑（約 +2 s）。
4. 原生 Mac／Windows、實體 M4／RTX 3080 未驗。
5. 不提供「強制視為同一張照片」。

## 回退

- 使用者端：關閉開關，或「清除目前追色」。
- 程式：還原本分支相對 `548f3a0` 的變更；或繼續使用 v2.3.3。
- 目錄：舊版忽略 `match_p1`，以 `match.lut`＋100/100/0 重現全域色彩（`test_reader_without_match_p1_reproduces_the_global_look`）。

## 重現

```bash
git worktree add ../same-scene origin/product/color-match-same-scene-2.3.3
cd ../same-scene
# 模型與示範圖：從 v2.3.3 Source.zip（SHA e0f62696…fc13）取出並依 SOURCE_ASSETS.json 驗證後放入 tone_relay/assets
python scripts/fetch_raw_qa.py ../fixtures
export PYTHONPATH=. QT_QPA_PLATFORM=offscreen OMP_NUM_THREADS=1
python -m unittest discover -s tests -p 'test_*.py'
python tests/color22_smoke.py && python tests/qt_smoke.py
python benchmarks/same_scene_repeat_matrix.py ../fixtures ../repeat_matrix.json
```
