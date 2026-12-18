# ToneRelay Studio 2.3 · Build 20301

| 電腦 | 完整離線下載 |
| --- | --- |
| Mac M 系列 | [macOS Apple Silicon](https://github.com/BC8051/ToneRelay-Studio/releases/download/v2.3.0/ToneRelay_2.3.0_Mac_AppleSilicon.zip) |
| Mac Intel | [macOS Intel](https://github.com/BC8051/ToneRelay-Studio/releases/download/v2.3.0/ToneRelay_2.3.0_Mac_Intel.zip) |
| Windows 64 位元 | [Windows x64](https://github.com/BC8051/ToneRelay-Studio/releases/download/v2.3.0/ToneRelay_2.3.0_Windows_x64.zip) |

## 新增

- **鏡頭模糊（Lens Blur）**：用本機深度分析產生散景，可選對焦範圍、模糊強度、五種光圈形狀、貓眼與高光強度。支援筆刷修整、復原／重做與全尺寸匯出，不改寫原始照片。
- **離線丁達爾與畫布打光**：可拖曳光束方向與範圍，支援畫面外光源。基本效果不必載入 AI 模型；深度輔助與主體遮擋可選用。

## 修復

- **LaMa 修復**：改善大選區的分塊融合。暫時載入失敗、取消或推論失敗時會保留選區，方便重試；只有成功才記錄編輯。
- **更新中心**：辨識新版四檔發布格式，保留既有快取及穩定／測試頻道設定。

## 安裝與注意事項

從舊 2.3 RC（Build 20300）請手動升級一次。關閉舊版，先備份圖庫、設定、XMP、預設與模型；把 ZIP 解到新資料夾，保留整份目錄。三個程式包均含執行環境與內附模型，不是補丁。Mac 套件為 ad-hoc 簽章，未做 Developer ID 簽章或公證。

逆光細髮與亮背景的邊緣可能需要手動修整。不宣稱與 Lightroom 同圖畫質等同。

[開發者：可重建完整原始碼](https://github.com/BC8051/ToneRelay-Studio/releases/download/v2.3.0/ToneRelay_2.3.0_Source.zip) · [封裝驗收與 SHA-256](https://github.com/BC8051/ToneRelay-Studio/tree/evidence/2.3-final/docs/studio/releases/2.3-final) · [模型清單](https://github.com/BC8051/ToneRelay-Studio/blob/v2.3.0/MODEL_REGISTRY.json) · [第三方授權](https://github.com/BC8051/ToneRelay-Studio/blob/v2.3.0/LICENSES.md)
