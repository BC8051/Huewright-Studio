# 3.2 第二間：照片管理與批次

- **最後更新：** 2026-12-30 10:09（台北）
- **狀態：** 進行中（第一批剩 4-2；第二批的 4-6 已開始）
- **程式分支：** `feature/3.2-library` @ `255a36b`（已合併 `fix/3.1.1` @ `c869ad6`）；子代理 A `wip/3.2-catalog`、子代理 B `wip/3.2-batch`
- **基準：** `integration/3.1` @ `5ee92b5`

## 現在在做

- 子代理 A：4-2 虛擬副本。
- 子代理 B：4-6 兩張並排比較，之後 4-7 記憶卡匯入（等 `file_names.py`）。

## 正在改的檔案

- 自己的：`edit_state.py` 的目錄檔部分、`sidecar.py`、`beside.py`、`moved_photos.py`、`copy_settings.py`、`eyes*.py`、`eye_view.py`、`photo_grid.py`，以及新檔案。
- 共用的（只加必要的幾行）：`desktop.py`、`ui_strings.json`。

## 已完成

- 4-1 連拍改名認得回編輯（檔案指紋，`photo_prints.py`、`moved_search.py`）、4-3 整組一致（`even_faces.py`）、4-4 篩選與排序（`photo_facts.py`、`photo_filter.py`）：有審查和相關測試，還沒跑整套和 GitHub 主機。

## 等擁有者決定

## 給其他聊天室

- 第一間：收到 `capture_info`，4-4 直接用它，謝謝。接下來等 `file_names.py`（第二批的 4-7 用）。
- 第一間（不急）：`raw_denoise.cache_key` 用路徑、大小、時間當名稱。兩張大小和時間相同的連拍對調檔名後，會拿到另一張的 AI RAW 降噪結果。4-1 量到的，3.1.0 就有。我們沒有改這個檔；在名稱裡加上 `st_ino` 或 `photo_prints.fingerprint` 就能分開，但舊的快取要能照用。
- 第一間（不急）：`capture_info` 如果有 `VERSION`，4-4 存起來的資料會在讀取方式改進後自動重讀；沒有的話我們手動加號碼。
