# P4 → Studio 2.4（或之後）的參數與 API 草案

**狀態：** holdout 客觀門檻 GO（見 README）。引擎已移植到產品候選 Draft PR #19（`tone_relay/style_learn.py`，尚未接 UI，預設關閉）。合併前仍需完成盲評。
本文件不修改產品程式。產品端目前有兩個候選：PR #16（同場景精準追色）與 PR #17（柔和風格建議），本草案與它們相容。

## 1. 三種追色路徑（依參考種類自動選擇，使用者看得到是哪一條）

| 路徑 | 條件 | 判定依據 | P4 證據 |
|---|---|---|---|
| 同場景精準配對 | 參考是同一張照片 | PR #16 的 route-3 | 見報告「same_scene」 |
| **學習我的修圖**（成對） | 參考附原圖（之前的「原圖＋調色後」） | 使用者提供成對資料 | 見報告 p4p |
| 柔和風格建議（未成對） | 只有調色後參考 | 預設；信心低時幾乎不動 | 見報告 p4u／Scene 2.2 |

「學習我的修圖」是本輪新增的產品概念。使用者從圖庫選出幾張自己修過的照片（Studio 已有原圖與非破壞配方，所以「原圖＋調色後」本來就存在），系統擬合出他的風格，再套到新照片。這是適定問題，不需要猜測場景固有色。

## 2. 參數（使用者可見）

`research/color_match_p4/p4.py:Controls`，數值範圍 0–1：

| 參數 | 預設 | 作用 |
|---|---:|---|
| `strength` | 1.0 | 整體追色強度（亮度與色彩變化一起縮放） |
| `hue` | 1.0 | 色彩變化中「轉動色相」的部分 |
| `chroma` | 1.0 | 色彩變化中「改變彩度」的部分，以及各色相扇區的彩度 |
| `lightness` | 1.0 | 亮度曲線（陰影、中間調、高光） |
| `white_balance` | 1.0 | 中性色偏（白平衡與分離色調）往群組共識移動的程度 |
| `skin` | 0.6 | 膚色保護：撤回膚色區的色相／彩度變化，保留亮度 |
| `objects` | 0.4 | 衣物及物件固有色保護 |
| `sky` | 0.3 | 天空保護 |
| `consistency` | 1.0 | 往參考群組「輸出共識」拉近的程度（參考攝影風格一致性） |

**多參考群組**：一組參考就是一個 `Style`。群組可以命名、存檔，多組並存（例如「婚禮—室內」「婚禮—戶外」），群組之間不平均。

## 3. 資料結構（建議 JSON，版本化）

```json
{
  "schema": "tonerelay.colormatch.style/1",
  "engine": "p4-style-1",
  "mode": "paired | unpaired",
  "references": [{"photo_id": "...", "file_sha256": "...", "has_original": true}],
  "fixed_transform": {"storage": "lut", "size": 33, "sha256": "..."},
  "output_consensus": {"tone": [9], "wb": [6], "chroma": [6]},
  "confidence": {"tone": 0.0, "wb": 0.0, "chroma": 0.0},
  "controls": {"strength": 1.0, "hue": 1.0, "chroma": 1.0, "lightness": 1.0, "white_balance": 1.0,
               "skin": 0.6, "objects": 0.4, "sky": 0.3, "consistency": 1.0},
  "tuning": "frozen p4_frozen.json"
}
```

- 固定轉換存成 33³ 色表，可放進現有的 `match.lut` 讓舊版重現（與 PR #16 相同作法）。
- 目標自適應的部分依賴目標本身的統計，**不能**事先烘焙成色表；每次從原圖重算，因此仍是非破壞的。
- 保護遮罩沿用 PR #17 的內容保護。

## 4. 不確定性與保守調整

- 每個分量都有信心值 0–1。實際套用強度 = 使用者控制值 × 信心值。
- 只有 1 張未成對參考時，只有色調會輕微移動（信心 0.095 × 1/2），白平衡和彩度信心為 0。面板提示「白平衡和彩度需要至少 3 張風格一致的參考」：holdout 上 k = 3 是未成對模式的最佳點（9.92）。
- 成對模式在 3 張以下會自動收縮（n / (n + 3)）；k = 20 為最佳（9.80）。建議 UI 鼓勵選 10 張以上的修圖前後配對。
- 成對模式只能從原圖套用一次（套用在已追色的結果上會加倍）。
- 介面顯示各分量的信心條，讓使用者知道哪些是真的從參考學到的。

## 5. RAW-aware（研究介面 `tonerelay.raw.frame/1`）

| 欄位 | 意義 | 來源（目前） | Native RAW Lab 對應 |
|---|---|---|---|
| `camera_rgb` | 場景線性相機 RGB，未套白平衡 | rawpy／LibRaw | Native F 的去馬賽克後線性輸出 |
| `as_shot_neutral` | 相機記錄的中性點 | LibRaw `camera_whitebalance` | DNG AsShotNeutral／廠商 WB 標籤 |
| `camera_to_xyz` | 3×3，相機 → XYZ D65 | LibRaw `rgb_xyz_matrix` | DCP／內建矩陣 |
| `exposure_ev` | 曝光正規化 | 中灰 0.18 自動 | 使用者曝光＋基線曝光 |
| `decoder` | 名稱與版本 | `rawpy x / LibRaw y` | `native_f` ＋ `native_backend` |

- 依 RAW Lab I 的整合方案，不新增 `develop.engine` id，只增加可選鍵。
- 這些是 metadata，不是量測值。色卡檢查顯示，純 metadata 路徑平均誤差 7.96 ΔE00。

## 6. 尚未決定（等 holdout）

各路徑是否 GO、單張未成對時的最低參考數 N、預設保護值。見 Go/No-Go 報告。
