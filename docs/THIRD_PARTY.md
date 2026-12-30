# 第三方程式、模型與資料

舊版完整明細及相關授權保留在 `第三方來源.txt` 和 `tone_relay/assets`。套件內各 Python 元件的授權檔由 1.8.1 執行環境一併保留。精確版本與執行環境 SHA‑256 見 `scripts/runtime-lock.json`，新模型權重與來源版號見 `tone_relay/model_store.py`。

| 元件 | 程式與權重 | 發布方式 |
| --- | --- | --- |
| LibRaw、rawpy | LibRaw LGPL‑2.1／CDDL‑1.0，rawpy MIT。發行包沿用原有 LibRaw 解碼編譯選項。 | 隨平台執行環境。 [LibRaw](https://github.com/LibRaw/LibRaw) · [rawpy](https://github.com/letmaik/rawpy) |
| LibRaw 開發版 `a8f6488f` | LGPL‑2.1／CDDL‑1.0，未修改。只用來解開 Sony Compressed HQ 和 Nikon HE／HE*（3.0.1）。 | 獨立命令列程式 `tone_relay/native/raw_unpack`，授權文字在旁邊的 `raw_unpack-licenses`，由 `scripts/build_raw_unpack.py` 從[固定提交](https://github.com/LibRaw/LibRaw/tree/a8f6488f4403ea3bd8d7ec6b16e904b2e82b89b3)建置。 |
| Qt、PySide6、DNGLab | Qt for Python 的 LGPL 選項與同版 DLL／動態函式庫。DNGLab 為獨立命令列程式，對應授權與源碼置於資源目錄。 | 授權文件及相應源碼另見既有說明。 [Qt](https://www.qt.io/qt-licensing/) · [DNGLab](https://github.com/dnglab/dnglab) |
| ONNX Runtime、OpenCV、wgpu | ONNX Runtime MIT，OpenCV 4.x Apache‑2.0，wgpu-py BSD‑2-Clause。各自上游及隨附原生依賴項目見 dist-info。 | 平台鎖定，CUDA 需使用相容的 ONNX Runtime GPU 套件。 [ONNX Runtime](https://github.com/microsoft/onnxruntime) · [OpenCV](https://github.com/opencv/opencv) · [wgpu-py](https://github.com/pygfx/wgpu-py) |
| Depth Anything V2 Small | 作者對 Small 權重授權 Apache‑2.0。標準 FP32 和 Q4 是 ONNX Community 同版匯出，模型卡也標示 Apache‑2.0。 | 由模型中心按需安裝。圖形與外部張量分別以 SHA‑256 核對。 [作者](https://github.com/DepthAnything/Depth-Anything-V2#license) · [匯出權重](https://huggingface.co/onnx-community/depth-anything-v2-small-ONNX/tree/c3b67641fd837b2368757101311e5d21e511441e) |
| LaMa、FFDNet、U²‑Net‑P、MediaPipe | 沿用原版本檔。LaMa 採 Carve ONNX 來源，FFDNet 採 DeepInverse 權重，U²‑Net‑P 採 rembg 匯出。各檔案已附授權與來源版號。 | 內附。U²‑Net‑P 亦可由模型中心下載同一雜湊版本。 [LaMa](https://github.com/advimman/lama) · [U²‑Net](https://github.com/xuebinqin/U-2-Net) · [FFDNet](https://huggingface.co/deepinv/FFDNet) |
| Lensfun 鏡頭資料庫 `87f8212` | 資料採 CC BY‑SA 3.0（3.2）。只用 `data/db`，轉成 JSON，數值沒有改，轉檔後以同樣的授權提供。沒有用 Lensfun 的程式庫。 | 內附 `tone_relay/assets/lensfun`，來源、版本、雜湊和授權全文在旁邊。 [Lensfun](https://github.com/lensfun/lensfun) · [轉檔程式](../scripts/build_lensfun_assets.py) |
| Spectral Film LUT／Emulsion Presets | 原版 MIT 授權資料表和轉譯後色表。 | 內附原授權。 [Spectral Film LUT](https://github.com/JanLohse/spectral_film_lut) · [Emulsion Presets](https://github.com/peva3/EmulsionPresets) |

評估過的 Samsung Unified Demosaicing 倉庫採 CC BY‑NC‑SA 4.0，本版未納入。Depth Anything V2 的 Base／Large／Giant 權重有非商業限制，本版模型清單只採 Small。SAM、MAT、PowerPaint 等候選項目仍須逐一核對取得方式、模型權重權利、上游基底和訓練資料條件。專利層面的逐國查核仍待完成。

測試原相機 RAW、公測人像和 RawTherapee 輸出只用於驗證，隨附示範素材維持既有 NASA 照片與其調色圖。本機模型中心只向固定來源取得模型。內建的照片編輯與推論路徑不需要網路。
