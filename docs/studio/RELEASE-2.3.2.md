# ToneRelay Studio 2.3.2 · Build 20302

## 新增
- **RAW Lab CPU 顯影**：從「照片 → RAW 顯影與底片轉正…」選擇「RAW Lab · Native C++ CPU」，先試算比較再套用。Legacy 與 FP32 保留，預設不變。未支援的 RAW 模式不得當作 Native 成功輸出。本版沒有 Metal 或進階畫質模式。

## 修正
- **物件移除筆刷**：一筆畫出封閉形狀，放開後自動選取圈內。不閉合的筆畫仍只選筆刷覆蓋範圍；仿製圖章與舊遮罩不受影響。

## 暫時移除
- 拿掉單光源、多光源、AI 打光與丁達爾編輯入口。既有照片可回放原本的光影；輝光、光學擴散、鏡頭模糊和 LaMa 保留。

## 下載與回滾
下載適用於 Apple Silicon Mac、Intel Mac 或 Windows x64 的完整 ZIP。來源提交、SHA-256 與平台驗收請以 GitHub 正式發布頁為準。Mac ad-hoc 簽署不等於 Apple 公證。若需要回滾，使用原版 2.3 與升級前的圖庫和設定備份。
