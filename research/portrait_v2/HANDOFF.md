# Portrait Engine V2 交接（Checkpoint P0–P9c、P7d、P8a）

| 項目 | 值 |
|---|---|
| Repository | `BC8051/ToneRelay-Studio`（公開） |
| Branch | `research/portrait-engine-v2` |
| Base commit | `548f3a01f5847440db6e342fce4bae31ca76a16e`（`studio/2.3.3` = tag `v2.3.3`） |
| 最新實作 commit | 見根目錄 `TASK_STATUS.json` 的 `portrait_v2.checkpoint_sha`（本檔之後若再有提交，以該欄與 `git ls-remote` 為準） |
| 目前 Checkpoint | P0–P5 完成（P3、P4 有未達成的驗收目標）；P6 第一版＋遮擋保護（P6b）；P7 身形變形第一版（P7a）；P8 只有長直線保護；P9–P10 未開始 |
| 判定 | Development **PARTIAL** |

## 已完成

- **P0** 2.3.3 人像架構審查（[REPORT.md](REPORT.md) §1）、固定案例 61 例（[cases.json](cases.json)）、2.3.3 基準重現（OCHuman、300W）。
- **P1** Evoto／像素蛋糕官方資料研究，A–E 分類；模型與授權調查（[MODEL_REGISTRY.md](MODEL_REGISTRY.md)）。
- **P2** 統一人物分析：`tone_relay/portrait_v2/`（`engine`、`schema`、`coords`、`store`）。多人、臉身配對、座標鏈、快取用的 sidecar、局部重新偵測、手動覆寫。
- **P3** 478 點臉部骨架：具名控制點、語義分區、頭部姿態、可見側、臉部語義遮罩（`facemesh`、`face_topology`）。
- **P4** 人體表面融合：部位歸屬、橫截面、胸腰臀與四肢區域、朝向、腿部狀態（`surface`）。
- **P5** Portrait Lab：`portrait_lab/`，macOS Apple Silicon 與 Windows x64 封裝版（GitHub Actions `portrait-lab.yml`）。

- **P4b** 胸部控制區補強（小幅改善，見 BENCHMARKS §4b）。
- **P6a** 五官重塑第一版：`warp.py`、`face_reshape.py`，Lab 滑桿／預覽／全解析度匯出（[P6_FACE_RESHAPE.md](P6_FACE_RESHAPE.md)）。

- **P6b** 側臉臉外殘留位移修正、眼鏡與手貼臉保護（細框眼鏡偵測不到，需手動）。
- **P7a** 身形變形第一版：`body_reshape.py`，8 個寬度控制、手臂跟隨、他人與長直線保護、停用原因；Lab 0.3.0 身形滑桿（[P7_BODY_RESHAPE.md](P7_BODY_RESHAPE.md)）。
- 深度估計可行性探測：未採用（同上文件末節）。
- **P7b** 胸部定位文獻調查與實測（[P7B_CHEST_RESEARCH.md](P7B_CHEST_RESEARCH.md)）：RTMW3D、深度、較大偵測模型都測過，未採用；修正側身胸部高度把邊界值誤標為量測的問題；以 ANSUR II 核對先驗。

- **P9a** V2 磨皮與均勻膚色：`skin.py`，Lab 0.4.0「膚質」工具；2.3.3 去雜毛在淺色假髮上無效已重現（[P9_RETOUCH.md](P9_RETOUCH.md)）。
- **P9b** 去雜毛第一版：`flyaway.py`（偵測＋移除），Lab 0.5.0 膚質工具內的「去雜毛」滑桿；只在使用者兩張私人照片上人工檢視過（照片不在倉內）。
- **P9c** 去雜毛第二版（殘段四個原因修正、只取背景的填補、選取放寬）與「膚色統一度」（`skin.unify`）：Lab 0.6.0（[P9_RETOUCH.md](P9_RETOUCH.md) §6）。
- **P7c** 腿長、身高：`body_reshape.stature_field`（整列拉伸，量得到且直立才提供）；Lab 0.7.0（[P7_BODY_RESHAPE.md](P7_BODY_RESHAPE.md) 末節）。
- **P7d** 頭部大小、肩寬、頸部：`body_dense.py`。**P8a** 偵測物件保護（`detect.py` 保留非人物實例、`engine._attach_objects`）與單次重取樣（`warp.apply_chain`）：[P8_PROTECTION.md](P8_PROTECTION.md)。Lab 0.8.0 另修正「圖層蓋住調整結果」與「封裝版無法下載模型」。
- **P8b** 人物圖層與 LaMa 補背景：`layer.py`，Lab 0.9.0 預設開啟（[P8_PROTECTION.md](P8_PROTECTION.md) 後半）。擁有者決定：胸圍維持簡單版、不做多人隔離、正式版要用人物圖層。
- **P9d** 塗抹式去雜毛（Lab 1.0.0）。**P8c** 人物圖層改用 BiRefNet Lite 描邊：`matting.py`（Lab 1.1.0）。

