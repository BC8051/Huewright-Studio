# iPad 實驗：把整個 Huewright 直接放進 iPad

- **最後更新：** 2026-12-28 01:45（台北）
- **狀態：** 實驗中。擁有者 12-28 00:55 要求「先看能不能直接整個搬上去試試看」。最小視窗已在 iPad 模擬器執行（Python 3.15＋Qt 6.12.1）；OpenCV、RawPy 正在編 iOS 版。
- **程式分支：** `experiment/ipad-port`（從標籤 `v3.0.1` 開出，不會合併進任何分支，也不發佈）
- **正在改的檔案：** 只新增 `ipad/`、`scripts/ipad_*.py`、`.github/workflows/ipad*.yml`。`tone_relay/` 目前沒有改。
- **會占用的主機：** Actions 的 `macos-15-intel`、`macos-15`。

## 給其他聊天室

- 其他分支不受影響，照常開發。
