# 2.0.0-beta.1 功能追蹤

以 1.8.1 發行包為源碼基準。Qt 桌面、既有底片預設與 LUT、編輯資料、匯出器、姿態與人像工具由該版延續。本表列出各模組本次可以試用的部分及完整範圍中尚缺的功能。

| # | 模組 | 本版實作 | 待完成與原因 |
| --- | --- | --- | --- |
| 1 | RAW Engine 2.0 | LibRaw 解析，CFA 辨識，線性 FP32 Bayer／X‑Trans／Monochrome，Quad／Nona 路徑，Linear DNG 的 LibRaw 支路。Bayer 邊緣導向／線性及 AHD 對照，X‑Trans Markesteijn 對照。相機矩陣、白平衡、黑白電平、CFA 降噪、陰影、高光偏飽和診斷、A/B 與 Legacy。 | Quad／Nona、Monochrome 的實機 RAW 待補。RGBW、RYYB、Foveon 和 Pixel Shift 缺對應樣本與光譜／對位校驗，會保留可解碼的 Legacy 路徑。AMaZE、RCD、LMMSE 實裝及 DemosaicNet／聯合 AI 去馬賽克降噪待建立授權與相機噪聲資料。跨機身多 ISO 黑白電平資料庫未完。 |
| 2 | AI Background Restoration 2.0 | AI 去污點筆刷依遮罩選擇鄰域修補或 LaMa。較大區域以全局加原尺寸重疊區塊修補，做接縫色彩與少量顆粒補償。遇不到可用推論輸出時走鄰域修補。 | MAT、ZITS、PowerPaint、RORem 的權重與 CPU/GPU 對比待做。大型路人、電線、規律建物、複雜背景的專用自動辨識、替換、擴圖、散景自動估計及模型品質自動路由尚未齊備。 |
| 3 | AI Stray Hair Removal 2.0 | 使用既有 MediaPipe 人像分割及多尺度細髮判定，保護主要髮型、臉、衣物和背景亮點。逆光密集區以 LaMa 和局部接縫補償，加入範圍、髮型保護、融合、顆粒與保護筆刷。可用 AI 移除筆刷手動補上漏選。 | BiRefNet／ViTMatte 還在等可重現的權重、商業使用審查與同圖畫質測試。白假髮上較大透光重疊、全過曝與裙袖交界仍可能殘留。Retouch4me 對照需授權環境。 |
| 4 | AI Masking 2.0 | 增加 Depth Anything V2 Small 前景／背景相對深度及高光／陰影亮度遮罩。沿用主體、人像、背景、天空、膚質和現有點色、線性／放射遮罩，縮圖與疊圖照常顯示。 | SAM 2／3／3.1 的文字、點框互動及全物件分割待做。BiRefNet、ViTMatte、RTMPose、SCRFD、RetinaFace 等尚未替換現有模型。需遠景小人、背影、遮擋、多人、衣飾與物件類別覆蓋率資料。 |
| 5 | AI Portrait Retouch 2.0 | 增加獨立黑眼圈與眼袋修飾，依臉部角度取樣鄰近皮膚，避免眼睛區。保留現有保紋理磨皮、退紅、修痘、明暗、油光、手部、牙齒、眼睛、身形與手動筆刷。 | 眼鏡反射、衣物皺褶和棉絮需要專門資料與模型。自動 Dodge & Burn 網路、服裝細節及物理景深仍待驗證。 |
| 6 | AI Image Restoration | FFDNet RGB 降噪走本機 ONNX 並加入可用的 CUDA 探測；FP32 有 CFA 層傳統陰影降噪／部分高光重建。測過合成缺損、真實髮絲、染色邊界。 | NAFNet、Restormer、Real‑ESRGAN、SwinIR 尚未整合。真 RAW AI 降噪、失焦／動態去模糊、超解析、生成式過曝、去反射／光斑、色差、除灰塵刮痕、JPEG 瑕疵及摩爾紋專用路徑待做。 |
| 7 | Color Science 2.0 | 線性相機矩陣、相機預覽輔助基準色調與亮度保持的色域壓縮。跨場景可調最多八張參考權重。保留相機及作品既有描述檔選單、ICC 讀取、LUT／XMP／底片模擬。 | 指定三款相機的色彩績效先以真實 RAW 對照展開，雙光源 DCP、ColorChecker 光譜標定、自訂相機描述檔、區域配對權重、印刷軟打樣與 HDR 顯示輸出未完。 |
| 8 | Film Photography | 彩色／黑白負片密度轉正、可點片基、橘罩修正、曝光和對比，支援選取批次套用。既有模擬 LUT、Halation／Bloom 和顆粒控制可再套用。 | 真實負片校正資料、底片專屬輸入描述檔、邊界自動裁切、老化修復、刮痕自動偵測與 Negative Lab Pro 對照待補。 |
| 9 | Local AI Model Center | FP32／Q4 深度與 U²‑Net‑P，版本鎖定、續傳、暫停、手動匯入、SHA‑256、啟用、回滾、清除本機版本、釋放受管推論快取、推論計時及實際後端文字。 | 真實 GPU VRAM／RAM 查詢、完整模型沙箱與模型集合管理、高品質更多版本、依硬體自選模型及跨平台壓力測試未完。 |
| 10 | GPU／效能 | 保留 wgpu 的著色器 Metal／Direct3D12／Vulkan 色彩路徑。部分 ONNX 推論在相容 Provider 可嘗試 CUDA、Core ML、DirectML 並回退 CPU；預覽／全尺寸分流，FP32／顏色區塊，LaMa 重疊區塊。 | RTX 3080 與 Apple Silicon 的實機速度、GPU/CPU 輸出一致性、VRAM 壓力與 ANE 測試缺硬體。LaMa 仍在 CPU。貼圖快取、局部 ROI 更新、統一 VRAM 及 FP16 自選待做。 |
| 11 | 專業工作流 | 沿用批次、同步設定、資料夾格狀檢視、Undo/Redo、還原、目錄自動儲存、Adobe 互通、各格式匯出。新增 RAW 顯影／負片可同步。 | Tethering、評分／標籤及 AI 選片、跨程式外部編輯動作、快照／虛擬副本、HDR／全景／景深堆疊、鏡頭校正和完整 IPTC 管理待做。 |
| 12 | 介面與進度 | 保留原生 Qt。分割 A/B、RAW 高光疊圖、模型介面、預覽及全尺寸實際階段、區塊數、階段 ETA、取消與失敗重試。既有 100% 詳細預覽。 | Basic／Advanced／Professional 模式、共用 AI 任務中心與全工作 ETA 未完。硬體測試還需驗證連續操作延遲。 |
| 13 | 跨平台及行動 | 顯影、轉正、模型儲存、深度、修補和運算後端在 Qt 介面之外，原生 macOS／Windows 預備發行包。 | iOS／iPadOS 共用原生 ABI、記憶體政策、簽署、行動離線模型測試尚未完成。 |
| 14 | 品質驗收 | 使用相機 RAW、合成已知真值、公測相片、RawTherapee 參考圖、Qt 自動測試、同檔輸入雜湊及 TIFF／DNG 往返驗證。 | 商業軟體比較需對應軟體授權、硬體以及完整 RAW／光譜／測試圖組。詳見實測報告。 |
| 15 | 安全及穩定性 | 原圖讀取與輸出分開。保留目錄及 XMP 相容性。模型來源和 SHA‑256 鎖定、HTTPS、離線推論，既有及本輪第三方授權清單。 | 還需 macOS 公證、Windows 發布簽名、完整專利與供應鏈審查、各機型崩潰恢復壓力測試。 |
| 16 | 交付 | 原始碼、可解壓直接使用的桌面包、模型機制、建置腳本、依賴鎖、授權、CHANGELOG、驗收和回滾說明。 | 本版為首個可測的大版本增量。其他未結案的功能逐項見上表。 |
