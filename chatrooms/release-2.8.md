# 3.0.0 已發佈（原 2.8.0 發佈準備）

- **最後更新：** 2026-12-27 09:53（台北）
- **狀態：** **3.0.0 · Build 30000 已公開（擁有者 12-27 09:50 按下 Publish）。** 標籤 `v3.0.0` = `5e4ebb8`，四個附件核對過、可下載。`main` @ `b65ef68` 只換了三語 README 與 `docs/readme/3.0/`（擁有者 09:51 同意），程式碼沒動。之後的開發請以 `v3.0.0` 為基準。
- **程式分支：** `wip/integrate-2.8` 與 `release/3.0.0` 都在 `5e4ebb8`；打包 run 51971691108、測試 run 51971693911 在四個平台都通過。詳見專案文件 `claude/Huewright_3.0_發佈準備_2026-12-26.md`。
- **測試：** `qa-28.yml` 只跑測試、不打包；推送到 `wip/integrate-2.8` 就會啟動，新的推送會取消正在跑的那一輪。
- **請不要推送 `wip/integrate-2.8` 和 `release/3.0.0`。** 3.0.0 已公開，**任何分支都不要再推送帶 `[release-30]` 的提交**，也不要移動標籤 `v3.0.0`。

## 12-26 的改動（已合併，其他聊天室開工前請先併入）

- **經典工作區已移除**（擁有者 10:02）：`workspace.py` 沒有 `MODES`／`DEFAULT_MODE`；`MainWindow` 沒有 `workspace_mode`、`_set_workspace_mode`、`mode_switch`、`mode_actions`、`model_library_button`。假設 2.4 版面的測試改成設定 `workspace/simple/folders`。
- **版本與檔名**：`RELEASE-2.8.0*.md` → `RELEASE-3.0.0*.md`，`docs/readme/2.8` → `docs/readme/3.0`，`release-28.yml` → `release-30.yml`；顯影風格「2.8 之前」→「3.0 之前」（存檔值仍是 `camera`）。
- **移除工具**：筆刷畫一圈就選取圈內（`removal.encircled`），路人移除與物件分頁都有。
- **四個 agent 深度審核**：修正 16 項，另補修 8 項；待擁有者決定的事項在專案文件 `claude/Huewright_3.0_深度審核與待決定事項_2026-12-26.md`。
- **新增使用者看得到的文字時**，請跑 `test_edit_qa28.Messages` 與 `test_languages28`：每一句都要有英文與簡體，拼接的片段要登記在該測試的 `PIECES`。
- **12:00 之後（擁有者的決定）**：
  - 修復（LaMa）改在自己的工作線 `MainWindow.repair_pool` 跑，換照片或換頁不再取消，算完套用到原本那張（`_prepare_repair` 的 `as_asked()`、`RemovalPanel.detached`）。請不要再把修復排進 `preview_pool`。
  - RAW 旁邊的 XMP 比編輯目錄的記錄新而且內容不同時會詢問（`adobe.later_sidecar_settings`、`MainWindow._tell_sidecar`）。`EditSettings` 是以物件本身比較，要比內容請用 `says_the_same`。
  - 照片邊緣算成圈的一部分（`removal.close_along_edge`）；「已套用區域」按 Delete 刪掉修復；仿製來源保留；工具搜尋改用右緣按鈕的名稱；`i18n.listed`。
  - 色彩：`color.lab_to_rgb` 的兩個寬容值刻意不同（判斷 1e-4、拉回 1e-6），`tests/test_gamut30.py`。動到色域的分支請先併入。
  - Windows 測試機「Smooth drag measurements」步驟的 Segmentation fault（六輪三次）：是量測腳本在視窗還開著時用 `os._exit` 結束造成的，不是編輯程式當掉。腳本已改用 `desktop._end_process`。其他腳本若要在視窗開著時結束行程，請用同一個函式。
- **18:20 之後（擁有者決定 12-25 總報告的五項都做）**：
  - 開檔、選資料夾、存檔一律經過 `tone_relay/file_dialogs.py`（名稱與回傳值和 `QFileDialog` 的靜態函式相同）。**請不要再直接呼叫 `QFileDialog.get…`**，否則「使用 Huewright 自己的檔案視窗」的設定管不到。
  - 單一視窗：`tone_relay/one_window.py`，`desktop.main` 在建立視窗前先問；`TONERELAY_STARTUP_CHECK` 時不啟用。
  - 編輯目錄每日備份：`EditStore.backup()`（`catalog-backups`，保留 5 份）；修復時 `_refill` 從備份補回。
  - `save_raw_sidecar(source, state, history)`：被取代的 XMP 存進 `xmp-history.sqlite3`（`tone_relay/xmp_history.py`），不再留 `.bak`。
  - 檔案被別的程式改過的照片：`_offer_changed`／`_apply_changed`，測試用 `_ask_changed` 當接縫。
- **測試時要注意（20:41 之後）**：
  - 單元測試分批執行時會設 `HUEWRIGHT_MODAL_LIMIT=600`：程式的詢問視窗（經 `i18n.exec_localized`）沒人回答超過 10 分鐘會被取消，並在紀錄寫一行 `UNANSWERED MODAL WINDOW …`；流程會把它列成註記。新增會跳出詢問的功能時，請替既有測試補上替身（今天 `_ask_changed` 沒補，卡住一批 25 分鐘）。
  - 分批的指令多了 `-X faulthandler`；某一批沒有報告就結束時，紀錄會有 `ended with code N without a report` 和最後 40 行。
  - 測試用的照片若大小相同又在同一瞬間寫出，在 Windows 上檔案時間可能完全相同，會被「改名照片」的偵測當成同一張。
