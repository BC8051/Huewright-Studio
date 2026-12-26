# Studio 測試版安裝與回滾

**繁體中文** · [简体中文](INSTALL.zh-CN.md) · [English](INSTALL.en.md)

## Huewright Studio 3.0.0 · Build 30000（原名 ToneRelay）

到 [Releases](https://github.com/BC8051/Huewright-Studio/releases/latest) 下載與電腦相符的 ZIP：`Huewright_3.0.0_Mac_AppleSilicon.zip`、`Huewright_3.0.0_Mac_Intel.zip` 或 `Huewright_3.0.0_Windows_x64.zip`。關閉舊版並備份照片目錄、設定、預設、XMP 與模型，再把 ZIP 解壓到新資料夾，開啟 `Huewright.app` 或 `Huewright.exe`。不要覆蓋舊的 `ToneRelay.app` 或資料夾；兩者共用同一份編輯目錄與設定，請一次只開一個。

Mac 版採 ad-hoc 簽章，未經 Apple 公證；第一次開啟若被擋下，請到「系統設定 › 隱私權與安全性」按「強制打開」。改名前的舊版收不到這次的更新通知。要回復時，關閉 3.0、開啟舊版並還原升級前的備份。新增、修復與改動見 [3.0.0 版本說明](RELEASE-3.0.0.md)。下方舊版段落保留當時的檔名。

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
