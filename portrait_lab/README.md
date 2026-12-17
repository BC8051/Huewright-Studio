# ToneRelay Portrait Lab（研究測試版 0.2.0）

獨立的人像定位檢視與手動修正程式，用來驗證 Portrait Engine V2。它不是 Studio 正式版的一部分，也不會更動 Studio 的圖庫。

## 使用

1. 解壓縮後開啟「ToneRelay Portrait Lab」。
   - macOS：程式未經 Apple 公證。第一次請在 Finder 對 App 按右鍵 →「打開」。
   - Windows：SmartScreen 可能提示未知發行者，選「其他資訊 → 仍要執行」。
2. 第一次分析時會詢問是否下載研究模型（約 216 MB，來源為各發布者在 Hugging Face 的固定版本，逐檔核對 SHA-256）。下載後可離線使用。
3. 檔案 → 開啟照片（JPEG、PNG、TIFF 8/16 位元；RAW 以相機白平衡簡易顯影，僅供定位測試）。也可用「開啟範例照片」。

## 操作

| 動作 | 方式 |
|---|---|
| 選取人物 | 點人物，或在左側清單選取 |
| 只看某個功能的定位點 | 「目前功能」選單（眼睛、鼻子、胸圍、大腿…） |
| 手動修正 | 拖曳控制點；方向鍵 1 px、Shift 0.1 px、Ctrl 5 px |
| 鎖定／重設／局部重新辨識 | 在點或人物上按右鍵 |
| 左右連動 | 勾選「左右連動」後拖曳臉部成對的點 |
| 復原／重做 | Ctrl+Z／Ctrl+Shift+Z（macOS 為 ⌘） |
| 縮放 | 滾輪；Ctrl+1 為 100%；Ctrl+0 符合視窗；中鍵或 Alt＋左鍵平移 |
| 新舊對照 | 「定位引擎」切換 Portrait V2／Legacy 2.3.3 |
| 完整分析圖層 | 勾選「進階模式」 |
| 五官重塑 | 「目前功能」選臉型／眉毛／眼睛／鼻子／嘴巴後，左側出現滑桿；雙擊滑桿歸零；未勾「左右連動」時左右分開 |
| 原圖／結果切換 | Ctrl+B |
| 匯出重塑後影像 | 檔案 → 匯出重塑後影像（TIFF 保留原位元深度） |
| 儲存定位修正 | Ctrl+S，寫在照片旁的 `<檔名>.tonerelay-portrait.json`；下次開啟同一張照片自動還原 |
| 匯出測試結果 | 檔案 → 匯出測試結果（各圖層 JPEG、每人遮罩 PNG、`analysis.json`） |

顏色：黃＝AI 判定、藍＝已手動修正、灰＝被遮擋或背向鏡頭的一側、紅圈＝已鎖定。
身體部位：綠＝可調整、紅＝無法可靠判定，原因列在左下面板。

## 這一版沒有的功能

身形調整、衣物與背景保護、皮膚精修都還沒有。五官重塑是第一版：眼鏡、耳環、貼在臉上的手會跟著變形；
沒有頭部大小、額頭、髮際線等控制。0.1.0 在分析完成瞬間可能閃退，本版已修正。

## 從原始碼執行

```bash
python -m pip install -r requirements.txt
python scripts/portrait_lab_assets.py ToneRelay_2.3.3_Source.zip   # 取出 2.3.3 內建的人像模型
python -m portrait_lab.model_fetch                                 # 下載並核對研究模型
python -m portrait_lab [照片]
python -m portrait_lab --self-test                                 # 無視窗的端到端自我檢查
```
