# ToneRelay 1.8.1 模型指南

**繁體中文** · [简体中文](MODELS.zh-CN.md) · [English](MODELS.en.md)

## 從完整版開始

完整安裝 ZIP 內附該平台的 Python 執行環境、預設和 10 個 ONNX 模型。解壓後保留整個應用程式結構，即可使用內附模型離線修圖。

| 平台 | 完整包內的模型目錄 | 以原始碼開發時 |
| --- | --- | --- |
| macOS | ToneRelay.app/Contents/Resources/tone_relay/assets/ | tone_relay/assets/ |
| Windows x64 | ToneRelay/resources/tone_relay/assets/ | tone_relay/assets/ |

在 Mac 可用 Finder 的「顯示套件內容」查看。在 Windows 可在解壓縮後的 ToneRelay 資料夾內查看 resources。開發請用獨立原始碼副本，以保留發行版簽章及原版權重供回滾。

| 用途 | 隨附檔案 | 原始碼入口 |
| --- | --- | --- |
| 去雜毛與補景 | lama.onnx | [lama.py](../tone_relay/lama.py) |
| AI 降噪 | ffdnet_color.onnx | [denoise.py](../tone_relay/denoise.py) |
| 主體、人物與天空遮罩 | u2netp.onnx、person.onnx、skyseg.onnx | [ai_masks.py](../tone_relay/ai_masks.py) |
| 人臉、臉部特徵、皮膚與頭髮 | face.onnx、face_mesh_v2.onnx、portrait.onnx | [retouch.py](../tone_relay/retouch.py)、[portrait_landmarks.py](../tone_relay/portrait_landmarks.py)、[portrait_segments.py](../tone_relay/portrait_segments.py) |
| 人體偵測與姿態 | person_detection_mediapipe_2023mar.onnx、pose_estimation_mediapipe_2023mar.onnx | [portrait_pose.py](../tone_relay/portrait_pose.py) |

## 開發時加入模型

1. 建立 1.8.1 原始碼副本。使用原版安裝 ZIP 執行 scripts/restore_assets.py，依 SHA-256 還原內附資源。
2. 將新權重放到開發副本的 tone_relay/assets/，使用可辨識的檔名。ONNX 若有外部資料檔，保留相對路徑。記錄來源版本、SHA-256、授權與推論後端。
3. 1.8.1 透過程式指定的檔名與介面載入模型。把新權重接到上表對應的模組，核對輸入名稱、形狀、資料型別、色彩順序、正規化與輸出值域。例如這版 LaMa 接受 512×512 的 RGB 與二值遮罩，圖像輸出會從 0–255 換算為 0–1。
4. 在 Mac 與 Windows 分別驗證推論、預覽、匯出、CPU fallback 和離線使用。做成安裝包時，將驗證過的模型放入各平台的資源目錄，再重打包及簽署。

### macOS

在原始碼根目錄執行：

~~~sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/restore_assets.py "/完整路徑/ToneRelay_1.8.1_Mac_AppleSilicon.zip"
.venv/bin/python ToneRelay.py
~~~

新權重的 CPU 與 Core ML 相容性需分別驗證。1.8.1 的 LaMa 使用 CPU。

### Windows x64

在原始碼根目錄用 PowerShell 執行：

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\restore_assets.py "C:\完整路徑\ToneRelay_1.8.1_Windows_x64.zip"
.\.venv\Scripts\python.exe ToneRelay.py
~~~

新權重的 CPU 與 DirectML 相容性需分別驗證，以實際載入的 provider 為準。

若希望在 App 介面安裝清單支援的額外模型，可使用後續 Studio 版本的 [本機 AI 模型中心](https://github.com/BC8051/ToneRelay-Studio/blob/studio/phase-1/MODEL_REGISTRY.json)。原版權重來源與授權見 [第三方來源](../第三方來源.txt)，雜湊見 [SOURCE_MANIFEST.json](../SOURCE_MANIFEST.json)。
