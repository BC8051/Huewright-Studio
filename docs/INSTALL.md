# 安裝、備份與回滾

## macOS

Apple Silicon 版最低 macOS 13，Intel 版最低 macOS 14。解壓縮 ZIP，將 `Huewright.app` 拖到「應用程式」。舊版的 `ToneRelay.app` 可以留著，用來回到舊版；3.0 有自己的資料夾，兩個版本各用各的編輯目錄。

安裝包採 ad-hoc 簽章。Apple Developer ID 公證需要發布帳戶。若 macOS 顯示開發者無法驗證，在核對原始 ZIP 的 SHA‑256 後，可以依 macOS 的「系統設定 → 隱私權與安全性 → 強制打開」流程開啟。

## Windows

在 Windows 10／11 x64 解壓縮整份資料夾，雙擊 `Huewright.exe`。請把 `runtime` 與 `resources` 留在程式旁。可在另一個資料夾保留舊版。圖形運算預設自動選擇，可在「運算」選單切到 CPU。

## 操作與資料遷移

1. 關閉舊版，備份本機資料目錄。3.0 的在 macOS `~/Library/Application Support/Huewright/Data`、Windows `%LOCALAPPDATA%\Huewright\Data`、Linux `~/.local/share/Huewright/Data`。2.4 以前（以及較早的 2.5 到 2.8 試用版）用的是同一處的 `ToneRelay/拾色 RAW · ToneRelay`。
2. 3.0 第一次啟動時，把舊資料夾裡的編輯、評分、預設檔、設定與模型複製到新的資料夾，舊資料夾保留不動。只複製這一次：之後在舊版做的編輯留在舊資料夾，不會出現在 3.0。
3. 要回到舊版時，關閉 3.0 再開啟舊版，它會用原本的舊資料夾；3.0 裡做的編輯不會出現在舊版。需要完整回到升級前的狀態時，放回第 1 步的備份。
4. 模型庫的模型下載後可離線使用。離線匯入時從鎖定來源下載同一版的圖形與外部資料檔，放同一資料夾再匯入。完整模型與雜湊見 `tone_relay/model_store.py`。

Lightroom／Camera Raw 可以再編輯保留感光元件資料的 RAW DNG。Huewright 的 FP32 呈現、負片轉正、髮絲、局部修補及深度遮罩需要以顯影後的 TIFF 或線性 DNG 帶入。Huewright 可續編線性 DNG 則帶 Huewright 的編輯資料，亦保存 Adobe 可讀的共同色彩欄位。

## 重建桌面套件

源碼使用 Python 3.12、Qt Widgets 和本機原生函式庫。運行開發版可執行 `python -m pip install -r requirements.txt` 與 `python ToneRelay.py`。打包時，`scripts/build_desktop.py` 使用 `scripts/runtime-lock.json` 中固定的 1.8.1 執行環境、原生啟動器與 DNGLab，將新版原始碼套入並重新壓縮、簽署。此建置方式可延用已配好的 PySide6 動態函式庫和各平台 RAW 解碼版本。

```sh
# Mac：在 Apple 晶片的 Mac 上，從乾淨的 clone 一次做完下列所有步驟
bash scripts/build_trial_mac.sh
# Mac：在這台電腦上跑整套測試，結果寫在 mac-test/report.txt（先關閉 Huewright）
bash scripts/test_on_mac.sh
# Windows：同上，在 PowerShell
powershell -ExecutionPolicy Bypass -File scripts\build_trial_win.ps1

# 個別步驟（<平台> 是 Mac_AppleSilicon、Mac_Intel 或 Windows_x64，要在同一種電腦上執行）
python scripts/build_native_f.py <平台> seeds
python scripts/build_rawpy_mac.py seeds            # 只有 Mac
python scripts/stage_models.py weights
python scripts/build_desktop.py --seeds seeds --out dist --target <平台> --full-models weights --commit <提交的 40 碼>

# 原始碼 ZIP（提交要是目前乾淨的 checkout；在解開的原始碼 ZIP 裡執行時，填它的 BUILD_INFO.json 記的提交）
# 從 Git clone 做時，先由已發佈的 2.3.3 原始碼 ZIP 補齊不在 Git 裡的素材（逐檔核對 SHA-256）：
python scripts/stage_test_assets.py --source-zip ToneRelay_2.3.3_Source.zip
python scripts/build_desktop.py --out dist --target source --commit <提交的 40 碼>
```

1.8.1 執行環境的 ZIP 要先放進 `seeds`；Intel Mac 與 Windows 還需要 Apple Silicon 的那一份（共用素材）。

macOS 可使用系統 `codesign`，Linux 跨平台打包可傳入 `--mac-signer /path/to/rcodesign`。三份 1.8.1 種子必須符合鎖定清單的檔名、大小和 SHA‑256。

- [1.8.1 Apple Silicon](https://github.com/BC8051/Huewright-Studio/releases/download/v1.8.1/ToneRelay_1.8.1_Mac_AppleSilicon.zip)
- [1.8.1 Intel Mac](https://github.com/BC8051/Huewright-Studio/releases/download/v1.8.1/ToneRelay_1.8.1_Mac_Intel.zip)
- [1.8.1 Windows x64](https://github.com/BC8051/Huewright-Studio/releases/download/v1.8.1/ToneRelay_1.8.1_Windows_x64.zip)

## Build 20009 累積更新

2.0.0-beta.1+hif.wb.7，依照同平台更新包 README 安裝。
