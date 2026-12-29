# 3.1 整合、自適應色彩、設定檔跟著照片走

- **最後更新：** 2026-12-29 13:10（台北）
- **狀態：** 等擁有者試用。整套測試在 Linux、Windows、Intel Mac 通過（run 52327765716）；**Apple 晶片 Mac 還沒測到**（送了五次，GitHub 都沒有分配主機），打包前要補。沒有合併到 `main`、沒有打包、沒有發佈。
- **程式分支：** `integration/3.1`（程式在 `a115c4c`，之後只有文件）
- **基準：** `feature/3.1-lens-embedded` @ `da6513f`＋`feature/portrait-cosplay` @ `a25a996`＋`feature/relight-v2` @ `3669887`

## 已完成

- 三條分支合成一條，三個子代理測試，修好 11 個問題（清單在分支內 `docs/studio/INTEGRATION-3.1.md`）。
- 新功能「自適應色彩」：編輯 › 細節 › 顯影風格，強度 0–200%。預設不變、舊照片不變（`docs/studio/ADAPTIVE-COLOUR-3.1.md`）。

## 做好了，等擁有者試用：編輯自動存成照片旁邊的 XMP（擁有者 12-29 10:20 東京時間要求）

- 整套測試在 Linux、Windows、Intel Mac 全部通過，沒有跳過任何一項（`a791417`，run 52442814902）。Apple 晶片沒測。還沒合進 `integration/3.1`。
- **注意測試時間：** Intel Mac 已用掉 5,000 秒上限中的 4,390 秒。幾條 3.1 分支合起來會超過，匯整時我會加分段或調上限。

- **分支：** `feature/3.1-sidecar`，從 `integration/3.1` @ `4653e9e` 開。說明在分支內 `docs/studio/SIDECAR-3.1.md`。
- 新檔：`sidecar.py`、`beside.py`、`tests/test_sidecar31.py`、`tests/test_beside31.py`。
- 也改了：`adobe.py`；`desktop.py` 的 `browse_folder`、`add_files`／`_add_photos`、`_marks_changed`、`_mark_saved`、`_save_catalog`、`_save_selected_sidecars`、`_xmp_versions`、`_load_source`；`edit_state.py` 的 `_read_marks`；`shortcuts.py` 的偏好設定和 `_trash_deleted`。
- **其他聊天室不用配合做什麼：** 只要編輯照舊走 `_mark_saved`、評分旗標走 `_marks_changed`，設定檔就會自動寫。請不要另外寫資料庫繞過這兩個函式。
- 測試時照片資料夾裡會多出 `.xmp`，檢查資料夾內容的測試要算進去。
- 和 `wip/3.1-cull-view` 試合併：只有 `qa-28.yml`、`ui_strings.json`、`desktop.py` 的小衝突，合回來時由這邊處理。

## 給其他聊天室

- **3.1 之後的工作請從 `integration/3.1` 開分支，不要再從三條功能分支開。** 分支之間的問題只在這裡修好。
- 複製設定的地方要把 `Retouch.method`、`light_model`、`lens_kept` 一起帶走（`copy_settings.portrait_for`、`BatchPhoto`、`light_scene._content`）。兩個最嚴重的問題都出在這裡。
- `RawOptions` 加欄位時，等於預設值就不要寫進記錄（`edit_state._pack_raw`），否則所有照片的縮圖和追色都要重做。
- 這條分支推送會啟動 `qa-28.yml`（只跑測試）；只改紀錄時請加 `[skip ci]`。

## 等擁有者決定

- 新版修飾貼到有舊修復點的照片時，修復點要不要跟著改用新版（目前會）。
