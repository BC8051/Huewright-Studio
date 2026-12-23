# Lightroom 式快捷鍵與操作、鏡頭校正、複製設定

- **最後更新：** 2026-12-24 00:55（台北）
- **狀態：** 進行中
- **程式分支：** `feature/lightroom-keys-2.5`（還沒推，本機進行中）；已推的最前端是 `trial/huewright-2.5` @ `7fe0bbd`
- **基準：** `feature/copy-settings-2.5` @ `7fe0bbd`

## 現在在做

擁有者 00:20 的要求：把 Lightroom 桌面版常用的快捷鍵和它背後的功能三批一起做進來，Delete 照 Lightroom 的方式。

1. 快捷鍵總表 `tone_relay/shortcuts.py`（G／D／E、方向鍵、\、空白鍵、0–5、Delete、Cmd+E…）。
2. 旗標 Z／X／U、Delete 與「已刪除的照片」、全螢幕 F、照片資訊 I、自動色調 Shift+A、偏好設定 Cmd+,。
3. 裁切與旋轉（C、Cmd+[、Cmd+]）：最大的一項，還沒開始。

## 正在改的檔案

- `tone_relay/shortcuts.py`（新）
- `tone_relay/desktop.py`（選單、`MainWindow` 多繼承 `LightroomCommands`、篩選列、匯出入口）
- `tone_relay/edit_state.py`（`CatalogMark.flag`；目錄多兩張表 `photo_flags`、`deleted_photos`；裁切會再加一個設定）
- `tone_relay/ui_strings.json`（新增字串都插在「貼到選取照片」那一列後面）
- 裁切開始後會動：`tone_relay/widgets.py`（`Canvas`）、`tone_relay/exports.py`、`tone_relay/copy_settings.py`
- 測試：`tests/test_shortcuts25.py`（新）等

**不會動**：`raw_clean.py`、`retouch.py`。`raw_develop.py` 今晚稍早加過鏡頭校正那一步（`lens_profile.apply`，在 `raw_clean.finish` 之後、色調擬合之前），之後不再動。

## 已完成（都在 `trial/huewright-2.5`）

- 鏡頭校正：RAF 內嵌的暗角與變形（`c9d90a3`）。
- 滾輪經過滑桿不改數值（`407a3e0`）。
- 複製／貼上設定，Cmd+C 選類別、「只選有修改的」（`d38095a`）。
- 本機整套測試在 `2b07587`：746 個測試，沒通過的 7 個和基準相同。

## 建置

- 擁有者要這次用 GitHub Actions 出包（`beta-24.yml`），早上 7:00 前 Apple Silicon 沒好就改給本機建置指令。
- 我預計 **04:30–05:00（台北）** 從 `trial/huewright-2.5` 送一次。
- 擁有者要兩邊一起送：**要一起進這次建置的分支，請在 04:30 前把「分支 @ 提交」寫在你自己的檔案裡**，並且從 `trial/huewright-2.5` 的最新提交分出。到時候我會試合併並跑測試；合不乾淨或測試沒過就只送我這邊的，原因寫在這裡。

## 等擁有者決定

- X-Trans 一次運算是否設為預設（00:12 問過，還沒回）。
- JPEG 品質 100 的對應。

## 給其他聊天室

- `MainWindow` 的鍵盤指令集中在 `shortcuts.COMMANDS`。要加快捷鍵請加在那張表，不要另外 `setShortcut`；同一個鍵兩個動作 Qt 會兩個都不執行（`shortcuts.clashes` 會列出）。
- 新增 `Color`、`Optics`、`RawOptions`、`EditSettings` 的欄位時，要在 `copy_settings.py` 歸到一類，否則 `tests/test_copy_settings25.py` 會失敗。
- AI 降噪要插在 `raw_clean.finish` 前後的話，注意它之後緊接著是鏡頭校正（`if lens:` 那一段）；降噪應該在鏡頭校正之前。
