# Huewright Studio 模型庫

**繁體中文** · [简体中文](MODELS.zh-CN.md) · [English](MODELS.en.md)

## ToneRelay Studio 2.3 RC 1 · Build 20300

2.3 RC 內附原有 14 款模型，新增可搜尋用途、授權與版本。試用 MODNet 時，在模型庫選擇「人像透明度遮罩」，下載或匯入後開啟「AI 移除與修復 → 去背」，切換為 MODNet 並選取背景。它使用本機 CPU，原有背景遮罩仍可使用。

[MODNet · SHA-256](../../MODEL_REGISTRY.json)

## 品質配置

Lite、Balanced、Professional 與 Maximum Quality 可切換。2.8 起除了 Lite（U²-Net-P）以外都使用 BiRefNet Lite 選取主體與背景，依可用記憶體保留相容的備用模型。可手動切換並查看最近一次測試與實際推論後端。

從 [GitHub Releases](https://github.com/BC8051/Huewright-Studio/releases/tag/v2.2.0-rc.1) 下載適合平台的完整 ZIP。解壓後啟動程式，在主畫面右上角點「模型庫」。完整包預載 14 個模型版本，列出用途、來源、授權及使用狀態。內附及已安裝的模型可離線推論。

## 切換或新增模型

1. 在「模型庫」選一列，例如 Depth Anything V2 Small FP32。
2. 若該版本尚未安裝，點「下載／續傳」。手動安裝時，從[模型清單](../../MODEL_REGISTRY.json)的固定來源下載該版本所有檔案，再點「從資料夾匯入」。Depth Anything 的 .onnx 和 .onnx_data 必須在同一層。
3. Huewright 驗證大小及 SHA-256 後啟用模型。可在同一家族選「啟用此版」、「回滾」或「回復預設模型」。
4. 「移除本機版」適用於下載或匯入的副本。套件內附檔案由安裝包管理。相容版本由程式的模型清單定義。

## AI 打光與修補

- **光影工作室 → AI 打光**。開啟照片，把「打光強度」拉高，再調燈光位置、距離、照射範圍、暖度及陰影對比。深度模型估計相對遠近，點光源依此照亮表面。單張照片的估計深度可能在透明、反光或遮擋處偏差。
- **去雜毛與背景修復**。完整包預設使用 LaMa FP32，在 CPU 本機執行。可在模型庫選擇相容的輕量權重版本。
- **自訂版開發**。新增模型格式或不同 I/O 的模型時，須先寫對應推論介接、固定版本、大小及雜湊，並審查權重和程式授權。

打光參數可撤銷、重做及保存於 Huewright 編輯紀錄。16-bit TIFF、PNG、PSD、顯影 DNG、JPEG 與 WebP 可輸出打光後的影像。保留感光元件資料的 DNG 與 3D LUT 依各自的格式輸出。

## 場景模型（2.8）

EoMT Small（TU/e，MIT，96 MB）辨識人物、天空、建築、植物、山、水面與地面，供 AI 遮罩使用，在 CPU 上執行。權重是作者公開的原檔，未經轉換。沒有安裝時，「AI 人物」「AI 天空」退回舊模型，其他五種選取無法使用。
