# 2.8.0 發佈準備

- **最後更新：** 2026-12-24 22:22（台北）
- **狀態：** 重新建置中，只會產生草稿。擁有者 19:28：先不要發布。公開要等他明確同意。
- **程式分支：** `release/2.8.0` @ `45d2a63`（從 `trial/huewright-2.5` @ `5256c22` 分出），版本 `2.8.0 · Build 20810`
- **Actions：** run `51603162865`（`release-28.yml`）。前一次 `51590782355` 沒產出：Windows 一個新測試的時間寫法不穩（已修，只動測試），Apple Silicon 測試排不到主機。現在流程不再用 Apple Silicon 主機；Windows 與 Intel Mac 通過就建立 v2.8.0 草稿，Apple Silicon 由擁有者自己建置後加進草稿。**請不要推送 `release/2.8.0`，也不要重複啟動。**

## ⚠️ 給所有聊天室：放到背景後回來轉圈圈當機（21:04 修正，`3439315`）

- 擁有者 20:34 回報：App 放到背景一陣子，回來就轉圈圈、不會恢復。
- 原因：`tone_relay/ui_watch.py` 用計時器反覆呼叫 `faulthandler.dump_traceback_later`。在 macOS 上它的看門狗執行緒可能永遠卡住，介面執行緒下一次呼叫時就永遠等它。背景時 App Nap 延後計時器，才會觸發。
- 修正在 `release/2.8.0`（`3439315`，測試修正 `45d2a63`）：改用 `ui_watch.Watchdog`，不再呼叫 faulthandler 的看門狗。
- **`trial/huewright-2.5`、`feature/film-frame-crop-2.8` 仍有這個問題，下次建置前請先併入 `45d2a63`。** 程式裡任何地方都不要再用 `faulthandler.dump_traceback_later`（`faulthandler.enable` 可以）。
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
