ToneRelay 拾色 RAW — 2.0.0-beta.1+hif.wb.7 (Build 20009)
累積更新總包，包含 Build 20008 及先前更新。

【修正】macOS 崩潰報告顯示 GUI 主執行緒於 Qt paintEvent
進行 NumPy 陣列複製時發生 EXC_BAD_ACCESS / SIGSEGV。
本版強化 RAW / HIF 像素緩衝區生命週期、全尺寸預覽裁切、
示波器的 Qt 影像快取，並加入本機原生閃退堆疊日誌。
不保證完全排除所有閃退；Windows 尚無原始閃退報告。

【驗證】24 項 NumPy / 模擬 Qt / 語法與結構檢查通過。
未安裝目標平台的 Qt、RawPy，沒有實機 GUI 或原始 RAW 重現測試。
保留原始 App、執行環境及照片，不修改系統安全設定。
新舊版共用使用者編輯資料，請備份並一次只開啟一個版本。

【測試】開啟 RAW，切換比較模式與 100% 放大，
反覆拖曳色溫、放大／還原視窗、平移及切換照片；
測試直方圖、亮度波形、RGB Parade、向量示波器。
若仍閃退，提供最新 crash-*.log 與系統錯誤報告。

【安裝 Mac Apple Silicon】關閉 ToneRelay，完整解壓縮，
雙擊 Install_ToneRelay_All.command，選擇包含 ToneRelay.app
的資料夾（例如 Applications）或原版 1.8.1 Apple Silicon ZIP。
安裝完成後 Finder 顯示新版 App；原 App 不自動覆蓋。
支援原版 1.8.1 及 Build 20001–20009。現有 App 須通過簽章驗證。
日誌：~/Library/Logs/ToneRelay/crash-*.log
