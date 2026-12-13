# 色彩科學 3.0 · 可執行契約

[原型](research/raw_color_v3/contract.py) 僅用於研究。所有運算輸入為有限 FP32 H×W×3，色域基底 sRGB、D65，絕對亮度未校正。來源必須明記，不可單靠 dtype 判斷。曝光在顯示轉換前執行。

| 階段 | 值域、操作與界線 |
|---|---|
| 解包與取樣 | 保留 CFA、有效裁切相位、方向與每通道的黑白電平來源。未驗證的線性化、壞點與鏡頭陰影表不可重複套用。2.2 既有黑位扣除後有零下限，讀出噪聲分析必須另留原始 DN。 |
| Scene-linear | 原生 FP32 經 WB、插值、局部高光估計及相機矩陣。允許負值及超過 1。飽和標記應在 WB 之前獨立建立。2.2 的 LibRaw 線性 16-bit 支路有量化與截斷，不能用來驗證此保真契約。 |
| Display-linear | 色調壓縮、色域映射後的 SDR [0,1]。原型以逐通道肩部函數測試邊界，可能偏色，不可用作產品外觀。正式版仍由 display_rgb 或 Legacy 顯影。 |
| Encoded sRGB | 經 sRGB 傳遞函數，顯示階段才轉 RGB16。對 JPEG/TIFF 的逆傳遞僅回到 display-linear，無法恢復場景曝光或已截斷的 RAW。追色使用 Oklab 與 Bradford 近似適應，CIEDE2000 使用 CIELAB，兩者不可混用。 |

## 校正實驗設計 · 尚無量測的相機設定檔

X-T5、ILCE-7RM5、EOS 70D 各在量測光譜功率分布的 A 與日光模擬光源拍攝同一有批次反射率資料的 ColorChecker、灰階與材質樣本。固定鏡頭、光圈、幾何與增益。每組含暗場、均勻平場、正常曝光及包圍曝光。重複取樣、遮蔽眩光、排除飽和及暗部低訊噪比色塊，保留 DN。以中灰正規化，記錄白點與色偏角，將色塊反射率、照明與 CIE 標準觀察者積分成 XYZ。按實拍批次和色塊拆分訓練／盲測。保留第三種光源作外部驗證。

分別記錄 DNG ColorMatrix 的 XYZ 到相機方向及 ForwardMatrix 的白平衡相機至 D50 XYZ 方向，不能直接互為反矩陣。比較雙光源插值、Bradford/CAT16、ICC PCS D50 與基準。以同一白點計算 ΔE00 中位、P95、最差色塊、膚色及中性軸偏移。ACEScg、ProPhoto 與 CAM16 須另立白點及觀看條件。Lightroom、Capture One、RawTherapee、darktable 和 ToneRelay 的預設外觀另列，偏好另做盲評。

光譜實驗須實測感光元件響應或使用授權資料。以多個反射率在同一光源下產生相同三通道積分作反例，換光源或相機再比較。RGB 逆推光譜依賴先驗，禁止當成量測。參考 [NTIRE 2022](https://openaccess.thecvf.com/content/CVPR2022W/NTIRE/papers/Arad_NTIRE_2022_Spectral_Recovery_Challenge_and_Data_Set_CVPRW_2022_paper.pdf) 的資料設計。未下載其資料或假定可再散布。既有 [DNG、ICC、色彩適應與使用限制](docs/studio/COLOR-2.2.md) 仍適用。