## 擁有者對整合的要求（2026-12-17，試用 0.9.0 後）

- 人物圖層可接受；AI 補背景在其 Mac 上約 5–10 秒，可接受。
- **整合進 Studio 時不顯示骨架與任何偵測點**：像像素蛋糕一樣只有滑桿，拉了直接顯示結果。Lab 的骨架、控制點、圖層是研究工具，不帶進 Studio 介面。
- 胸圍維持簡單版；不做多人隔離；身形與五官調整預設走人物圖層。
- 擁有者決定：**不保留手動修正入口**，與像素蛋糕相同；偵測錯的照片只顯示滑桿停用與原因。
- 膚色統一度、腿長與身高的幅度：擁有者認為可以。去雜毛在 0.9.0 找不到（滑桿在膚質工具的捲動區下方），0.9.1 在「目前功能」加了獨立的「去雜毛」項目，尚待擁有者試用。

## 未完成

P6 其餘控制（頭部大小、額頭、髮際線等）與耳環保護；多人隔離（擁有者決定不做）（腿長、身高是整列拉伸，旁人會一起被拉長）；P8 一般物件與衣物紋理保護；P9 既有人像精修接入；P10 效能最佳化與競品比較。
未達成的目標與已知失敗見 [BENCHMARKS.md](BENCHMARKS.md) §5 與 [KNOWN_ISSUES.md](KNOWN_ISSUES.md)。

## 修改檔案（相對 2.3.3，全部是新增；既有檔只改 `.gitignore` 與三個根帳本）

```
tone_relay/portrait_v2/   __init__ models detect wholebody parsing facemesh face_topology surface schema engine coords store overlay
                          warp layer matting face_reshape body_reshape body_dense skin flyaway
portrait_lab/             __init__ __main__ app session selftest model_fetch README.md
portrait_lab_main.py      scripts/portrait_lab.spec  scripts/portrait_lab_assets.py  scripts/portrait_lab_summary.py
benchmarks/portrait_v2/   common eval_ochuman eval_300w eval_reshape eval_body eval_skin eval_unify eval_stature probe_depth probe_pose3d
                          probe_normals probe_parts eval_dense perf compare build_cases
tests/test_portrait_v2.py tests/portrait_lab_smoke.py
.github/workflows/portrait-lab.yml
research/portrait_v2/     REPORT BENCHMARKS MODEL_REGISTRY KNOWN_ISSUES HANDOFF cases.json results/
```

`tone_relay/` 既有的人像程式（`portrait_*.py`、`reshape.py`、`retouch.py`、`ai_masks.py`、`people.py`、`desktop.py`）沒有改動。

## 測試（實際執行）

| 測試 | 環境 | 結果 |
|---|---|---|
| `tests/test_portrait_v2.py`（座標、表面、修正、變形場、身形 6 項、真實推論） | Linux 本機；GitHub 託管 Ubuntu 24.04、macOS 15（M1 虛擬機）、Windows Server 2022 | Linux 本機 P7a 程式 37 通過。CI 記錄見 `TASK_STATUS.json` |
| `tests/portrait_lab_smoke.py`（真實 Qt 視窗、滑鼠拖曳、鍵盤微調、鎖定、Undo/Redo、儲存、重開還原、匯出、新舊切換） | 同上，Qt offscreen | 通過；另以 3072 px 照片（分析框縮放 1.2）在 Linux 通過 |
| 封裝後 `--self-test`、`--launch-test`（原生視窗） | macOS arm64、Windows x64 託管機 | 通過 |
| 乾淨 clone 驗證 | Linux，無模型 | 編譯通過；15 通過、5 因無模型而略過（`74297a6`） |
| 乾淨 clone＋依本檔指令還原資產與模型 | Linux | `de68a39`：21 通過、GUI 測試通過、來源稽核通過 |
| 2.3.3 既有測試全套 | — | **未執行**（既有程式未改動） |

