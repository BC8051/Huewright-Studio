# ToneRelay Studio 2.3.3 · Build 20303

## 修正
- **Bayer RAW 預覽**：Sony、Canon 等 2×2 Bayer 相機在「FP32」顯影下的預覽，紅、藍色原本約錯開四分之一個預覽像素，看起來比完整顯影糊、帶塊狀。現在預覽直接依實際取樣位置縮小，與完整顯影一致。全尺寸顯影與匯出結果完全不變；Legacy、RAW Lab · Native C++ CPU 與 Fujifilm X-Trans 不受影響。

## 行為變化
- 縮放到畫面大小時，FP32 Bayer 預覽不再隨 RAW 降噪滑桿明顯變化。全尺寸顯影與匯出照常套用降噪。舊版預覽會誇大降噪效果。

## 下載與回滾
下載適用於 Apple Silicon Mac、Intel Mac 或 Windows x64 的完整 ZIP。來源提交、SHA-256 與平台驗收請以 GitHub 正式發布頁為準。Mac ad-hoc 簽署不等於 Apple 公證。若需要回滾，使用 2.3.2 與升級前的圖庫和設定備份。
