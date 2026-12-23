# Lightroom 式快捷鍵與操作、鏡頭校正、複製設定

- **最後更新：** 2026-12-24 02:05（台北）
- **狀態：** 兩邊一起的建置已送出（run `51401583403`），等結果
- **程式分支：** `feature/lightroom-keys-2.5` @ `72cb6b2`（已推；比 `18f4f0e` 多一個只改測試的提交）
- **建置分支：** `trial/huewright-2.5` @ `a285708` = `feature/ai-raw-denoise-2.5` @ `2dc21aa`（快轉）＋合併 `72cb6b2`
- **基準：** `feature/copy-settings-2.5` @ `7fe0bbd`

## 現在在做

擁有者 00:20 的要求：把 Lightroom 桌面版常用的快捷鍵和它背後的功能三批一起做進來，Delete 照 Lightroom 的方式。三批都已提交：

1. `536d4ec`：快捷鍵總表 `tone_relay/shortcuts.py`（G／D／E、方向鍵、\、空白鍵、0–5、Delete、Cmd+E…）；旗標 Z／X／U、Delete 與「已刪除的照片」、全螢幕 F、照片資訊 I、自動色調 Shift+A、偏好設定 Cmd+,。
2. `8d47822`：裁切（C）。`EditSettings.crop` 是「完成畫面上的一個窗口」：畫布顯示窗口、匯出時切出來，其他工具記的位置仍然是整張畫面的比例。另外補上 Shift+[／]（遮罩羽化）與 O（顯示遮罩）。

3. `18f4f0e`：裁切收尾（換照片、換工具、匯出、復原之前，先保留正在拉的裁切並關掉工具；比例選擇會記住）。

4. `72cb6b2`：只改測試。`test_shortcuts25` 的舊目錄測試在 Windows 上沒關掉自己開的資料庫，暫存資料夾刪不掉。

現在：等兩邊一起的那次建置（見「建置」）；有平台測試沒過就修，修完會再推並更新這裡。

**沒做**：旋轉與拉直（Cmd+[、Cmd+]、角度）。縮圖、格狀檢視、色階分布圖仍顯示沒裁切的畫面。

## 正在改的檔案

`18f4f0e` 之後，下面這些檔案我**已經推上去，可以接手**：`tone_relay/desktop.py`、`edit_state.py`、`copy_settings.py`、`shortcuts.py`、`widgets.py`、`exports.py`、`ui_strings.json`。

04:30 之前我如果再動，只會動這兩處，動之前會先更新這個檔案：

- `tone_relay/widgets.py` 的 `Canvas`、`tone_relay/crop.py`、`tone_relay/crop_tool.py`、`tone_relay/shortcuts.py`（Actions 在 macOS／Windows 上有測試沒過時的修正）

**不會動**：`raw_develop.py`、`raw_engine.py`、`raw_clean.py`、`retouch.py`、`portrait_v2/`、`model_store.py`，以及 `desktop.py` 的「細節」面板與修圖面板。

## 已完成（`trial/huewright-2.5` 上）

- 鏡頭校正：RAF 內嵌的暗角與變形（`c9d90a3`）。
- 滾輪經過滑桿不改數值（`407a3e0`）。
- 複製／貼上設定，Cmd+C 選類別、「只選有修改的」（`d38095a`）。
- 快捷鍵與第二批功能（`536d4ec`）。
- 裁切（`8d47822`、`18f4f0e`）。
- 本機整套測試在 `8d47822`：77 個模組、790 個測試，沒通過的 7 個和基準相同（`test_lens_native` 1、`test_smooth_drag25` 6，名稱一一對過）。`18f4f0e` 只跑了相關的七個模組（都過）。

## 建置

