# RAW Engine 2.2

在「RAW 顯影與底片轉正」可選 Legacy 或 RAW Engine 2.2 · FP32，並預覽兩個版本。既有的 LibRaw 原生對照路徑提供 Bayer AHD 與 X-Trans Markesteijn。LMMSE 選項依封裝的 LibRaw 編譯旗標顯示。

| 項目 | 2.2 變更 |
| --- | --- |
| X-Trans 預覽 | 採用全尺寸顯影的原生感光元件座標及分條運算，再以面積取樣縮成預覽。預覽使用較小的線性 RGB 暫存，不需配置完整的原生 RGB 影格。 |
| X-Trans 去馬賽克 | 用兩側已量測的綠色取樣估計欠缺的分量。方向明確時採邊緣導向，兩軸細節方向接近時混合原本的等向插值，減少方向誤判造成的假色。 |
| 取樣及電平 | 辨識實際 CFA 形狀、相位及色彩位置。缺少有效通道白電平時使用解碼器的全域白電平。 |
| RAW 高光 | 部分通道截斷時，以局部一致的未截斷通道比例估算。取樣已在全通道截斷的區域保持其原有顯影值。遮罩分別顯示原始截斷與估算。 |

## 驗證方式

以 v2.1 `27e3073d276f197d27872d58af31ea7785e6a54b` 與 RAW 模組提交 `f6f5bc9` 比較。使用同一張照片的相同參數，FP32 自動、As Shot、陰影與降噪 0、高光估算 80%。預覽長邊 1320 px。環境為共享 Linux x86-64 CPU，rawpy 0.28.0、LibRaw 0.22.2、OpenCV 4.13.0，OpenMP 1 執行緒、OpenCV 2 執行緒。時間為單次牆鐘量測。

PSNR 與 MAE 比對各版本原尺寸輸出經面積縮小後的預覽差異。色彩準確度需配對色卡及受控光源量測。X-T5 測試檔是 ISO 125 且無白電平截斷的照片。高光估算兼測了未截斷的參考通道、全通道截斷及交界處互相衝突的顏色比例。

| 實際 RAW | 原尺寸 | 預覽一致性 PSNR，v2.1 → v2.2 | FP32 預覽秒數，v2.1 → v2.2 | FP32 全尺寸秒數，v2.1 → v2.2 |
| --- | --- | --- | --- | --- |
| Fujifilm X-T5 RAF | 7752 × 5178 | 25.720 → 48.681 dB | 2.49 → 5.67 | 12.31 → 10.04 |
| Sony a7R V 無損大型 ARW | 9566 × 6374 | 28.482 → 28.482 dB | 1.74 → 1.82 | 20.99 → 20.31 |
| Canon 70D CR2 | 5496 × 3670 | 31.208 → 31.208 dB | 0.84 → 0.72 | 6.54 → 5.57 |

X-T5 預覽平均絕對像素誤差由 1678.404 降至 69.127（16-bit 整數階）。第一次 FP32 預覽會執行原生取樣的去馬賽克，耗時較長。三張照片各自以 Legacy 和 FP32 完成原尺寸顯影與匯出。Legacy 在兩版的原尺寸像素 SHA-256 一致。六組 TIFF 讀回像素逐值相同，顯影 Linear DNG 的 16-bit 最大差值均為 6。實測 Sony 有輕微部分截斷取樣，估計遮罩 17 點。Canon 診斷遮罩的估算點由 2 降到 1。高光測試的點數來自診斷縮圖。

額外的 LibRaw 對照路徑也完成三張原尺寸顯影。X-T5 Markesteijn、a7R V AHD、70D AHD 的預覽一致性分別為 48.223、44.356、45.326 dB。這些值各自與該路徑的全尺寸結果比較。含六次匯出的 2.2 測程程序峰值 RSS 為 3.74 GiB。這與只顯影的 v2.1 測程工作量不同，原始紀錄保留各自的記憶體欄位。

原始紀錄為 [2.1](../../benchmarks/results/raw22-baseline.json)、[2.2](../../benchmarks/results/raw22-candidate.json) 及 [LibRaw 對照](../../benchmarks/results/raw22-libraw.json)。另外跑了五項新增 RAW 回歸及四項既有 RAW 回歸。關於 X-Trans 的合成測試具有已知取樣，其結果驗證測得通道保持不變、方向明顯的紋理假色減少，以及所測高頻斜紋沒有明顯增加假色。

使用 [測量程式](../../benchmarks/raw22.py) 可產生 JSON 報告。先將 `PYTHONPATH` 設為欲驗證的工作樹，並將結果寫入新檔。

```sh
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=2 PYTHONPATH=. python benchmarks/raw22.py \
  --revision 2.2 --raw /path/to/X-T5.RAF /path/to/a7R-V.ARW /path/to/70D.CR2 \
  --report /path/to/raw22-results.json --legacy --verify-export
```

