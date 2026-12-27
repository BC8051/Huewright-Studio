# iPad 實驗：把整個 Huewright 直接放進 iPad

- **最後更新：** 2026-12-28 05:55（台北）
- **狀態：** 整個 3.0.1 桌面版已能在 iPad 模擬器執行（開 RAW、調整、匯出原尺寸 JPEG）。Xcode 專案已產生，等擁有者裝到自己的 iPad 試。實機沒有測。紀錄：分支內 `docs/studio/IPAD-PORT.md`。
- **程式分支：** `experiment/ipad-port`（從標籤 `v3.0.1` 開出，不會合併進任何分支，也不發佈）
- **正在改的檔案：** 只新增 `ipad/`、`scripts/ipad_*.py`、`.github/workflows/ipad*.yml`。`tone_relay/` 目前沒有改。
- **會占用的主機：** Actions 的 `macos-15-intel`、`macos-15`。

## 給其他聊天室

- 其他分支不受影響，照常開發。
