# P3 授權、模型與安全審查

延續 `research/color_match_p2/LICENSES_AND_MODELS.md`。本輪只新增實際有評估或查證的項目。查證日期：2026-12-16／17。

## 本輪評估：WCT2（clovaai/WCT2）

| 項目 | 內容 |
|---|---|
| 來源 | `https://github.com/clovaai/WCT2`，commit `05d17c02c6eb78a3e0afdbc1cf1d7549d4ad1543`（`git clone --depth 1`，隔離資料夾，不進本倉庫） |
| 授權 | `LICENSE.md`、`model.py`、`transfer.py`：MIT（Copyright 2019 NAVER Corp.） |
| **例外** | `utils/core.py`、`utils/io.py` 檔頭：源自 NVIDIA FastPhotoStyle `photo_wct.py`，**CC BY-NC-SA 4.0**（非商業）。P2 已將 FastPhotoStyle 列為不可用，本輪**不使用**這兩個檔案 |
| 權重 | 倉庫內 `model_checkpoints/*.pth`（舊版 pickle 格式）。本輪只用 `cat5`：encoder `ebd55e09…725b`、decoder `85086ea2…f151`（SHA-256） |
| 權重來源風險 | 編碼器是 VGG 衍生架構。倉庫未說明訓練資料與 VGG 初始權重的授權；**產品使用前需另做權重來源審查** |

### 安全處理（未繞過任何限制）

1. **不執行** `transfer.py` 的 `torch.load`（完整 pickle，可執行任意程式）。
2. 以 PyTorch 2.15 的 `torch.load(..., weights_only=True)` 受限反序列化讀取：只允許張量與基本型別，遇到其他物件就拒絕。兩個檔案都只含張量（30／32 個），轉存 safetensors：encoder `c477ba62…143d`、decoder `b268c878…6311`，逐張量比對相同。腳本 `wct2/convert_wct2.py`。
3. 推論在獨立 venv（只裝 torch、safetensors、numpy、pillow）以 `python -I` 執行，透過 stdin／stdout 收發 `.npy` 路徑。腳本 `wct2/worker.py`：
   - 只匯入審閱過的 `model.py`（只有 torch／numpy 匯入，無 exec、subprocess、網路）；
   - 固定的 Haar 小波濾波器由程式產生，與權重檔內的值比對相同後不覆寫；
   - 白化／上色轉換依 Li et al. 2017（Universal Style Transfer）公開的數學式**自行實作**，不使用 CC BY-NC-SA 的 `utils/core.py`；
   - 多參考版本：把各參考的特徵合併後計算上色統計。
4. 權重與第三方原始碼都不進本倉庫；倉庫只記錄 commit、雜湊與腳本。

### 結論

研究評估可行，結果見 README。產品整合：**不建議**（理由在 README 的結果；另有權重來源未審查與 `utils/` 非商業授權兩個阻礙）。

## 查證但未執行

| 候選 | 授權／狀態 | 未執行原因 |
|---|---|---|
| CAP-VSTNet（CVPR 2023） | 倉庫標示 MIT | 權重放在 Google Drive，不在本工作環境允許的網域；未取得就不評估 |
| Neural Preset（CVPR 2023） | CC BY-NC-SA 4.0 | 非商業授權 |
| FFCC（色彩恆常，Barron & Tsai 2017） | 未查到可用於本專案的現成授權與權重組合 | 需按相機訓練；本輪以 RAW 的 AsShotNeutral（量測值）取代估計 |
| compphoto Intrinsic、FastPhotoStyle、FC4、Deep White-Balance、color-matcher | 見 P2 清單 | 授權或專利限制，維持不執行 |

## 本輪使用的資料

| 資料 | 授權 | 用途 |
|---|---|---|
| X-T5、a7R V、70D RAW（raw.pixls.us） | CC0 | 真實照片參考池、RAW 色彩研究；依 `scripts/fetch_raw_qa.py` 的 SHA-256 取得 |
| COCO val2017 000000000872 | CC BY 2.0 | 真實目標 |
| v2.3.0 `demo_source.jpg`／`demo_reference.jpg` | NASA 公有領域（隨產品發布） | 真實目標 |
| scikit-image astronaut、coffee、chelsea、rocket | 公有領域／CC0（scikit-image 資料說明） | 真實目標與參考 |
| 合成光譜場景（P1 `synth.py`） | 本專案產生 | p3dev／p3blind |
