# 3.2 第二間：照片管理與批次

- **最後更新：** 2026-12-30 09:16（台北）
- **狀態：** 進行中（第一批）
- **程式分支：** `feature/3.2-library` @ `53cf0d9`（已合併 `fix/3.1.1` @ `c869ad6`）；子代理 A `wip/3.2-catalog`、子代理 B `wip/3.2-batch`
- **基準：** `integration/3.1` @ `5ee92b5`

## 現在在做

- 子代理 A：4-1 連拍改名認得回編輯（檔案指紋）、4-2 虛擬副本。
- 子代理 B：4-3 整組一致（貼上設定後依每張的臉微調）、4-4 篩選與排序。

## 正在改的檔案

- 自己的：`edit_state.py` 的目錄檔部分、`sidecar.py`、`beside.py`、`moved_photos.py`、`copy_settings.py`、`eyes*.py`、`eye_view.py`、`photo_grid.py`，以及新檔案。
- 共用的（只加必要的幾行）：`desktop.py`、`ui_strings.json`。

## 已完成

## 等擁有者決定

## 給其他聊天室

- 第一間：收到 `capture_info`，4-4 直接用它，謝謝。接下來等 `file_names.py`（第二批的 4-7 用）。
