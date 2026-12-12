# RAW Engine 研究與模型選擇

以 2026 年 12 月 11 日留存的 RAW Engine 研究摘要、原始碼稽核及上游文檔為依據。相機的容器／壓縮解碼、CFA／多層／多曝光取樣、白平衡和 ISP 是分開的能力。介面能匯入副檔名仍須以原始取樣與測試檔確認。

| 領域 | 來源與取捨 |
| --- | --- |
| RAW 解包與取樣 | 讀過 rawpy 對 LibRaw 的公開 API、影像尺寸、黑白電平、色彩矩陣和編譯旗標。保留 LibRaw 和 DNGLab，從感光元件資料分流。Sony a7R V、Fujifilm X‑T5、Canon 70D 做首輪驗證。下一輪增加 Nikon NEF/NRW、Canon CRW/CR3 C‑RAW、Panasonic RW2、Olympus ORF、Pentax PEF、Hasselblad 3FR/FFF、Phase One IIQ、Sigma X3F、多光譜與手機 RAW。 [LibRaw API](https://www.libraw.org/docs/API-datastruct.html) · [DNGLab](https://github.com/dnglab/dnglab) |
| 去馬賽克 | 首輪保留自有 FP32 Bayer 邊緣導向和線性、較大 CFA 的色差插值及 LibRaw AHD/Markesteijn 對照。不同圖案與質感比較時分開觀察假色、噪聲和亮度。AMaZE、RCD、LMMSE 尚未隨獨立引擎發布。DemosaicNet 的 Caffe 實作可用於 Bayer 與 X‑Trans 研究；實際移植需測固定與可變解析度權重、噪聲型態和操作符。Samsung Unified Demosaicing 的 Single／Quad／Nona 可比對試驗設計，其專案授權有非商業限制。 [RawPedia](https://rawpedia.rawtherapee.com/Demosaicing) · [DemosaicNet](https://github.com/mgharbi/demosaicnet_caffe) · [Samsung](https://github.com/SamsungLabs/unified-demosaicing) |
| 高光／噪聲 | RawHDR 以成對 RAW-to-HDR 訓練，可作研究比較。SID、ELD 適合不同曝光時間／ISO 的低照度照，VST 和 RPG‑VST 需先按相機估計 shot/read noise 並驗證置信度。12 月新出現的 VISTA 也需要對拍及模型權重權利檢查。本版用實際 CFA 飽和和鄰近色彩關係估算，保留全通道截斷區。 [RawHDR](https://github.com/yunhao-zou/RawHDR) · [SID](https://github.com/cchen156/Learning-to-See-in-the-Dark) · [ELD](https://github.com/Vandermode/ELD) · [RPG‑VST](https://arxiv.org/abs/2607.24291) · [VISTA](https://arxiv.org/abs/2612.16073) |
| 背景／髮絲 | 沿用已驗證的 LaMa 並調整遮罩、區塊融合、色差及噪聲補償。輪廓精修與填補是兩段。MAT、ZITS、PowerPaint、RORem 仍需同圖接縫及用權重的完整授權驗證。ViTMatte 要求 trimap，BiRefNet 可提供細節前景，兩者需測白色假髮、髮飾遮擋和亮源。 [LaMa](https://github.com/advimman/lama) · [MAT](https://github.com/shi-labs/Mat) · [ZITS](https://github.com/DQiaole/ZITS_inpainting) · [PowerPaint](https://github.com/open-mmlab/PowerPaint) · [BiRefNet](https://github.com/ZhengPeng7/BiRefNet) · [ViTMatte](https://github.com/hustvl/ViTMatte) |
| 遮罩與姿態 | 有效整合 Depth Anything V2 Small。SAM 2／3 系列須確認分割使用方式與授權。RTMPose 和現有 MediaPipe／OpenCV 都要用遮擋、側面及多人做比較。InsightFace 等專案程式授權與模型權重條款分開看。 [Depth Anything](https://github.com/DepthAnything/Depth-Anything-V2) · [SAM 2](https://github.com/facebookresearch/sam2) · [SAM 3](https://github.com/facebookresearch/sam3) · [MMPose](https://github.com/open-mmlab/mmpose) · [InsightFace](https://github.com/deepinsight/insightface) |
| 影像恢復 | FFDNet 已能跑本機，維持輸入影像與 RAW 預處理的分工。將 NAFNet、Restormer、SwinIR、Real‑ESRGAN 列為降噪、模糊或超解析對照，逐一選權重並安排失真及生成細節評測。 [NAFNet](https://github.com/megvii-research/NAFNet) · [Restormer](https://github.com/swz30/Restormer) · [SwinIR](https://github.com/JingyunLiang/SwinIR) · [Real‑ESRGAN](https://github.com/xinntao/Real-ESRGAN) |
| 色彩及流程 | 先完成顯影基準、適應和色域，之後量測雙光源色卡、轉 DCP/ICC，並做帶編輯資料的 Adobe 互通。參考追色只分析 RGB 色度與共同亮度帶。底片負片先在密度域建立基礎轉正，再與實際色卡和掃描配對。 [Adobe DNG](https://helpx.adobe.com/camera-raw/desktop/dng-and-file-formats/digital-negative.html) · [ICC](https://www.color.org/specification/ICC.1-2022-05.pdf) |

目前研究資料包括公開原始資料、摘要與版本連結。具體測試集合、可執行檢查及發行版本狀態另見 `TEST_REPORT.md` 和 `FEATURE_STATUS.md`。
