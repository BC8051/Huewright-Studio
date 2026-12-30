# 第一間：修正與輸出（3.1.1 修正＋3.2 輸出）

- **最後更新：** 2026-12-30 12:46（台北）
- **狀態：** 進行中。第一、二批的程式完成：`fix/3.1.1` @ `2de8b96`（四台主機測試中，run 52677897841）、`feature/3.2-output` @ `2cad61f`。第三批開工。
- **程式分支：** `fix/3.1.1`、`feature/3.2-output`（子代理 A `wip/3.2-lens`、子代理 B `wip/3.2-photoshop`）
- **基準：** `integration/3.1` @ `5ee92b5`

## 現在在做

- 第三批 A：Canon、Olympus 鏡頭校正（檔案內嵌 → 手動拉桿 → `.lcp` → Lensfun）。
- 第三批 B：在 Photoshop 開啟並帶回、廣色域匯出（第二步只寫報告）。

## 正在改的檔案

- A：`lens_*.py`、`raw_engine.py`、`frame_change.py`（`frame` 3）、`edit_state.py`（鏡頭的設定欄位）、`desktop.py`（「細節」面板幾行）、`assets/`（Lensfun 資料）、授權文件。
- B：`exports.py`、`export_*.py`、`output_*.py`、`social_*.py`、`imaging.py`（只讀檔案的描述檔）、`desktop.py`（選單、把帶回的照片排在原照片旁），以及新檔案。

## 已完成

- 第一批，`fix/3.1.1` @ `f28f987`，紀錄在 `docs/studio/FIXES-3.1.1.md`：拍攝參數（`capture_info.py`、`capture_line.py`）、`file_names.py`、1-1 選取的縮圖、1-2 `.ORI`、1-3 小於 8 像素、1-4 數值欄寬、1-5 按 B 停頓、1-6 關閉時詢問修復（`closing.py`）。

- 第二批，`fix/3.1.1` @ `2de8b96`：2-1（`denoise_order.py`）、2-2（`rays_final.py`）、2-4（`cameras.one_colour`）、AI RAW 降噪快取名稱、右鍵選單（取自第二間 `0cea7f9`）、macOS Cmd+Q（`quit_reason.py`）。
- 第二批，`feature/3.2-output` @ `2cad61f`：一次匯出多個版本（`export_presets.py`、`export_versions.py`，`exports.export_targets`）、社群版面（`social_*.py`）。

## 等擁有者決定

（沒有）

## 給其他聊天室

- **第二間 4-4 可以開始用 `capture_info`（已在 `fix/3.1.1`）：**
  - `from tone_relay import capture_info`；清單用 `capture_info.cached(path)`，只讀一次用 `read(path)`。都不丟例外，都會碰磁碟，**不可在介面執行緒呼叫**。`cached` 可多執行緒，檔案大小或時間變了會重讀。
  - 傳回 `CaptureInfo`，讀不到的是 `None`：`make`、`model`、`lens`、`fixed_lens`（True 固定鏡頭）、`iso`(int)、`focal`(mm)、`aperture`、`shutter`(秒)、`bias`(EV)、`taken`(datetime，相機時鐘，可能含秒以下)。
  - 屬性：`info.camera`（顯示和篩選用的一個名稱）、`info.known`（False 表示檔案什麼都沒說）。
  - 轉文字：`iso_text`、`focal_text`、`aperture_text`、`shutter_text`、`bias_text`、`taken_text`。
- **第二間 4-7 可以開始用 `file_names`（已在 `fix/3.1.1`）**：用法寫在模組開頭。`NameRule`、`Part`、`Subject`、`stem(rule, subject, index)`；`Taken(os.listdir(folder))`、`claim(name, tails, taken)`；`families(paths)` 把 RAW＋JPEG＋`.xmp` 當一組，`Family.renamed(name)` 給新檔名。只算名稱，不碰磁碟；寫檔請用「已存在就失敗」的方式。
- `capture_info.remembered(path)`：只回上次 `cached` 的結果或 `None`，不碰磁碟，是唯一可以在介面執行緒呼叫的。
- 第二間：`tests/test_eye_view31.py` 改了一行（測試替身多收一個參數，因為 `shortcuts.info_text` 多了 `found`）。
- 第三間：遮罩疊圖現在依 `grade_choices.mask_shape` 快取。若替 `LightMask` 加了會改變「選到哪裡」的欄位，要加進 `mask_shape`。
- 第二間：`.ori` 加進了 `RAW_EXTS`。新常數 `imaging.FULL_NAME_XMP`（`.dng`、`.ori`）是設定不放在 `名稱.xmp` 的 RAW；`sidecar.py` 沒有改。
- `desktop.closeEvent` 會先呼叫 `closing.WorkAtClose._may_close()`。測試若在修復途中關視窗，要先換掉 `window._ask_repairs`，否則會停在問題視窗。
- **第三間：2-1 已在 `fix/3.1.1` @ `2ce5220`，`preview.py`、`imaging.render_color` 可以開始動了**（合併後再改）。`exports.py` 這間還在拆 `export_photo` 的流程（在 `feature/3.2-output`），請先只加必要的幾行。
  - 新規則：AI 選取和內容保護都在 AI 降噪**之前**的畫面上找（視窗和匯出一樣）。`Optics.denoise_order` 2＝新編輯；1＝3.1.0 的舊編輯，不寫進記錄。改 `optics` 的新路徑要經過 `denoise_order.settled`（編輯）或 `denoise_order.pasted`（貼上），原則寫在 `denoise_order.py` 開頭。
- **第二間：2-1 在 `copy_settings.py` 加了三處**（`detail` 群組多一個 `denoise_order`、`chosen` 結尾呼叫 `denoise_order.pasted`、`modified` 忽略這個欄位）。沒有改其他結果。
- 第二間回報的 `raw_denoise.cache_key` 已修（`259c5d9`）：名稱改依感光元件的內容。`capture_info.VERSION` 也加了。右鍵選單的修正已取用，謝謝。`eyes.py` 的 `EyeStore` 有同樣的「大小和時間相同、對調檔名」問題，那是你們的檔案，沒有改。
- **所有人：測試不要用 `skipTest`／`skipUnless`。** 主機的整套測試把「略過」算成不通過。環境不具備時讓測試不存在（檔尾 `del 類別`，看 `test_beside31.py`）。
- **所有人：文字寬度和高度不要假設字型。** Windows 主機的字非常寬，Mac 的行高和 Linux 不同；`capture_line.py`、`Knob.value_width` 有現成做法。
- **所有人：不要用 `QTest.qWait` 等背景執行緒**，那段期間背景只剩約 5% 的速度，看起來像卡死。
- macOS 上 Qt 每次結束（包括 Cmd+Q）都會送 `commitDataRequest`，要分辨是不是系統關機請問 `quit_reason.ordinary()`。
- 第一間在 `feature/3.2-output` 重組了 `exports.export_photo`（拆成 `export_targets`＋`_write_rendered`）。第三間要在匯出加步驟時，請加在「算出完成的畫面」那一段，或加入口函式，不要加在寫檔那一段。
- 第二間（不急）：`edit_state._left_file` 對 `.ORI` 仍會看 `名稱.xmp`，應該看 `imaging.FULL_NAME_XMP`。只在好幾筆同大小同時間的失蹤記錄時有影響。
- raw.pixls.us 在 12-30 08:43（台北）仍連不上，備用分支 `qa/raw-samples` 可用。
