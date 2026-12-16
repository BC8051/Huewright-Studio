# P4 資料與授權清單

查證日期 2026-12-17。研究用資料不進 Git；Git 只記錄來源、雜湊、切分與授權。

## 1. MIT-Adobe FiveK（真實攝影、調色前後成對、同一修圖師多場景）

| 項目 | 內容 |
|---|---|
| 官方來源 | `https://data.csail.mit.edu/graphics/fivek/`：本工作環境的網路設定拒絕連線（HTTP 403），未取得官方原檔 |
| 實際來源 | HuggingFace 鏡像 `logasja/mit-adobe-fivek`（無損 WebP 轉檔），只取 validation 分片，專家 A、C、E |
| 授權 | 每張照片標記 `Adobe`（LicenseAdobe.txt）或 `AdobeMIT`（LicenseAdobeMIT.txt），兩者都允許研究使用。每張的標記記在 `manifest_fivek.json` |
| 本專案用途 | 只做研究評估。不重新散布影像，不放進產品，不用於訓練出貨模型 |
| 「原圖」 | 鏡像對 DNG 的顯影（未套 EXIF 方向、全感光區、無 ICC，視為 sRGB）。**不是場景線性 RAW**，所以 FiveK 只用於顯示參照的研究 |
| 專家版 | Lightroom 匯出，ProPhoto RGB（內嵌 ICC），以相對色度意圖轉成 sRGB。超出 sRGB 的顏色會被裁切 |
| 處理 | 試四種方向後置中裁切，再以相位相關求平移；驗收門檻為邊緣相關 ≥ 0.6。長邊 512 px，8-bit PNG |
| 已知限制 | 8-bit WebP 來源；ProPhoto → sRGB 裁切；原圖顯影方式由鏡像上傳者決定，未公開；修圖師會逐張調整（不是固定 LUT） |

## 2. raw.pixls.us CC0 RAW（多相機、真實 RAW metadata）

16 個檔案，清單與 SHA-256 來自 `RAW_COMPATIBILITY_MATRIX.json`，全部標示 CC0-1.0，下載後逐一驗證雜湊。機型：

- Canon EOS R6、EOS D30、EOS 70D
- Nikon COOLPIX P1000
- Panasonic DMC-LX7
- Olympus E-10
- Pentax K10D
- Leica D-LUX 5
- Phase One P40+
- GoPro HERO7 Black
- Sony DSC-R1、DSC-F828、ILCE-7RM5
- Hasselblad H3D、H5D-40
- Fujifilm X-T5

用途：
- 已知的場景參照風格套在不同場景、不同相機上（真值已知）；
- RAW-aware 研究：相機矩陣、AsShotNeutral、場景線性。

## 3. 沿用（不重新調參）

P3 的 p3dev、p3blind、p3real 與 P1／P2 的 holdout 全部封存，本輪不再使用。

## 4. 沒有的資料

- **色卡**：沒有合法、帶 RAW 的色卡拍攝，所以不做色卡校正，也不做光譜模型。
- **真實攝影盲評**：需要人類評審。本輪只提供 HTML 盲評頁，評分由使用者或其評審填寫。
- **使用者自己的同一攝影師作品**：尚未提供。FiveK 的修圖師是代理資料。