測試執行前後皆核對原始檔 SHA-256。FP32 走同一原尺寸顯影路徑輸出 TIFF 與顯影後 Linear DNG。保留相機感光元件資料的 DNG 有自己的匯出選項和驗證規格。

## 額外的真實格式樣本

另用 13 張 [raw.pixls.us](https://raw.pixls.us/) CC0 及三張 [rawpy](https://github.com/letmaik/rawpy/tree/main/test) 上游測試檔，從程式正常匯入流程實際產生長邊不超過 512 px 的 16-bit 預覽。結果限於 Linux 測試執行環境和各筆檔案的實際模式。 [樣本來源、雜湊、模式與輸出](../../benchmarks/results/raw22-compatibility.json)

| 路徑 | 符合的實測樣本 |
| --- | --- |
| Legacy 及 FP32 Bayer 預覽 | Canon R6 1.6× 裁切 C-RAW（CR3）、D30 CRW、Nikon D3S NEF、P1000 NRW、Panasonic LX7 RW2、Olympus E-10 ORF、Pentax K10D PEF、Leica D-LUX 5 RWL、Phase One P40+ IIQ、Sony DSC-R1 SR2、Hasselblad H3D 3FR、H5D-40 FFF |
| 保留 Legacy 預覽 | Sony DSC-F828 SRF 採 RGBE CFA，Sigma SD9 X3F 採 Foveon，Kodak DC50 KDC 缺少 FP32 可用色彩矩陣 |
| 解包失敗 | GoPro HERO7 GPR 的實測檔案無法由現有 LibRaw 解包。整合版重測 Legacy 和 FP32 皆正確呈現 LibRawFileUnsupportedError。待驗證支援其編碼的解包器。 |

上述額外的格式驗證包含一張 ISO 3200 的 Nikon NEF。其用途為匯入及預覽測試。受控降噪畫質與大規模多 ISO 驗證仍待完成。

## 研究和適用範圍

| 研究方向 | 整合狀態 |
| --- | --- |
| LibRaw 與 RAW 容器 | 保留解包及 Legacy。RAF、ARW、NEF、CR2、X3F 等容器不等同於 CFA。小尺寸 Sony ARW、Canon sRAW／mRAW 可能是多通道資料，Sigma Foveon 是分層感光元件。現有 Sony 及 Canon 畫面檔案的尺寸和照片內原始取樣會影響顯影路徑。[LibRaw](https://www.libraw.org/docs/API-datastruct.html) |
| AMaZE、RCD、AHD、LMMSE、Markesteijn | 各有對應 CFA、編譯依賴及測試條件。現有 LibRaw 對照可運行 AHD／Markesteijn。Linux 測試執行環境的兩個 GPL demosaic pack 皆關閉。AMaZE、RCD 及 LMMSE 的品質對照與重新散布的確認待完成。[RawPedia](https://github.com/RawTherapee/RawPedia/blob/master/content/Demosaicing/index.md) · [LibRaw 旗標](https://www.libraw.org/docs/API-datastruct.html) |
| DemosaicNet、Samsung Unified Demosaicing | 需核對相機排列、模型輸入、不同權重授權與跨平台推論。列為後續實驗。 [DemosaicNet](https://github.com/mgharbi/demosaicnet_caffe) · [Samsung Unified Demosaicing](https://github.com/SamsungLabs/unified-demosaicing) |
| RawHDR、SID、ELD、RPG-VST | 作為單張 RAW 的高光估計與 RAW 降噪研究對照。本輪使用局部比例及截斷遮罩。高 ISO 的 shot／read noise、配對曝光真值、RAW-domain AI 降噪及 HDR 顯影仍須量測與驗證。[RawHDR](https://openaccess.thecvf.com/content/ICCV2023/html/Zou_RawHDR_High_Dynamic_Range_Image_Reconstruction_from_a_Single_Raw_ICCV_2023_paper.html) · [SID](https://github.com/cchen156/Learning-to-See-in-the-Dark) · [ELD](https://github.com/Vandermode/ELD) · [RPG-VST](https://arxiv.org/abs/2607.24291) |
| DNG／DCP／ICC | 既有矩陣、色彩配置及 DNG 資料類型仍沿用。建立專屬描述檔需要色卡、雙光源和輸出設備取樣。 [Adobe DNG](https://helpx.adobe.com/camera-raw/desktop/dng-and-file-formats/digital-negative.html) · [ICC 規格](https://www.color.org/specification/ICC.1-2022-05.pdf) |

追蹤中的驗證包含實體 Apple M4／RTX 3080、同一批原始檔於 Lightroom／Capture One 的影像比對、相機受控色彩量測、高 ISO 與多曝光資料，以及特殊 RAF Super CCD／EXR、Apple ProRAW 和多幀 Pixel Shift。
