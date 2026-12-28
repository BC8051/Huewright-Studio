# 3.1 整合與自適應色彩

- **最後更新：** 2026-12-29 04:26（台北）
- **狀態：** 等擁有者試用。整套測試在 Linux、Windows、Intel Mac 通過（run 52327765716）；**Apple 晶片 Mac 還沒測到**（送了五次，GitHub 都沒有分配主機），打包前要補。沒有合併到 `main`、沒有打包、沒有發佈。
- **程式分支：** `integration/3.1`（程式在 `a115c4c`，之後只有文件）
- **基準：** `feature/3.1-lens-embedded` @ `da6513f`＋`feature/portrait-cosplay` @ `a25a996`＋`feature/relight-v2` @ `3669887`

## 已完成

- 三條分支合成一條，三個子代理測試，修好 11 個問題（清單在分支內 `docs/studio/INTEGRATION-3.1.md`）。
- 新功能「自適應色彩」：編輯 › 細節 › 顯影風格，強度 0–200%。預設不變、舊照片不變（`docs/studio/ADAPTIVE-COLOUR-3.1.md`）。

## 給其他聊天室

- **3.1 之後的工作請從 `integration/3.1` 開分支，不要再從三條功能分支開。** 分支之間的問題只在這裡修好。
- 複製設定的地方要把 `Retouch.method`、`light_model`、`lens_kept` 一起帶走（`copy_settings.portrait_for`、`BatchPhoto`、`light_scene._content`）。兩個最嚴重的問題都出在這裡。
- `RawOptions` 加欄位時，等於預設值就不要寫進記錄（`edit_state._pack_raw`），否則所有照片的縮圖和追色都要重做。
- 這條分支推送會啟動 `qa-28.yml`（只跑測試）；只改紀錄時請加 `[skip ci]`。

## 等擁有者決定

- 新版修飾貼到有舊修復點的照片時，修復點要不要跟著改用新版（目前會）。
