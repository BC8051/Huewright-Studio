# Portrait Engine V2 交接（Checkpoint P0–P6a）

| 項目 | 值 |
|---|---|
| Repository | `BC8051/ToneRelay-Studio`（公開） |
| Branch | `research/portrait-engine-v2` |
| Base commit | `548f3a01f5847440db6e342fce4bae31ca76a16e`（`studio/2.3.3` = tag `v2.3.3`） |
| 最新實作 commit | 見根目錄 `TASK_STATUS.json` 的 `portrait_v2.checkpoint_sha`（本檔之後若再有提交，以該欄與 `git ls-remote` 為準） |
| 目前 Checkpoint | P0–P5 完成（P3、P4 有未達成的驗收目標）；P6 第一版完成（P6a）；P7–P10 未開始 |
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

## 未完成

P6 其餘控制與遮擋物保護、P7 身形變形、P8 背景／衣物／配件／他人保護、P9 既有人像精修接入、P10 效能最佳化與競品比較。
未達成的目標與已知失敗見 [BENCHMARKS.md](BENCHMARKS.md) §5 與 [KNOWN_ISSUES.md](KNOWN_ISSUES.md)。

## 修改檔案（相對 2.3.3，全部是新增；既有檔只改 `.gitignore` 與三個根帳本）

```
tone_relay/portrait_v2/   __init__ models detect wholebody parsing facemesh face_topology surface schema engine coords store overlay
portrait_lab/             __init__ __main__ app session selftest model_fetch README.md
portrait_lab_main.py      scripts/portrait_lab.spec  scripts/portrait_lab_assets.py  scripts/portrait_lab_summary.py
benchmarks/portrait_v2/   common eval_ochuman eval_300w perf compare build_cases
tests/test_portrait_v2.py tests/portrait_lab_smoke.py
.github/workflows/portrait-lab.yml
research/portrait_v2/     REPORT BENCHMARKS MODEL_REGISTRY KNOWN_ISSUES HANDOFF cases.json results/
```

`tone_relay/` 既有的人像程式（`portrait_*.py`、`reshape.py`、`retouch.py`、`ai_masks.py`、`people.py`、`desktop.py`）沒有改動。

## 測試（實際執行）

| 測試 | 環境 | 結果 |
|---|---|---|
| `tests/test_portrait_v2.py`（幾何、修正、sidecar 15 項＋真實推論 6 項） | Linux 本機；GitHub 託管 Ubuntu 24.04、macOS 15（M1 虛擬機）、Windows Server 2022 | Linux 本機最終程式 21 通過。CI 記錄見 `TASK_STATUS.json` |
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

1. **P6 後續**：眼鏡／手／耳環等遮擋物設為錨點；查明頭部外圍殘留位移；補頭部大小、額頭、髮際線等需要頭髮遮罩的控制；與競品對照幅度。
2. **P4**：胸部放置後不合理的 75 例逐一分類；腰、臀、大腿建立有真值的指標；較大的偵測模型；RTMW-l 比較。
3. **P7／P8**：以 `surface.Region` 的橫截面驅動身形；布料／剛性配件／他人遮罩作為約束；先重現並修正「大腿寬、腿長無效」。
4. 以使用者授權的真實高解析度人像與 Evoto／像素蛋糕同圖輸出補齊案例與盲測。
5. 法務確認 RTMW 與 SegFormer-B2 clothes；若不可商用，尋找或自行訓練替代模型。

## 回退

刪除上列新增檔案即回到 2.3.3；沒有任何既有功能依賴 V2。
