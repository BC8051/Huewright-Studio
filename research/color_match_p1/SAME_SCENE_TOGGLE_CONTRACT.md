# 同場景追色研究開關｜產品介面合約草案

**狀態：草案，只有文件。** 本文件不授權修改 `tone_relay/` 產品程式，也不進 2.3.3。
**來源：** `research/color-matching-v3-p1`（P1 第二輪）。研究實作在 `research/color_match_p1/`（`match.py`、`pairing.py`、`engine.py`）。
**目的：** 讓之後的整合 PR 有明確的邊界。產品要接什麼、存什麼、失敗時怎麼退、如何復原、批次如何隔離，都先在這裡定好，再寫程式。

## 1. 範圍

| 包含 | 不包含 |
|---|---|
| 參考照與原圖是**同一張照片**（重裁、縮放、前次編輯、同一張的重調色）時，用逐像素配對擬合全域色表 | 跨場景追色（維持 Scene 2.2，不改） |
| 參考與原圖完全相同或只是未調色的裁切時，**不改色** | 自動判斷跨場景參考「未調色」（P1 第二輪錨點試做為 NO-GO） |
| 選用：同場景結果搭配既有的人物保護（P1 語意保護） | 新模型、GPU 路徑、Lightroom 匯入 |

預設**關閉**。開關位於「參考追色」面板，名稱暫定：繁中「同場景精準追色（研究）」、簡中「同场景精准追色（研究）」、英文「Same-scene precise match (research)」。

## 2. 輸入

| 輸入 | 定義 | 約束 |
|---|---|---|
| 原圖 | 編輯器目前的**不可變解碼結果**：`shot.photo.image`，encoded sRGB16，H×W×3 | 不得使用預覽、已追色或任何已渲染輸出。RAW 模式或負片設定改變時（`decoded_options` 改變），既有同場景結果視為失效 |
| 參考照 | 使用者選擇的檔案，以 `load_photo(path, 1600)` 解碼 | 記錄檔案 SHA-256 與解碼後像素 SHA-256；LUT 參考（`CubeLook`）不走本路徑 |
| 參考組 | 1–N 張，權重 ≥ 0 | 只要有任一張判為同場景，就只用同場景那些張，跨場景參考會被忽略並在證據中說明 |
| 設定 | 開關狀態、`pairing_rule`、`cube_size`（33 或 64）、保護模式與各區力度 | 都存入配方 |

分析尺寸固定：配準 96 px 粗篩、256 px 精配，配對擬合以原圖解析度、每 2 px 取樣。結果不得依螢幕預覽大小而變。

## 3. 判定流程與輸出

```
for each reference:
    register(original, reference, rule)          # ECC + 全畫面紋理 + 分區紋理一致（v2）
    if paired:
        cube_i = paired_cube(...); residual = verify_fit(...)
        if residual > RESIDUAL_MAX: -> cross-scene
        elif paired shift < IDENTITY_SHIFT: -> identity
        else: -> same-scene
    else: -> cross-scene
route = same-scene-paired | identity | cross-scene (Scene 2.2, unchanged)
```

| 判定 | 產品行為 |
|---|---|
| `identity` | 不改圖。提示「參考與原圖相同，沒有可追的風格」。不寫入色表 |
| `same-scene-paired` | 使用配對色表。提示判定、ECC、紋理、分區一致率、殘差 |
| `cross-scene-*` | 完全走既有 Scene 2.2 路徑（逐位元不變）。提示「不是同一張照片，已使用一般追色」 |

門檻（`TEXTURE_MIN_V2`、`TILES_MIN`、`RESIDUAL_MAX`、`IDENTITY_SHIFT` 等）是版本化常數，跟著 `route_version` 一起寫入配方。改門檻等於改版本，不得在既有版本下悄悄調整。

## 4. 配方 JSON

存在 `EditSettings` 的新欄位 `match_p1`（目前 `decode_state` 以 `data.get` 逐欄讀取，舊版會忽略未知欄位）。全域部分**同時**寫進既有的 `match.lut`，讓不認得 `match_p1` 的舊版仍能重現全域色彩。

```json
{
  "match": {"lut": {"name": "P1 same-scene", "table": [[33,33,33,3], "<f4", "<base64>"],
                    "low": [[3], "<f4", "..."], "high": [[3], "<f4", "..."]}},
  "tone": 100, "chroma": 100, "skin": 0, "match_mode": "scene", "fitted_mode": "scene",
  "match_p1": {
    "schema": "tonerelay.colormatch.p1/1",
    "route_version": "p1-route-2",
    "pairing_rule": "v2",
    "source_sha": "<SHA-256 of the immutable decoded original>",
    "decode": {"raw": "<RawOptions digest>", "negative": "<Negative digest>"},
    "references": [{"file_sha256": "...", "pixels_sha256": "...", "weight": 1.0,
                    "kind": "same-scene", "ecc": 0.995, "texture": 0.86,
                    "tiles_ok": 1.0, "paired_residual": 0.012}],
    "status": "same-scene-paired",
    "cube": {"size": 33, "sha256": "<of float32 bytes>", "storage": "match.lut"},
    "guard": null,
    "reasons": []
  }
}
```

