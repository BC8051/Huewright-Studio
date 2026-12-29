# 挑片 A：看眼睛（3.1）

- **最後更新：** 2026-12-29 13:15（台北）
- **狀態：** 程式做好，等擁有者試用。**擁有者 12-29 14:11（東京）：「先不要跟我整合」。請不要把這條分支併進 `integration/3.1`，等他說。**
- **程式分支：** `feature/3.1-culling-a` @ `84af13a`（從 `integration/3.1` @ `4653e9e` 開）
- **測試：** run 52447574300：Windows、Linux 通過，Intel Mac 還在跑，Apple 晶片沒有分配到主機。

## 改過的檔案

- 新檔：`eyes.py`、`eyes_camera.py`、`eye_view.py`、`tests/test_eyes31.py`、`tests/test_eye_view31.py`、`benchmarks/eyes31/`、`docs/studio/CULLING-3.1.md`
- `desktop.py`（格狀檢視、單張檢視的接點；格狀檢視的 Enter；切回已載入照片時的狀態文字）、`shortcuts.py`（Y、N、Shift+Y）、`tool_search.py`、`ui_strings.json`、`qa-28.yml`（多一個分支）

## 給其他聊天室

- 不動編輯記錄、像素、匯出；不判斷清晰度（挑片 B 擱置）。
- 找到的眼睛位置存在 `<data>/eyes`，不在編輯目錄，也不寫進 XMP。
- 和 `feature/3.1-sidecar` 試合併（沒有真的合併）：衝突在 `desktop.py`、`ui_strings.json`、`qa-28.yml` 和三份紀錄，都是兩邊各加一段。
- 快捷鍵 Y、N、Shift+Y 已經用掉。
