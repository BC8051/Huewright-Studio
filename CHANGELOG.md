## 2.5 (in development)

- The app is now called **Huewright** (formerly ToneRelay). Existing edits, settings, models and presets carry over automatically.
- New app icon: one photo, grey on the left and graded on the right.
- Versions up to 2.4.0 will not be notified of this update; download it manually once.

## 2.4.0 · Build 20410

- Added Creative Rays (seven light modes, up to four lights, per-light colour temperature and colour wheel), optional AI colour matching (off by default) and the Lens Blur native CPU core with foreground/background blur and in/out-of-focus transition controls.
- Lens Blur is experimental in this release. It is not at Lightroom quality; hair and body edges can be blurred by mistake. Check edges at 100% before exporting.
- Collapsible folder, edit and filmstrip panels; Lightroom-style Develop panel order; much faster thumbnails for camera HEIF files.
- Portrait V2 (research) is opt-in: its tab is greyed until the user reads the research models' terms and agrees; only then are the models (about 216 MB, not in the installer) downloaded. Some of these models are limited to non-commercial research or evaluation (SegFormer-B2 clothes under the NVIDIA SegFormer licence); a later release will switch to clearly licensed models.
- Same content as 2.4.0-beta.3 (Build 20402); only the version identity changed.

## 2.3.3 · Build 20303

- Fixed FP32 RAW previews of 2×2 Bayer cameras (for example Sony and Canon). Red and blue were shifted about a quarter preview pixel, so previews looked soft and blocky next to the full-size result. Full-size development, exports, Legacy, Native CPU and X-Trans are unchanged.
- At fit-to-screen sizes the FP32 Bayer preview no longer changes visibly with the RAW noise slider; full-size development still applies it. The earlier preview exaggerated that effect.

## 2.3.2 · Build 20302

- Added optional RAW Lab Native C++ CPU development alongside the unchanged Legacy and FP32 choices. Existing defaults remain unchanged.
- A closed object-removal brush stroke now fills the enclosed area. This release removes lighting and volumetric-ray authoring while preserving previously saved edits. Glow, optical diffusion, Lens Blur, and the existing RAW engines remain.

## 2.3.1 · Build 20301
- Added four offline procedural volume-light presets, controllable shaft geometry, manual foreground protection and model-free canvas lights. Saved 2.3 lighting remains reproducible.
- Fixed LaMa tile overlap, transient inference recovery and repair confirmation. Failed or canceled repairs preserve the selection.
- Updated release discovery for verified four-file releases. 2.3 users must upgrade manually once.

## 2.3.0 RC 1 · Build 20300

- Added draggable light controls and a dedicated Tyndall tab.
- Added AI Removal & Repair, experimental people removal and optional MODNet alpha matting.
- Added GitHub update notifications, trilingual tool search, resizable side panels and Focus view.

## 2.2.0 RC 1 · Build 20200

- Native-grid X-Trans previews and stricter CFA and partial-highlight handling.
- Robust multi-reference scene matching and bounded monotone tone fits.
- Multi-light effects, depth-occluded shafts and optical diffusion.
- BiRefNet Lite, four Model Library profiles and AI mask combinations.
- Local portrait Dodge and Burn, photo ratings and tags, export sharpening and encoding options.
- Updated the bundled HEIF decoder to Pillow-HEIF 1.9.0 and added packaged 10- and 12-bit import checks.
- Native re-extracted ZIP tests and one-click physical hardware validation tools. Hardware acceptance is pending.

[繁體中文](CHANGELOG.zh-TW.md) · [简体中文](CHANGELOG.zh-CN.md)


## 2.1.0 · Build 20100

- Added an in-app Model Library with embedded and installed models, version switching, verified install, and rollback.
- Added Depth Anything V2–based point lighting to Light Studio. The edit can be saved and reversed, and is applied to previews and rendered exports.
- Added full offline release packaging for Apple Silicon, Intel Mac, and Windows x64. The full package selects Depth Anything V2 Small FP32 and LaMa FP32. Compact alternatives are included.

## Build 20009 — Native preview stability

- 防護 RAW/HIF 解碼與全尺寸預覽的緩衝區生命週期，跨解碼器與 GUI 之前取得 NumPy 所有的連續 RGB16。
- 100% 比較預覽的可視裁切改於 Qt 下一輪事件準備；paintEvent 只繪製已分離的 QImage，暫未準備時沿用一般預覽。
- 波形、RGB Parade、向量示波器改預先產生獨立 Qt 影像，不在視窗重繪時反覆建立 NumPy RGBA 圖。
- 增加本機 Python faulthandler 日誌；不自動上傳。
- 依 macOS EXC_BAD_ACCESS / NumPy array assignment / QWidget paintEvent 堆疊進行防護；未在目標 macOS 或 Windows 實機重現或驗證根因。
- 保留 Build 20008 累積更新、HIF、RAW Kelvin、即時拖曳和 As Shot 比較。

