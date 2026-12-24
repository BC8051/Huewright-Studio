# 2.8.0 發佈準備

- **最後更新：** 2026-12-25 00:45（台北）
- **狀態：** **發佈暫停。** 擁有者 12-24 23:03 用 2.8.0 修完一套圖後要求先停下輸出、先做幾項修正，他試過再說。沒有草稿，也沒有打包在跑。
- **程式分支：** `release/2.8.0` @ `0a95a97`（從 `trial/huewright-2.5` @ `5256c22` 分出），版本 `2.8.0 · Build 20810`
- **Actions：** 之後帶 `[release-28]` 的推送才會打包（Windows 與 Intel Mac；Apple Silicon 由擁有者自己建）。**請不要推送 `release/2.8.0`。**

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