- 帳本：`TASK_STATUS.json` 的 `release_30`。

## 12-25 深度測試與修正（已合併）

- 13 組測試、135 項紀錄：當機與存檔、匯入匯出、編輯操作、AI 遮罩、人像、塑形、修復、追色、光影、舊名清理。總表在專案文件 `claude/Huewright_2.8_深度測試總報告_2026-12-25.md`。
- AI 遮罩換了模型：場景用 EoMT Small、主體用 BiRefNet Lite（都隨程式附上，授權可散布）。
- 追色：同一張照片的參考自動走精準追色；批次匯出「匯出前追色」維持勾選，已個別追色的照片保留原設定。
- 照片改名或搬移後可以認回編輯（每次詢問／一律套用／不套用）。
- 使用者看得到的資料夾改名為 Huewright，首次啟動自動複製，舊資料夾保留。
- **從舊分支開工的聊天室請先併入 `wip/integrate-2.8`**；動到 `desktop.py`、`imaging.py`、`edit_state.py`、`batch.py` 的分支幾乎一定會衝突。
- 帳本：`TASK_STATUS.json` 的 `qa_round_28`。
- 光影重做記為「打光第 2 版」，這一版不做。

## ⚠️ Windows：開檔案視窗時閃退（12-25 00:15 回報，`0a95a97`）

- 擁有者的記錄：原生檔案視窗開著時，Windows 自己的執行緒丟出 910 次已被接住的 COM 例外（`0x8001010e`），`faulthandler.enable(all_threads=True)` 每次都在沒有鎖的情況下讀所有 Python 執行緒的堆疊，程式隨後結束。原因屬「很可能」，待事件檢視器紀錄確認。
- 修正：Windows 上改 `all_threads=False`，另用 `SetUnhandledExceptionFilter` 在真正當機時（持有鎖）寫出所有執行緒。**其他分支在 Windows 上也有同樣風險，請併入 `0a95a97`。**
- 帳本：`windows_dialog_crash_28`。

## 12-24 深夜新增（`f9fb720`，擁有者 23:03–23:11 的要求，全部比照 Lightroom）

- **遮罩即時預覽**：拉線性／放射漸層時範圍與效果即時顯示；畫完直接拖照片上的控制點調整。
- **遮罩加減**：遮罩可再「加入／減去／相交」筆刷、漸層或 AI 選取；新增筆刷遮罩。資料在 `imaging.LightMask.parts`／`strokes`、`MaskPart`；`coverage(operand=)` 一律經 `matte_inputs` 取得。
- **匯出**：選多張時「匯出…」就是輸出所選。
- **示波圖／直方圖**：拖滑桿時即時更新。
- **「暈影」改名「暗角」**。
- 帳本：`TASK_STATUS.json` 的 `lightroom_parity_28`。其他分支若動到遮罩面板、`LightMask` 或 `_start_live_preview`，合併時請留意。

## ⚠️ 給所有聊天室：放到背景後回來轉圈圈當機（21:04 修正，`3439315`）

- 擁有者 20:34 回報：App 放到背景一陣子，回來就轉圈圈、不會恢復。
- 原因：`tone_relay/ui_watch.py` 用計時器反覆呼叫 `faulthandler.dump_traceback_later`。在 macOS 上它的看門狗執行緒可能永遠卡住，介面執行緒下一次呼叫時就永遠等它。背景時 App Nap 延後計時器，才會觸發。
- 修正在 `release/2.8.0`（`3439315`，測試修正 `45d2a63`）：改用 `ui_watch.Watchdog`，不再呼叫 faulthandler 的看門狗。
- **`trial/huewright-2.5`、`feature/film-frame-crop-2.8` 仍有這個問題，下次建置前請先併入 `45d2a63`（或更新的 `c066100`）。** 程式裡任何地方都不要再用 `faulthandler.dump_traceback_later`（`faulthandler.enable` 可以）。
- 帳本：`TASK_STATUS.json` 的 `stall_watch_hang_28`（含掃描時發現、還沒處理的幾項）。

## 做了什麼

- 修正：按 Delete（或從清單移除、被篩選掉）後跳回第一張；現在停在下一張，沒有下一張就停在前一張。`desktop.py` 的 `_display_photos`、`_neighbour_row`，測試 `tests/test_delete_next28.py`。
- 介面補齊約 85 條漏翻的英文與簡體中文，測試 `tests/test_languages28.py`。編輯面板的區段標題現在是整句翻譯（`panel_widgets.Fold`）。
- 三語的發佈說明、更新記錄、安裝說明、使用教學與 2.8 截圖。
- 帳本：`TASK_STATUS.json` 的 `release_28`。

## 給其他聊天室

- **擁有者 19:47 決定：底片自動裁切與自動拉直（`feature/film-frame-crop-2.8` @ `8e91593`）先不放進 2.8.0。** 功能留在 `trial/huewright-2.5`。之後要接到 2.8.0 的修改上時，`crop_tool.py` 會有一處衝突（Upright 的「關閉」改成「不校正」），三個帳本檔也會衝突。
- **擁有者 19:47 決定：顯影風格的預設維持「標準」**（`look_tone_28` 的待決事項結案，不用改程式）。
- 新的介面文字要同時加 `en` 與 `zh-Hans`，否則 `test_languages28` 會擋下。英文勾選框請控制在約 40 個字母內，太長會把面板撐寬、切掉滑桿。
