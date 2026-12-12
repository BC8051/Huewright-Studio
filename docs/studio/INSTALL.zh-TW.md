# Studio 測試版安裝與回滾

**繁體中文** · [简体中文](INSTALL.zh-CN.md) · [English](INSTALL.en.md)

## Build 20010

- **Mac Apple Silicon**。將累積更新 ZIP 完整解壓縮，雙擊 `Install_ToneRelay_All.command`。選擇含相容 `ToneRelay.app` 的資料夾或原始 1.8.1 Apple Silicon ZIP。新 App 建立在「下載項目」。這是 ad-hoc 簽章的測試版，尚未公證。
- **Windows x64**。將累積更新 ZIP 完整解壓縮，雙擊 `Install_ToneRelay_All.cmd`，選擇已解壓縮且含 `ToneRelay.exe`、`runtime`、`resources` 的原程式資料夾。開啟新建立的 Build 20010 副本。
- Mac Intel 的舊版路徑保留。Build 20010 這輪累積包只驗收 Apple Silicon 和 Windows x64 的檔案結構，目標機開啟與 GPU 驗證請見開發分支測試報告。

在 App 選單「語言」切換繁體中文、简体中文或 English。單張或批次匯出時，可設定輸出長邊、勾選「匯出浮水印」，選文字或圖檔，調整位置、大小、透明度與邊距。選用 JPEG、PNG、TIFF、WebP 或 PSD 來產生帶浮水印的檔案。DNG 保留獨立、完整尺寸的資料。

開啟「運算」→「本機 AI 模型中心」可按需安裝 LaMa FP32。下載後可離線使用，並可切回內附 LaMa。光影工作室目前提供多尺度輝光和柔化區間控制。

## 回滾

先備份照片編輯資料與設定，保留舊 App 或程式資料夾。關閉 Build 20010 後開啟 Build 20009。兩個版本共用本機編輯資料庫，舊版儲存時可能移除新版專屬欄位。需要完整復原時，先關閉兩個版本，再使用升級前的備份。
