# 安裝、備份與回滾

## macOS

Apple Silicon 版最低 macOS 13，Intel 版最低 macOS 14。解壓縮 ZIP，將 `ToneRelay.app` 拖到「應用程式」。可先把 1.8.1 改名為 `ToneRelay 1.8.1.app` 以保留回滾版本。兩個版本共用本機編輯目錄，請一次開啟一個版本。

測試包採 ad-hoc 簽章。Apple Developer ID 公證需要發布帳戶。若 macOS 顯示開發者無法驗證，在核對原始 ZIP 的 SHA‑256 後，可以依 macOS 的「系統設定 → 隱私權與安全性 → 強制打開」流程開啟。

## Windows

在 Windows 10／11 x64 解壓縮整份資料夾，雙擊 `ToneRelay.exe`。請把 `runtime` 與 `resources` 留在程式旁。可在另一個資料夾保留 1.8.1。圖形運算預設自動選擇，可在「運算」選單切到 CPU。

## 操作與資料遷移

1. 關閉 ToneRelay 後備份 app 的本機資料目錄。macOS 預設通常在 `~/Library/Application Support/ToneRelay/ToneRelay`，Windows 在 `%LOCALAPPDATA%\ToneRelay\ToneRelay`。Qt 依使用者設定可能回傳不同路徑。用 `photo-edits.sqlite3` 定位該目錄，並備份同層的 `film-presets` 和 `models`。
2. 第一次開啟 beta，應能直接讀取原資料夾和原有編輯。舊相片保持 Legacy，畫面上的顯影與負片選項隨每張相片儲存。ZIP 之外可另外保存原 RAW、XMP、LUT 與匯出檔。
3. 回滾時關閉 beta 並開啟 1.8.1。如要完整回到升級前狀態，先將目前本機資料改名留存，再放回升級前的備份。1.8.1 可讀共用 v1 編輯資料結構，舊版未定義的 beta 選項會被略過。用舊版在同一張照片重存會失去該張的 beta 專屬設定。
4. 新版「本機 AI 模型中心」可在下載後離線使用模型。離線匯入時從鎖定來源下載同一版的圖形與外部資料檔，放同一資料夾再匯入。完整模型與雜湊見 `tone_relay/model_store.py`。

Lightroom／Camera Raw 可以再編輯保留感光元件資料的 RAW DNG。ToneRelay 的 FP32 呈現、負片轉正、髮絲、局部修補及深度遮罩需要以顯影後的 TIFF 或線性 DNG 帶入。ToneRelay 可續編線性 DNG 則帶 ToneRelay 的編輯資料，亦保存 Adobe 可讀的共同色彩欄位。

## 重建桌面套件

源碼使用 Python 3.12、Qt Widgets 和本機原生函式庫。運行開發版可執行 `python -m pip install -r requirements.txt` 與 `python ToneRelay.py`。打包時，`scripts/build_desktop.py` 使用 `scripts/runtime-lock.json` 中固定的 1.8.1 執行環境、原生啟動器與 DNGLab，將新版原始碼套入並重新壓縮、簽署。此建置方式可延用已配好的 PySide6 動態函式庫和各平台 RAW 解碼版本。

```sh
python scripts/build_desktop.py --seeds /path/to/1.8.1-archives --out /path/to/output --target Windows_x64
python scripts/build_desktop.py --seeds /path/to/1.8.1-archives --out /path/to/output --target Mac_AppleSilicon
python scripts/build_desktop.py --seeds /path/to/1.8.1-archives --out /path/to/output --target Mac_Intel
python scripts/build_desktop.py --out /path/to/output --target source
```

macOS 可使用系統 `codesign`，Linux 跨平台打包可傳入 `--mac-signer /path/to/rcodesign`。三份 1.8.1 種子必須符合鎖定清單的檔名、大小和 SHA‑256。

- [1.8.1 Apple Silicon](https://chatgpt.com/library?file_id=libfile_84365c3f6c3481919a7dad7431f34ea8&account_id=ec91fc85-da54-4a20-8f3a-c244bbf928f8)
- [1.8.1 Intel Mac](https://chatgpt.com/library?file_id=libfile_a30910ffa99c81919325c2efd538c4e4&account_id=ec91fc85-da54-4a20-8f3a-c244bbf928f8)
- [1.8.1 Windows x64](https://chatgpt.com/library?file_id=libfile_4f8b1d06e468819180e78dc51d4d7817&account_id=ec91fc85-da54-4a20-8f3a-c244bbf928f8)

## Build 20008 Windows 累積更新

關閉 ToneRelay，解壓縮 Windows 更新包，執行 `Install_ToneRelay_All.cmd`。選擇已解壓縮的舊版 ToneRelay 資料夾（包含 ToneRelay.exe、runtime、resources）。更新工具會在同層建立新資料夾並保留原版。只更新程式模組與文件，不更新模型權重或第三方 DLL。

## Build 20009 累積更新

2.0.0-beta.1+hif.wb.7，依照同平台更新包 README 安裝。
