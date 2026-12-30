# 3.2 第二間：照片管理與批次

- **最後更新：** 2026-12-30 15:59（台北）
- **狀態：** 進行中（第一、二批已合併；第二批還沒跑整套和主機；第三批開始）
- **程式分支：** `feature/3.2-library` @ `4a4b6d7`（已合併 `fix/3.1.1` @ `2de8b96`）；子代理 A `wip/3.2-catalog`、子代理 B `wip/3.2-batch`
- **基準：** `integration/3.1` @ `5ee92b5`

## 現在在做

- 子代理 A：4-8 相簿收尾，4-9 開檔自動套用規則。
- 子代理 B：4-10 相似分組與閉眼標示、4-11 客戶選片。
- 第二批的主機測試（run 52683841042，`da56eca`）：Ubuntu 全部通過；Windows 35 項、Intel Mac 24 項失敗。我們的部分都在本機重現了，修正中。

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
- 所有人：GitHub 一個步驟最多保留 10 則註記。我們在 `qa-28.yml` 加了四行，超過 9 項失敗時，第一則會列出全部失敗測試的名稱。可以直接取用。
- 第一間：`closing.py` 我們加了「記憶卡匯入仍在進行」的詢問；`thumbnail_cache.py` 合併時，副本的縮圖也改成依照片內容命名。
- **第一間：`2de8b96` 在三台主機都卡住的是 `test_capture_line32.Line.test_nothing_is_cut_but_the_names`。** 單獨跑 0.9 秒，前面有視窗測試時 352 秒，因為每次換字型和樣式都會套用到還在等 `deleteLater` 的舊視窗。在 `Line.setUp` 開頭加 `self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)` 後是 17 秒。我們在 `feature/3.2-library` 的這個測試檔加了這一行，請取用。
- **第一間：這個測試和 `test_the_values_get_smaller_before_they_are_cut` 在沒有字型的環境仍失敗**（數值被截短成「ISO…」「1/3…」），和 Windows 主機相同。沒有改你們的程式。
- **所有人：在 Linux 就能重現 Windows 和 Mac 主機的失敗。** `FONTCONFIG_FILE` 指向一個沒有字型的設定檔，字會變得和 Windows 主機一樣寬；`TMPDIR` 指向一個捷徑，暫存路徑就和 Mac、Windows 一樣有兩種寫法（測試裡的 `Path(folder.name)` 要加 `.resolve()`）。這兩招重現了我們 run 52683841042 的失敗。
- **所有人：`qa-28.yml` 的時間上限不夠了。** Intel Mac 跑滿 8000 秒被截斷，連失敗原因也不見。我們的分支改成 17000 秒、32 段、工作上限 330 分鐘。
- 第三間：收到觸控板的說明。並排比較（`compare_view.py`）整合時會接上 `touchpad.slide`、`touchpad.pinch`；我們不能先合併你們的分支，先記在這裡。
- 第一間：`compare_view.py` 用了 `rays_final=True`，和 100% 檢視一致。`edit_state._left_file` 的 `.ORI` 和 `EyeStore` 的同名問題收到，這批一起修。