# ToneRelay 2.0.0-beta.1

基準為 1.8.1 身分已核對的桌面發行包。

- 新增逐張可選的 FP32 RAW 顯影。Bayer 與 X‑Trans 分流，保留 Bayer 邊緣導向、線性插值和 LibRaw AHD／Markesteijn 對照。高光遮罩標示部分截斷、全通道截斷和局部估算。
- 新增彩色／黑白負片密度轉正、片基點取樣、曝光及密度對比。可複製、批次套用、還原或匯出。
- 加入本機模型中心、SHA‑256 校驗、續傳、匯入和回滾。Depth Anything V2 Small 有 FP32 和 Q4 版本。近景、遠景與亮度遮罩可用於局部調色。
- 去雜毛新增範圍、髮型保護、背景融合、顆粒及保護筆刷。AI 去污點依遮罩採用局部插值或 LaMa，較大區域額外融合原尺寸區塊。
- 人像新增可獨立調整的黑眼圈與眼袋修飾。取樣同側鄰近皮膚，限制修飾於眼下皮膚。
- 參考追色支援一至八張照片的權重和跨場景共通色統計。原有單張和 LUT 追色方式照常運作。
- 增加工作區塊進度、階段剩餘時間估計、預覽取消及重試。保留編輯目錄、快捷鍵和各格式輸出。

各模組仍待完成的功能與測試條件記錄於 `docs/FEATURE_STATUS.md` 和 `docs/KNOWN_ISSUES.md`。

## Build 20006 — RAW 白平衡相容性修正

- 修正 RawPy `user_wb` 型別錯誤：Kelvin 係數統一使用四個 Python float 的 list，Legacy 與 FP32 LibRaw 呼叫邊界均明確轉型。
- 保留 Build 20005 全部累積功能，包括 HIF、As Shot 與 RAW Kelvin。
- 30 項嚴格型別模擬呼叫與 5 項色溫係數檢查通過；未使用 macOS 實機或真實 RAW 驗證。

## Build 20007 — RAW 色溫即時預覽（不清空畫布）

- 色溫拖曳改用既有的背景快速預覽工作執行緒，以最多 520 像素長邊的暫存 RGB 進行 Bradford 色適應近似。
- 鬆開滑桿後才以原有 RAW 顯影演算法精確解碼並完整渲染預覽；完成後一次替換，不再走切換照片的清屏流程。
- 保留縮放、平移、編輯記錄、既有局部修飾與匯出演算法。過期工作不會覆蓋較新的設定；失敗時保留畫面並報錯。
- 非 RAW 色溫調整及其他顯影參數的切換沿用舊流程。負片轉正模式不使用 RGB 色適應近似。
- 拖曳時的近似色彩、解析度與鬆手後的精確顯影可能不同。尚未驗證 macOS 實機的幀率與實拍 RAW。

## Build 20008 — RAW 白平衡原圖／效果圖比較修正

- 原圖預覽以相機 As Shot 白平衡獨立建立及快取；色溫拖曳與精確顯影只更新效果圖。
- 重開已儲存 Kelvin 編輯的 RAW 時獨立解碼原圖；原尺寸比較同樣區分原圖及效果圖。
- 保留原圖快取、縮放與分割線位置；過期原尺寸渲染不可發布。
- 比較基準只重設 RAW Kelvin，其他顯影設定（例如顯影引擎或負片模式）沿用既有行為。
- 通過 14 項使用實際修改函式的模擬流程測試；尚未在 macOS 實機及真實 RAW 驗證。

## 2.0.0-beta.2 · Build 20010

**繁體中文**。在 App 切換三語。新增光影工作室多尺度輝光、LaMa FP32 選用權重、單張與批次匯出浮水印及線性光縮圖。沿用 Build 20009 的 RAW 白平衡、原圖緩衝區與記憶體防護。

**简体中文**。应用内支持三种语言。增加多尺度辉光、可选 LaMa FP32 权重、单张与批量水印及线性光缩小。保留 Build 20009 的 RAW 白平衡、原图缓冲区和内存防护修正。

**English.** Added live language selection, multi-scale bloom, optional LaMa FP32, export watermarks, and linear-light output reduction. Kept the Build 20009 white-balance, original buffer, and memory-handling changes.
