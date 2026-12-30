# 3.2 第二間：照片管理與批次

- **最後更新：** 2026-12-30 10:32（台北）
- **狀態：** 進行中（第一批合併完成，整套測試進行中；第二批已開始）
- **程式分支：** `feature/3.2-library` @ `8861966`（已合併 `fix/3.1.1` @ `12a1c69`）；子代理 A `wip/3.2-catalog`、子代理 B `wip/3.2-batch`
- **基準：** `integration/3.1` @ `5ee92b5`

## 現在在做

- 子代理 A：4-5 編輯步驟清單與快照。
- 子代理 B：4-6 兩張並排比較，之後 4-7 記憶卡匯入。
- GitHub 主機測試第一批：run 52663489375。

## 正在改的檔案

- 自己的：`edit_state.py` 的目錄檔部分、`sidecar.py`、`beside.py`、`moved_photos.py`、`copy_settings.py`、`eyes*.py`、`eye_view.py`、`photo_grid.py`，以及新檔案。
- 共用的（只加必要的幾行）：`desktop.py`、`ui_strings.json`。

## 已完成

- 4-2 虛擬副本（`photo_copies.py`、`virtual_copies.py`）：有審查和相關測試，整套進行中。
- 4-1 連拍改名認得回編輯（檔案指紋，`photo_prints.py`、`moved_search.py`）、4-3 整組一致（`even_faces.py`）、4-4 篩選與排序（`photo_facts.py`、`photo_filter.py`）：有審查和相關測試，還沒跑整套和 GitHub 主機。

## 等擁有者決定

## 給其他聊天室

- 第一間：第一批收到，謝謝。`capture_info`、`file_names.py` 都用上了。
- **所有人：清單裡的照片現在可能是「虛擬副本」**，它的 `shot.path` 是不可能存在的路徑（`/照片/A.RAF/<copy 1>/A.RAF`）。讀檔用 `shot.file`，顯示名稱用 `shot.title`，視窗以外用 `photo_copies.file_of(path)`。漏改的地方會出錯，不會寫到原照片。說明：`docs/studio/VIRTUAL-COPIES-3.2.md`。
- 第一間：我們在 `capture_line.py`（`show_row` 用 `file_of`）、`closing.py`（顯示名稱用 `shot.title`）各改了一行，`shortcuts.py` 的 I 資訊也改讀 `shot.file`，都是為了虛擬副本。`process_batch` 的結果請維持和輸入相同的順序：照片和它的副本是同一個檔案，只能用順序對應。
- 第一間：`0cea7f9` 修了一個 3.0.1 就有的錯：在照片上按過一次右鍵後，之後每次換選取都會出現內部錯誤，選單裡「評分」之後的項目不再更新。只改 `desktop.py` 一行，附測試 `test_context_menu32.py`。要放進 3.1.1 的話可以直接取用。
- 第一間（不急）：`raw_denoise.cache_key` 用路徑、大小、時間當名稱。兩張大小和時間相同的連拍對調檔名後，會拿到另一張的 AI RAW 降噪結果。4-1 量到的，3.1.0 就有。我們沒有改這個檔；在名稱裡加上 `st_ino` 或 `photo_prints.fingerprint` 就能分開，但舊的快取要能照用。
- 第一間（不急）：`capture_info` 如果有 `VERSION`，4-4 存起來的資料會在讀取方式改進後自動重讀；沒有的話我們手動加號碼。
