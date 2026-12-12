# ToneRelay 1.8.1 原始碼

**繁體中文** · [简体中文](README.zh-CN.md) · [English](README.en.md)

[新增與管理模型 · Mac／Windows](docs/MODELS.md)

- 主程式從 [ToneRelay.py](ToneRelay.py) 啟動。桌面介面、RAW 顯影、調色及匯出程式碼都在 [tone_relay/](tone_relay/)。
- 這份原始碼取自原版 macOS Apple Silicon 與 Windows x64 的 1.8.1 安裝包。30 份原始 Python 檔、依賴清單和 WGSL 程式碼逐檔比對完全一致。兩份 ZIP 與程式檔的 SHA-256 記載於 [SOURCE_MANIFEST.json](SOURCE_MANIFEST.json)。

## 從原始碼執行

以 Python 3.12 安裝 requirements.txt 中的依賴。以適用於目前系統的原版 1.8.1 安裝 ZIP 作為參數，執行 scripts/restore_assets.py，補齊該版使用的 AI 權重、底片預設和其他圖像資源，再以 python ToneRelay.py 啟動。兩平台的原生啟動器和嵌入式執行環境可由原版安裝 ZIP 取得。

原版文件見 [快速使用](快速使用.txt) 和 [第三方來源](第三方來源.txt)。
