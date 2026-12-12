# ToneRelay Studio 2.2 RC 1 · Build 20200

2.2 的候選版從 v2.1 延伸，完整安裝包含執行環境與 14 個本機模型版本。主畫面右上角可開啟模型庫。

- X-Trans FP32 預覽與全尺寸輸出共用原生 CFA 顯影。RAW 選項保留 Legacy、FP32 與比較。
- 多參考追色加強共識檢查、保護原場景色，限制新擬合的亮度曲線斜率。
- 「光影工作室」提供多光源、景深遮擋的體積光及三種光學擴散風格。
- 可用 BiRefNet Lite 進行精細主體與背景遮罩，模型庫提供四種品質配置。局部調色支援遮罩聯集、交集與扣除。
- 人像可分開控制 AI 局部加亮與壓暗。照片評分、標籤及篩選儲存在本機。
- 匯出新增線性光銳化、編碼選項及可選擇保留的拍攝與著作資料。

| 系統 | 完整 ZIP |
| --- | --- |
| Mac Apple Silicon（含 M4） | ToneRelay_2.2.0_Mac_AppleSilicon.zip |
| Mac Intel | ToneRelay_2.2.0_Mac_Intel.zip |
| Windows x64 | ToneRelay_2.2.0_Windows_x64.zip |
| 原始碼 | ToneRelay_2.2.0_Source.zip |

Mac 版採 ad-hoc 簽章。實體 Apple M4、RTX 3080 GPU 與兩小時連續操作驗收仍待回收。Release 附上最終 ZIP 的測試紀錄及 SHA-256。下載需要儲存庫存取權限。

[安裝指南](https://github.com/BC8051/ToneRelay-Studio/blob/studio/2.2/docs/studio/INSTALL.zh-TW.md) · [模型庫指南](https://github.com/BC8051/ToneRelay-Studio/blob/studio/2.2/docs/studio/MODELS.zh-TW.md) · [验收说明](https://github.com/BC8051/ToneRelay-Studio/blob/studio/2.2/docs/studio/VALIDATION-2.2.md) · [English installation guide](https://github.com/BC8051/ToneRelay-Studio/blob/studio/2.2/docs/studio/INSTALL.en.md)
