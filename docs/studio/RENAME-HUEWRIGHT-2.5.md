# ToneRelay → Huewright（2.5）

擁有者 2026-12-22 決定改名。原因：「ToneRelay」已有同名的音訊傳輸軟體（tonerelay.com）和吉他效果器編輯器。中文名「拾色 RAW」不變。

## 改了什麼

- 介面、三語字串、視窗標題、關於、更新中心、錯誤訊息。
- 安裝包：`Huewright_<版本>_<平台>.zip`、`Huewright.app`、`Huewright.exe`、`Huewright_<版本>_Source.zip`；Actions artifact 同名。
- 匯出：預設檔名字尾 `_Huewright`；TIFF／DNG 的軟體欄位；Lightroom 描述檔的名稱與群組；.cube 標題。
- 現行說明文件、Issue 範本、2.5 建置流程（`beta-24.yml`）。

## 刻意不改（改了會弄丟資料或弄壞升級）

| 項目 | 原因 |
|---|---|
| `https://tonerelay.photo/ns/edits/1.0/`、`tonerelay.*` 結構代號 | 寫在使用者既有的 XMP、DNG 與目錄裡 |
| `org.tonerelay.desktop` | macOS 依它記住資料夾權限 |
| `ToneRelay.py` | 1.8.1 執行環境內已編譯的啟動器固定開這個檔名 |
| `tone_relay` 套件、`TONERELAY_*` 環境變數、原生核心原始碼 | 內部名稱；原生核心有雜湊鎖定 |
| 已發布的版本、標籤、檔名，以及歷史報告 | 保留事實紀錄與 SHA-256 |

## 2.8：設定、編輯目錄、模型與紀錄檔也改名（擁有者 2026-12-25）

| | 以前 | 現在 |
|---|---|---|
| 編輯目錄、模型、預設集、快取 | `ToneRelay/拾色 RAW · ToneRelay` | `Huewright/Data` |
| 設定 | `ToneRelay` | `Huewright` |
| 紀錄檔（Mac） | `~/Library/Logs/ToneRelay` | `~/Library/Logs/Huewright` |
| 紀錄檔（Windows） | `%LOCALAPPDATA%\ToneRelay\Logs` | `%LOCALAPPDATA%\Huewright\Logs` |

- 第一次啟動時把舊資料夾整份複製過來（`tone_relay/former_name.py`）：編輯目錄用 SQLite 的備份功能，模型與快取用硬連結，不會多占一份空間。
- 全部複製完成才換用新資料夾；磁碟滿或目錄損壞時這次先沿用舊資料夾，下次啟動再試。
- 舊資料夾原封不動。退回舊版時看得到改名前的編輯；改名後的新編輯只在新資料夾裡。
- 測試：`tests/test_former_name28.py`。Mac、Windows 上尚未實際執行。

## 圖示

擁有者 2026-12-22 19:17 選定方向 E：同一張風景照，左半灰階、右半調色後。

- 原稿：`release/icons/huewright.svg`；16–32 px 另有 `huewright-small.svg`。用 `release/icons/make_icons.py` 重新產生 `.icns`、`.ico` 和程式內的 `huewright-*.png`。
- Mac：`rename_seed` 把 `Huewright.icns` 放進 App 並更新 `CFBundleIconFile`。
- Windows：圖示嵌在 `.exe` 裡，所以建置時用 MinGW 重新編譯 `scripts/launcher.c`（`build_windows_launcher`），不再沿用 1.8.1 的 `ToneRelay.exe`。
- 舊的 `tone_relay/assets/icon.png` 是雜湊鎖定素材，保留但不再使用。

## 更新檢查

- 2.5 起同時接受 `ToneRelay-Studio`／`Huewright-Studio` 兩個倉庫網址與兩種檔名。倉庫已於 2026-12-22 19:11 前由擁有者改名，查詢改走新網址；仍允許 GitHub 在同一主機上的轉址。
- **2.4.0 以前的版本**不接受轉址，也只認 `ToneRelay_` 檔名。倉庫改名或新檔名發布後，這些版本不會再收到更新通知，需手動下載一次。
- 倉庫改名後，**不可再建立名為 `ToneRelay-Studio` 的倉庫**，否則 GitHub 的轉址會失效。

## 相容性

- 舊版匯出的線性 DNG（`ToneRelay Linear sRGB`）照常續編。
- 退回 2.4 時，2.5 匯出的線性 DNG 會被當成一般 DNG 開啟。
- 對同一張照片重新匯出 Lightroom 描述檔會得到新的 UUID；已匯入 Lightroom 的舊描述檔不受影響。

## 驗證

- 新增 `tests/test_rename_huewright25.py`（11 項）。
- 以 HTTP range 讀取已發布的三個 1.8.1 安裝包：頂層名稱、啟動器檔名，以及啟動器內寫死的 `ToneRelay.py` 都與 `rename_seed` 的假設相符。
- run 51018193978（`015a413`，查詢網址更換之前）：四平台測試與三個安裝包通過，含啟動、2.3.3 升級與回滾。
- **未驗證**：查詢網址更換後的安裝包、實體 M4 上的試用與 macOS 權限提示。
