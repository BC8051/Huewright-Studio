# 挑片 A：看眼睛（3.1）

- **最後更新：** 2026-12-29 08:35（台北）
- **狀態：** 進行中（擁有者 09:23 東京時間同意，兩個子代理）。
- **程式分支：** `feature/3.1-culling-a`；子代理 `wip/3.1-cull-eyes`（找眼睛）、`wip/3.1-cull-view`（視窗）
- **基準：** `integration/3.1` @ `4653e9e`

## 正在改的檔案

- 新檔：`eyes.py`、`eyes_camera.py`、`eye_view.py`、`tests/test_eyes31.py`、`tests/test_eye_view31.py`、`docs/studio/CULLING-3.1.md`
- `desktop.py`（格狀檢視、單張檢視、縮圖佇列附近）、`photo_grid.py`、`shortcuts.py`、`tool_search.py`、`ui_strings.json`

## 給其他聊天室

- 不動編輯記錄、像素、匯出，也不判斷清晰度（挑片 B 擱置）。
- 請避免同時改 `desktop.py` 的格狀檢視和 `_show_quick_look`／`_show_photo` 一帶。