- `guard` 為選用的保護設定：`mode`、`regions[{name, strength, tone_pass}]`、`refine{edge_radius, edge_eps, feather, grow, core}`、`strokes[]`（座標正規化）、`mask_provenance{model: sha256}`。空間保護**不得**寫入 `match.lut`。
- 色表只存一份實體資料（`match.lut`），`match_p1.cube.sha256` 用來核對兩者一致。不一致時視為損毀，退回 §5。
- `source_sha` 綁定原圖。原圖像素不同時（換檔、RAW 設定改變、負片設定改變）拒絕套用，並提示重新分析。
- 匯出 `.cube` 時只含全域部分，並在檔名或說明中註明「不含局部保護」。

## 5. 回退

所有回退都要**明示**：在追色面板顯示原因，並寫入 `match_p1.reasons`。不得靜默換路徑。

| 情況 | 行為 |
|---|---|
| 開關關閉 | 與現行版本逐位元相同 |
| 配準失敗、紋理或分區不一致、殘差過大 | 走 Scene 2.2，提示原因 |
| 判定 identity | 不改圖 |
| 讀取舊目錄（沒有 `match_p1`） | 照舊讀 `match`，行為不變 |
| 舊版讀新目錄 | 忽略 `match_p1`，以 `match.lut`＋tone=chroma=100、skin=0 重現全域色彩；局部保護不顯示 |
| `match_p1.cube.sha256` 與 `match.lut` 不一致，或 schema、route_version 不支援 | 保留 `match.lut`，停用同場景標記，提示「同場景記錄無法驗證，已改用一般色表」 |
| 保護模型缺檔或 SHA 不符 | 停用局部保護、保留全域色彩，提示缺少的模型 |
| 原圖 SHA 不符 | 拒絕套用此配方，提示重新分析；不嘗試套到新像素 |
| 分析例外或取消 | 不寫入任何設定，回到分析前狀態 |

## 6. Undo／Redo

- 一次「分析並追色」等於一個歷史項目（`PhotoChange.apply(shot, match=..., match_p1=..., tone=100, chroma=100, skin=0)`），標題為「同場景追色」或「參考追色」。
- 切換開關、改保護力度、改邊界設定、每一筆筆刷，各自是獨立歷史項目，只改配方，不改像素快取以外的任何東西。
- Undo／Redo 只還原配方狀態，渲染一律從不可變原圖重算。不得以上一輪輸出為來源再擬合，這是「第二次追色變負片」的可能機制，P1 已在研究中重現。
- 對同一張照片重複按「分析並追色」，若參考與設定沒變，結果必須逐位元相同（研究測試 `test_repeated_match_starts_from_original_and_never_inverts`、`reanalyse_identical`）。
- 進行中的分析若被新的編輯取代（`match_revision`、`reference_epoch` 改變），結果丟棄，沿用現有 `MatchRequest` 機制。

## 7. 批次與複製貼上的隔離

- 批次以**範本**運作：範本只含使用者設定（開關、模式、力度、邊界、`cube_size`、`pairing_rule`），不含色表、遮罩、筆刷、`source_sha` 或證據。
- 每張照片各自從自己的原圖重新配準、擬合、產生遮罩，配方綁定該張的 `source_sha`。研究實作為 `Recipe.for_image()` 加上逐張 `fit()`。
- 「貼上設定」與「套用上一張」同樣只帶範本；`strokes` 與遮罩來源不跨照片複製。
- 驗收要求：同一組照片以不同順序批次處理，每張輸出雜湊相同（研究 `batch_order_independent` 已通過）；批次前後原檔 SHA 不變。
- 批次中任一張回退或失敗，只影響該張，並在批次報告中列出原因。

## 8. 效能與執行

- 研究數據來自 Linux 2 vCPU：配準加配對擬合約 0.8–1.2 s（12–40 MP 原圖、1600 px 參考）；保護渲染 40 MP 約 22.7 s、峰值 2.7 GiB（遮罩與權重上限 12 MP 工作解析度、逐條轉換）。
- 分析必須在背景執行緒，可取消，並顯示進度。預覽可用縮小版，但存檔與匯出必須從全解析度原圖重新擬合。
- 實體 M4、Windows、RTX 3080 尚未量測。整合前要在實機補上數字，否則不得宣稱效能。

## 9. 整合前的驗收門檻

1. 開關關閉時，現行追色測試（`tests/test_color22.py`、`color22_smoke.py`）逐位元不變。
2. 合成封存組與獨立配對組（`pairval`）在凍結門檻下：
   - 同場景正例的配對率；
   - 困難反例（同服裝、連拍）的誤配率；
   - 未調色裁切的 identity 判定率。
   三者都要列出，並要有真實授權照片的補充結果。
3. 目錄回讀：新版存 → 舊版讀（全域色彩一致）；舊版存 → 新版讀（行為不變）。
4. Undo／Redo、重複分析、批次順序、原檔 SHA 的自動化測試。
5. 三語介面字串、錯誤與回退提示的截圖。
6. Mac、Windows 原生驗收（quality-gates Gate D）。

## 10. 待決事項

- 實拍「同服裝連拍」的誤配率：合成資料以外仍未知，需要使用者提供授權連拍組。
- 強烈褪色風格下紋理相關下降造成漏判：目前會安全退回 Scene 2.2，但使用者可能期待同場景結果。
- 是否允許使用者手動強制「視為同一張照片」：建議只在研究版提供，並在配方記錄 `forced=true`。
- `pairing_rule` v2 門檻仍屬研究值，產品化前要再以真實資料凍結一次。