略過與阻礙：實體 M4、RTX 3080、任何 GPU 未測；無法從本環境下載 Actions artifact（網路白名單擋下 blob 主機），封裝檔的 SHA-256 取自建置機輸出的 check annotation，**沒有重新下載核對**。

## 模型

見 [MODEL_REGISTRY.md](MODEL_REGISTRY.md)（來源、固定版本、SHA-256、授權）。權重不在 Git，也不在封裝檔內。

## 測試產物

| 產物 | 位置 | 保存 |
|---|---|---|
| 基準原始結果 | `research/portrait_v2/results/*.json`（在 Git） | 永久 |
| 封裝版與自我測試報告、視窗截圖 | Actions artifacts（見 `TASK_STATUS.json` 的 run 與 SHA-256） | 30 天 |
| 測試資料與模型 | 不在 Git；依下方指令重新取得 | — |

## 在新聊天室恢復

```bash
git clone https://github.com/BC8051/ToneRelay-Studio && cd ToneRelay-Studio
git checkout research/portrait-engine-v2 && git ls-remote origin refs/heads/research/portrait-engine-v2
python3.12 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt pytest pycocotools
gh release download v2.3.3 -p ToneRelay_2.3.3_Source.zip -D seeds          # 2.3.3 內建人像模型的來源
python scripts/portrait_lab_assets.py seeds/ToneRelay_2.3.3_Source.zip
TONERELAY_PORTRAIT_V2_MODELS=$PWD/models/portrait_v2 python -m portrait_lab.model_fetch --all
QT_QPA_PLATFORM=offscreen python -m pytest -q -rs tests/test_portrait_v2.py
QT_QPA_PLATFORM=offscreen python tests/portrait_lab_smoke.py tone_relay/assets/demo_source.jpg
python -m portrait_lab                                                      # 開啟 Lab
```

基準資料（Hugging Face，以 `https://huggingface.co/datasets/<repo>/resolve/<rev>/<file>` 直接下載；`hf_hub_download` 走的 xet 主機可能被擋）：
`ayh015/OCHuman`@`9869a288` 的 `OCHuman.zip`（SHA-256 `9a953abc…291dd8`）、`quoctai219/300W`@`b021c71e` 的 `300w_dataset.zip`。
六張開放授權照片的來源網址在 `cases.json`。

環境注意：2 核 8 GB 的環境一次只能跑一項基準；同時跑兩項會被系統終止。300W 全量約 74 分鐘，OCHuman 300 張約 17 分鐘。

## 下一步（依序）

1. **多人隔離**：最差案例都是兩人被偵測成一人。換成 RTMDet-Ins-m（黏合 21 → 14）需重跑全部姿態與胸部基準；另需偵測「一個遮罩內有兩個身體」的方法。重跑 `eval_body` 看 > 5 px 比例。
   **朝向真值**：取得 MEBOW（COCO 身體朝向標註）驗證朝向規則；測 BodyPix 的軀幹正反面分割。
2. **P8**：可提示的物件分割（先核對授權）保護彎曲道具、背包、椅子；衣物紋理；把臉與身體合成單一變形場。
3. **P7 其餘控制**：肩寬（手臂需隨肩平移）、腿長與身高（需改畫面高度或局部拉伸）、頭部大小、頸部。
4. **P6 後續**：細框眼鏡偵測、耳環；頭部大小、額頭、髮際線；與競品對照幅度。
5. **P4**：胸部放置後不合理的 75 例逐一分類；腰、臀、大腿建立有真值的指標；較大的偵測模型；RTMW-l 比較。
6. 以使用者授權的真實高解析度人像與 Evoto／像素蛋糕同圖輸出補齊案例與盲測；幅度校正。
7. 法務確認 RTMW 與 SegFormer-B2 clothes；若不可商用，尋找或自行訓練替代模型。
