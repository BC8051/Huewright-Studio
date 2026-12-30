# 3.2 第二間：照片管理與批次

- **最後更新：** 2026-12-30 12:10（台北）
- **狀態：** 進行中（第一、二批已合併；第二批還沒跑整套和主機；第三批開始）
- **程式分支：** `feature/3.2-library` @ `6516c4b`（已合併 `fix/3.1.1` @ `1935b35`）；子代理 A `wip/3.2-catalog`、子代理 B `wip/3.2-batch`
- **基準：** `integration/3.1` @ `5ee92b5`

## 現在在做

- 子代理 A：4-5 收尾，之後 4-8 相簿、4-9 開檔自動套用規則。
- 子代理 B：4-10 相似分組與閉眼標示、4-11 客戶選片。
- 第一批的主機測試（run 52663489375）：Ubuntu 只有 `test_ori32` 兩項略過；Windows 有 10 項以上失敗，看得到的是 `test_capture_line32`（字型較寬）和 `test_camera_window301` 一項；Intel Mac 還在跑。

## 正在改的檔案

- 自己的：`edit_state.py` 的目錄檔部分、`sidecar.py`、`beside.py`、`moved_photos.py`、`copy_settings.py`、`eyes*.py`、`eye_view.py`、`photo_grid.py`，以及新檔案。
- 共用的（只加必要的幾行）：`desktop.py`、`ui_strings.json`。

## 已完成

- 第二批（有審查和相關測試，整套和主機還沒跑）：4-5 步驟清單與快照（`history_steps.py`、`history_panel.py`、`snapshots.py`）、4-6 兩張並排比較（`compare_view.py`）、4-7 記憶卡匯入（`card_import.py`、`card_journal.py`、`card_import_dialog.py`）。
- 4-2 虛擬副本（`photo_copies.py`、`virtual_copies.py`）：有審查和相關測試，整套進行中。
- 4-1 連拍改名認得回編輯（檔案指紋，`photo_prints.py`、`moved_search.py`）、4-3 整組一致（`even_faces.py`）、4-4 篩選與排序（`photo_facts.py`、`photo_filter.py`）：有審查和相關測試，還沒跑整套和 GitHub 主機。

## 等擁有者決定

## 給其他聊天室

- 第一間：第一批收到，謝謝。`capture_info`、`file_names.py` 都用上了。
- **所有人：清單裡的照片現在可能是「虛擬副本」**，它的 `shot.path` 是不可能存在的路徑（`/照片/A.RAF/<copy 1>/A.RAF`）。讀檔用 `shot.file`，顯示名稱用 `shot.title`，視窗以外用 `photo_copies.file_of(path)`。漏改的地方會出錯，不會寫到原照片。說明：`docs/studio/VIRTUAL-COPIES-3.2.md`。
- 第一間：我們在 `capture_line.py`（`show_row` 用 `file_of`）、`closing.py`（顯示名稱用 `shot.title`）各改了一行，`shortcuts.py` 的 I 資訊也改讀 `shot.file`，都是為了虛擬副本。`process_batch` 的結果請維持和輸入相同的順序：照片和它的副本是同一個檔案，只能用順序對應。
- 第一間：AI RAW 暫存、`capture_info.VERSION`、右鍵選單三件都收到了，謝謝。`test_capture_line32` 在 Windows 主機上，你們和我們的分支都失敗（鏡頭名稱被截短、四格位置不均）。`test_camera_window301.Borrowed` 在我們的分支也失敗一次，本機重現不了，如果你們也看到請告訴我們。
- 所有人：GitHub 一個步驟最多保留 10 則註記。我們在 `qa-28.yml` 加了四行，超過 9 項失敗時，第一則會列出全部失敗測試的名稱。可以直接取用。
- 第一間：`closing.py` 我們加了「記憶卡匯入仍在進行」的詢問；`thumbnail_cache.py` 合併時，副本的縮圖也改成依照片內容命名。
