# P3 交付 D：真實照片 RGB16 對照與效能

**分支：** `research/color-matching-v3-p3-evidence`，從 P3 `090df67` 分出，只加證據檔，不改程式。
**對照包：** `ToneRelay-ColorMatch-P3-RGB16.zip`，114,486,134 bytes，SHA-256 `b66ca464c0c70e839e47aa984950c83be72a04e633db4c1935a8588b5d3a8d5b`。
- 內含 54 個 16-bit sRGB TIFF（zlib 無損，1024 px）。
- 不在 Git 內，已在對話中傳送。
- 每個 TIFF 的 SHA-256 在 `benchmarks/results/color-match-p3-evidence/kit_manifest.json`；產生程式為 `research/color_match_p3/kit3.py`。

## 對照結果（相對已知真值的平均 CIEDE2000，愈低愈好）

### A｜同一張照片（PR #16）

RAW（Legacy）對「裁切＋已知調色」的 JPEG。

| 相機 | 不編輯 | 現行 2.3.3（開關關閉） | 同場景精準追色（開關開啟） |
|---|---:|---:|---:|
| Fujifilm X-T5 | 5.36 | 3.34 | 0.60 |
| Sony a7R V | 3.62 | 2.34 | 0.80 |
| Canon 70D | 5.43 | 3.17 | 0.62 |

### B｜單張不同場景參考（PR #17）

參考為 scikit-image coffee 套上 tobacco 風格。

| 目標 | 不編輯 | 現行 Scene 2.2 | 柔和風格建議（預設） |
|---|---:|---:|---:|
| COCO 872 | 4.50 | 4.85 | 3.95 |
| NASA 示範圖 | 4.64 | 3.70 | 3.42 |
| astronaut | 4.65 | 3.70 | 3.41 |

### C｜多參考（P3 研究）

目標為 NASA 示範圖，6 張不同場景參考。

| 風格 | 不編輯 | Scene 2.2 k1 | Scene 2.2 k6 | P3 色彩共識 k6 | WCT2 k1（僅研究） |
|---|---:|---:|---:|---:|---:|
| tobacco | 4.64 | 5.18 | 5.08 | 2.83 | 10.72 |
| faded_teal_vig | 8.01 | 8.78 | 7.79 | 7.17 | 12.56 |

這些只是個例，用來目視與交叉檢查。統計結論以 P3 報告的 p3blind 與真實組為準。

## 效能（Linux x86-64、2 vCPU、CPython 3.12.13、不用 GPU）

| 項目 | 數字 | 來源 |
|---|---|---|
| 同場景判定＋擬合，1560 px（無其他負載） | 1.4–2.2 s | PR #16 repeat matrix |
| 同場景判定＋擬合，1024 px（與基準同時執行） | 2.3–4.9 s | `kit_notes.json` |
| 同場景匯出 | 與現行相同（只套色表）：61 MP 為 4.99 s、峰值 1.35 GiB | PR #17 perf 的無保護列 |
| 內容保護，20／40／61 MP | 15.27／26.03／31.41 s；峰值 1.84／1.95／2.07 GiB；輸出 RGB16 | PR #17 `perf.json` |
| P3 估計器，360×270，每例 | 0.64 s（Scene 2.2 0.14 s、P2 2.27 s、E1 0.86 s） | `p3blind_once.json` |
| WCT2，360×270，每例 | 10.5 s；worker 512 px 約 2 GiB；1024 px 合併 6 張參考時超過 5.4 GiB 被系統終止 | `perf_summary.json` |

**未測：** 實體 Apple Silicon、Intel Mac、Windows、RTX 3080、任何 GPU 路徑。

## 回退

純證據分支。產品維持 v2.3.3。