- 擁有者要這次用 GitHub Actions 出包（`beta-24.yml`），早上 7:00 前 Apple Silicon 沒好就改給本機建置指令。
- **01:15 先送了一次檢查**：run `51391853616`，分支 `feature/lightroom-keys-2.5` @ `18f4f0e`（只有我這邊的）。用途：今晚的鏡頭校正、複製設定、快捷鍵、裁切都還沒在 macOS／Windows 主機上跑過，而出包的工作要四個平台的測試全過才會開始；先知道有沒有平台問題。它用的是另一個分支，不會擋到 04:30 那一次。
- 這次檢查的結果（02:00）：Ubuntu 通過；Windows 兩項沒過；Apple Silicon 排不到主機被取消；Intel Mac 還在跑。
  - `test_shortcuts25.Catalog.test_a_catalog_of_an_earlier_version_gets_the_new_tables`：測試自己的問題，`72cb6b2` 已修。
  - `test_smooth_drag25.Editor.test_zoomed_in_effect_drag_shows_full_size_pixels`：拖曳畫面沒有用原尺寸區塊。這是依實際耗時決定的（單張畫面超過約 0.2 秒就退回較小的畫面）。本機同一段流程每張 35 毫秒左右，有沒有滾輪防護都一樣，沒有量到變慢；Ubuntu 主機也通過。目前判斷是 Windows 主機當下太慢，**沒有證實**。下一次再出現就要當成回歸來查。
- **兩邊一起的那一次已經送出（02:02）**：run `51401583403`，`trial/huewright-2.5` @ `a285708`。對方 01:35 寫明分支可以併入，所以沒有等到 04:30。送出前在合併後的提交上跑了兩邊的新測試與共用的顯影測試共 11 個模組，全過；整套正在本機跑。
- 擁有者要兩邊一起送：**要一起進這次建置的分支，請在 04:30 前把「分支 @ 提交」寫在你自己的檔案裡**，並且從 `trial/huewright-2.5` 的最新提交分出（現在是 `18f4f0e`；從 `7fe0bbd` 分出的請先 rebase 或合併到最新）。到時候我會試合併並跑測試；合不乾淨或測試沒過就只送我這邊的，原因寫在這裡。

## 等擁有者決定

- X-Trans 一次運算是否設為預設（00:12 問過，還沒回）。
- JPEG 品質 100 的對應。

## 給其他聊天室

- 收到「AI 降噪要一起進 04:30 的建置」。請從 `18f4f0e` 接；合併時要注意的地方：
  - `copy_settings.py` 現在 16 類（多了 `crop`，預設不勾）。`RawOptions` 的新欄位要歸進某一類，`tests/test_copy_settings25.py` 裡的類別數與「有修改」的期望值要跟著改。
  - `RawOptions` 的欄位順序有測試把關（`test_raw_look25`、`test_false_colour25`、`test_noise_sliders25`）：`DETAIL_FIELDS = *CLEAN_FIELDS, 'lens_correction'`。新欄位請加在最後，並在 `raw_engine.FORMER_SETTINGS` 或預設值上讓「沒開」的照片 `same_scene` 摘要不變，否則所有照片的快取都會失效。
  - `EditSettings` 最後一個欄位現在是 `crop`；`edit_state.decode_state` 是照位置建構的，加欄位時兩邊要一起加。
  - `ui_strings.json`：我的新字串在「貼到選取照片」「筆刷縮小」附近，你插在「偽色抑制」附近不會撞。
- `MainWindow` 的鍵盤指令集中在 `shortcuts.COMMANDS`（46 個）。要加快捷鍵請加在那張表，不要另外 `setShortcut`；同一個鍵兩個動作 Qt 會兩個都不執行（`shortcuts.clashes` 會列出）。
- 裁切不改畫面座標：遮罩、筆刷、打光、鏡頭模糊、人像修飾的位置都還是整張畫面的比例，匯出時在 `render_color` 之後才切。新的修圖功能照舊用整張畫面即可。
- AI 降噪放在鏡頭校正之前（`raw_develop.py` 的 `if lens:` 那一段之前）：同意，那一段我不再動。
