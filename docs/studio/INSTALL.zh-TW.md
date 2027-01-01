# 安裝、升級與回復

**繁體中文** · [简体中文](INSTALL.zh-CN.md) · [English](INSTALL.en.md)

## Huewright Studio 3.2.0 · Build 32000（原名 ToneRelay）

新功能與改動見 [3.2.0 版本說明](RELEASE-3.2.0.md)；3.1 的見 [3.1.0 版本說明](RELEASE-3.1.0.md)；3.0 的新介面、新功能與教學見 [3.0.0 版本說明](RELEASE-3.0.0.md)。

### 下載與開啟

到 [Releases](https://github.com/BC8051/Huewright-Studio/releases/latest) 下載與電腦相符的 ZIP。每個 ZIP 都是完整程式，解壓後即可離線使用。

| 電腦 | 下載檔 | 開啟方式 |
| --- | --- | --- |
| Mac（M 系列 Apple 晶片，macOS 13 以上） | `Huewright_3.2.0_Mac_AppleSilicon.zip` | 解壓後開啟 `Huewright.app` |
| Mac（Intel，macOS 14 以上） | `Huewright_3.2.0_Mac_Intel.zip` | 解壓後開啟 `Huewright.app` |
| Windows 10／11（64 位元） | `Huewright_3.2.0_Windows_x64.zip` | 整個資料夾解壓後開啟 `Huewright.exe` |

- **Mac 第一次開啟被擋下**：Mac 版採 ad-hoc 簽章，沒有經過 Apple 公證。請到「系統設定 › 隱私權與安全性」，確認名稱是 Huewright 後按「強制打開」。
- **Windows 第一次開啟被擋下**：Windows 版沒有程式碼簽章。若出現「Windows 已保護您的電腦」，按「其他資訊」，再按「仍要執行」。

### 從 3.0 或 3.1 升級

1. 關閉 Huewright，備份資料夾（位置見下表）和照片旁邊的 XMP。
2. 把 ZIP 解壓到新的資料夾，開啟新版。3.0、3.1 和 3.2 用同一個資料夾，編輯會直接出現。
3. 3.1 會把編輯、評分、旗標和標籤存到照片旁邊的 `.xmp`；以前編輯過的照片，在打開它的資料夾時補上。原始照片不會被改寫。不想要的話，到「偏好設定」（Ctrl+,）關閉「編輯時自動把設定存到照片旁邊（XMP）」。

### 從 2.4.0 或更早的版本升級

1. 關閉舊版，備份舊版的資料夾（位置見下表）和照片旁邊的 XMP。
2. 把 ZIP 解壓到新的資料夾，不要覆蓋舊的 `ToneRelay.app` 或資料夾。
3. 開啟 Huewright。第一次開啟時，它會把舊版的編輯、設定、預設與模型複製到自己的資料夾；舊資料夾保留不動。磁碟空間不夠而無法複製時，這次會先用舊資料夾，下次開啟再試。
4. 之後請只用新版。複製只做一次，在舊版做的編輯不會出現在新版。

改名前的舊版收不到這次的更新通知，需要手動下載。

### 資料放在哪裡

| 電腦 | 3.0、3.1、3.2 的資料夾 | 2.4 以前的資料夾 |
| --- | --- | --- |
| Mac | `~/Library/Application Support/Huewright/Data` | `~/Library/Application Support/ToneRelay/拾色 RAW · ToneRelay` |
| Windows | `%LOCALAPPDATA%\Huewright\Data` | `%LOCALAPPDATA%\ToneRelay\拾色 RAW · ToneRelay` |

- `photo-edits.sqlite3`：編輯目錄，也就是每張照片的編輯、評分、旗標與標籤。
- `catalog-backups`：編輯目錄的每日備份，保留最近 5 份，檔名有日期。
- `xmp-history.sqlite3`：較早的 XMP 版本。
- `models`：下載的模型。

原始照片不在這裡，程式也不會改寫它們。

### 用備份還原編輯目錄

目錄損壞時，程式會自動用備份補回來，不用動手。想自己回到某一天，請這樣做：

1. 關閉 Huewright。
2. 把 `Data` 裡的 `photo-edits.sqlite3` 移到別的地方。有名稱開頭相同的檔案（例如 `photo-edits.sqlite3-journal`）也一起移走。
3. 從 `catalog-backups` 複製那一天的檔案到 `Data`，改名為 `photo-edits.sqlite3`。
4. 開啟 Huewright。那一天之後的編輯不會在裡面。

### 回到舊版

- **退回 3.1**：關閉 3.2，開啟 3.1。編輯都還在，但 3.2 的新功能不會作用；虛擬副本、快照、相簿和規則在 3.1 看不到，回到 3.2 時還在。在 3.1 繼續編輯某張照片，那張照片 3.2 才有的設定會消失。
- **退回 3.0**：關閉 3.1，開啟 3.0。編輯都還在，但 3.1 的新功能不會作用，用過這些功能的照片樣子會不同。照片旁邊的 `.xmp` 可以留著。
- **退回 2.4 或更早的版本**：關閉新版，開啟原本的舊版。升級前的編輯還在它自己的資料夾裡；被新版改寫過的 XMP，請用升級前的備份還原。新版的資料留在自己的資料夾，之後還能再用。

以下是各舊版當時的說明，檔名與做法只適用於該版本。

## ToneRelay Studio 2.3.1 · Build 20301

從 [2.3.1 版本說明](RELEASE-2.3.1.md) 選擇對應平台的完整程式。2.3 使用者這次需手動下載，升級前請關閉舊版並備份本機目錄、設定、預設、XMP 與模型。將完整 ZIP 解壓至新資料夾，再從中開啟 ToneRelay.app 或 ToneRelay.exe。回復時請使用 2.3 安裝程式及升級前備份。

## ToneRelay Studio 2.3 RC 1 · Build 20300

在 [2.3 發行頁](https://github.com/BC8051/Huewright-Studio/releases/tag/v2.3.0-rc.1) 下載對應平台 ZIP，解壓至新資料夾後開啟 ToneRelay.app 或 ToneRelay.exe。保留整個解壓目錄。Mac 封裝採 ad-hoc 簽章，公證尚待完成。先關閉舊版，備份照片目錄、XMP 與模型。回滾時開啟舊安裝及升級前備份。新修復區域需在 2.3 編輯。

在說明選單開啟更新中心，暫停自動檢查可使用離線模式。[版本功能](RELEASE-2.3.md) · [驗收與已知限制](STATUS-2.3.md)

## ToneRelay Studio 2.2 RC 1 · Build 20200

從 [GitHub 發行頁](https://github.com/BC8051/Huewright-Studio/releases/tag/v2.2.0-rc.1) 選擇 Apple Silicon、Intel Mac 或 Windows x64 的完整 ZIP。Mac 解壓後開啟 ToneRelay.app，Windows 請保留解壓的所有資料夾並開啟 ToneRelay.exe。程式與 14 個受支援模型可離線使用。Mac 版採 ad-hoc 簽章。

先關閉 2.1 並備份本機照片目錄資料庫、設定和自訂模型，保留原本的 2.1 安裝副本。要回滾時關閉 2.2，以升級前的資料備份啟動 2.1。兩版本可讀取共享的編輯資料；以舊版重存含新版功能的編輯會省略該功能的參數。

到「光影工作室」使用多光源、體積光與光學擴散。模型管理和硬體驗收流程見[模型指南](MODELS.zh-TW.md)與[驗收指南](VALIDATION-2.2.md)。


## Build 20010

- **Mac Apple Silicon**。將累積更新 ZIP 完整解壓縮，雙擊 `Install_ToneRelay_All.command`。選擇含相容 `ToneRelay.app` 的資料夾或原始 1.8.1 Apple Silicon ZIP。新 App 建立在「下載項目」。這是 ad-hoc 簽章的測試版，尚未公證。
- **Windows x64**。將累積更新 ZIP 完整解壓縮，雙擊 `Install_ToneRelay_All.cmd`，選擇已解壓縮且含 `ToneRelay.exe`、`runtime`、`resources` 的原程式資料夾。開啟新建立的 Build 20010 副本。
- Mac Intel 的舊版路徑保留。Build 20010 這輪累積包只驗收 Apple Silicon 和 Windows x64 的檔案結構，目標機開啟與 GPU 驗證請見開發分支測試報告。

在 App 選單「語言」切換繁體中文、简体中文或 English。單張或批次匯出時，可設定輸出長邊、勾選「匯出浮水印」，選文字或圖檔，調整位置、大小、透明度與邊距。選用 JPEG、PNG、TIFF、WebP 或 PSD 來產生帶浮水印的檔案。DNG 保留獨立、完整尺寸的資料。

開啟「運算」→「本機 AI 模型中心」可按需安裝 LaMa FP32。下載後可離線使用，並可切回內附 LaMa。光影工作室目前提供多尺度輝光和柔化區間控制。

## 回滾

先備份照片編輯資料與設定，保留舊 App 或程式資料夾。關閉 Build 20010 後開啟 Build 20009。兩個版本共用本機編輯資料庫，舊版儲存時可能移除新版專屬欄位。需要完整復原時，先關閉兩個版本，再使用升級前的備份。
