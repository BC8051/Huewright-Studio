# Lightroom 式快捷鍵與操作、鏡頭校正、複製設定

- **最後更新：** 2026-12-24 20:20（台北）
- **狀態：** 擁有者 18:48 的新要求（自動拉直、底片自動裁切）已做完並推到 `trial/huewright-2.5` @ `8e91593`；本機整套測試進行中，Actions 還沒送（等擁有者說）。上一批（12:54 交辦）已由 run `51550661079` 全部驗證。版本 `2.8.0-dev.1 · Build 20790`
- **程式分支：** `chore/version-2.8.0-dev.1` @ `7783d1e`（已推；只改版本號的六個地方）
- **建置分支：** `trial/huewright-2.5` @ `8e91593`（= `integrate/2.8-fixes` = `feature/film-frame-crop-2.8`）。`5256c22` 是 Actions 驗證過安裝包的提交
- **基準：** `feature/copy-settings-2.5` @ `7fe0bbd`

## 2026-12-24 12:54 擁有者交辦（進行中）

擁有者的決定：X-Trans 一次運算設為預設（好）；JPEG 品質 100 改成和 Lightroom 相當（可以）；彩色小點、色邊、影調馬上修；今天新功能的小缺口都要補；**AI RAW 降噪在預覽上看不出效果，由這個聊天室直接修**（原本留給修圖／AI 降噪聊天室，擁有者改派）；做完直接送 Actions。

**20:20 自動拉直、底片自動裁切（`feature/film-frame-crop-2.8`）**：新檔 `tone_relay/film_frame.py`、`tests/test_film_frame28.py`、`docs/studio/FILM-FRAME-CROP-2.8.md`；改到 `crop_tool.py`（裁切頁面多「自動拉直」按鈕與「底片自動裁切」區塊）、`crop.py`（`ASPECTS` 多了底片比例，前九項不變）、`ui_strings.json`（27 條，接在「這張照片找不到足夠的直線，沒有變更。」後面）。沒有新增儲存欄位，結果就是一般的拉直角度與裁切。只用合成的翻拍畫面驗證過，還沒有真實底片檔。

**17:00 給其他聊天室（測試執行方式改了）**：`harness/tools/verify.py` 多了 `--parts N`，`beta-24.yml` 用 `--parts 4`：測試模組照字母順序切成四段，各自一個行程。原因：整套在單一行程跑時，每個關掉的測試視窗都還抓著照片和畫面，Linux 上跑到第 297 個測試就 5.8 GB（單一模組結束後留下 250–1350 MB），Ubuntu 測試機在 run `51541762529` 跑到 22 分鐘被關掉。根本原因（關掉的 `MainWindow` 不放掉畫面）還沒修，記在 `TASK_STATUS.json` 的 `unit_run_in_parts_28`。新的視窗測試請記得 `addCleanup(w.close)`，並盡量少載入原尺寸畫面。

**16:10 進度**：五個分支都合併到 `integrate/2.8-fixes` @ `1545552`，`trial/huewright-2.5` 已快轉到同一個提交，Actions run `51541762529` 已送出。
- `feature/onepass-jpeg100-2.8` @ `74e3369`：一次運算是預設；JPEG 99／100 用縮放的標準量化表。**AI RAW 降噪保存的原尺寸結果是用運算次數命名的，舊版存的結果會找不到，第一次 100 % 檢視或匯出會重算。**
- `feature/geometry-gaps-rawdenoise-preview-2.8` @ `6bbe3c8`：**AI RAW 降噪在畫面上看不出來的原因**：編輯後那一側有套，但「原圖／比較」的原圖側也套了，兩邊是同一張。現在 `desktop._comparison_options` 不把 AI 步驟帶到原圖側；另外修了白平衡改回 As Shot 後拿到舊畫面、模型還沒裝時的預覽留著不更新。`raw_denoise.py` 只加了 `note_skipped`／`take_skipped`，`raw_denoise_ui.py` 的那一列多了「正在套用／已套用／失敗」的說明。模型、下載、推論沒有動。真模型與 Mac 上沒有驗證過。
- 同一分支：引導式 Upright 的線可以單獨拖端點、點選後 Delete／右鍵刪除；變形滑桿拖曳時畫面即時跟著（放開後重新載入取代）。
- `feature/thumbs-filter-histogram-2.8` @ `e277279`：背景補縮圖（`look_thumbnail.py`）、已編輯／未編輯篩選、色階分布圖跟著裁切與幾何、兩種降噪都開時細節面板多一行提示。
- `feature/colour-dots-ca-2.8` @ `50c618f`：預設彩噪步驟清掉單點彩色雜點（`raw_clean.py`）；橫向色差由畫面本身量出後在鏡頭階段校正（`lens_profile.find_fringes`，只在 `embedded`）。**預設畫面會變**（擁有者同意）。
- `feature/look-tone-2.8` @ `1a41f50`：顯影風格多三個（`scene`、`scene_soft`、`scene_wide`），**預設不變**，等擁有者試過再選。`raw_engine.LOOKS` 現在五個。
- 給其他聊天室：新分支請從 `1545552` 之後分出。`desktop.py`、`raw_develop.py`、`lens_profile.py`、`raw_clean.py`、`crop_tool.py`、`widgets.py`、`ui_strings.json` 這一批都有改。

**14:35 進度**：13:00–14:05 的工作因用量中斷，14:20 重新接上，已做的都還在。
- 已提交、已推：`feature/onepass-jpeg100-2.8` @ `74e3369`；`feature/thumbs-filter-histogram-2.8` @ `82d2c0d`（四項都在）；`feature/geometry-gaps-rawdenoise-preview-2.8` @ `9795894`（三項都在，另有三個測試待提交）。三個分支試合併沒有文字衝突。
- 進行中、尚未提交：`feature/colour-dots-ca-2.8`（彩色小點改到一半，色邊未開始）、`feature/look-tone-2.8`（新風格已寫進程式，測試未全過）。
- 接下來：五個分支合到 `integrate/2.8-fixes`，跑整套測試，快轉 `trial/huewright-2.5`，送 GitHub Actions。

都從 `7783d1e` 分出，各自一個分支，會動到的檔案：

| 分支 | 內容 | 主要檔案 |
|---|---|---|
| `feature/onepass-jpeg100-2.8`（已推 `74e3369`） | 一次運算設為預設；JPEG 99／100 用標準量化表的 3.5 %／3 % | `libraw_threads.py`、`exports.py`、`desktop.py`（運算選單那幾行）、`shortcuts.py`、`export_simple.py`、`output_dialog.py` |
| `feature/colour-dots-ca-2.8` | 預設彩噪步驟清掉單一像素的彩色小點；自動橫向色差校正 | `raw_clean.py`、`lens_profile.py`、`raw_develop.py` 的雜訊與鏡頭階段 |
| `feature/look-tone-2.8` | 影調和 Lightroom 逐張不一致：新的顯影風格（驗證通過才採用；舊照片像素不變） | `raw_develop.py`／`raw_engine.py` 的風格與影調 |
| `feature/thumbs-filter-histogram-2.8` | 沒打開就被貼上設定的照片在背景補縮圖；「已編輯／未編輯」篩選；色階分布圖跟著裁切與幾何；兩種降噪都開時的提示 | `desktop.py`（縮圖、篩選、色階圖、細節面板）、`thumbnail_cache.py` |
| `feature/geometry-gaps-rawdenoise-preview-2.8` | **AI RAW 降噪的預覽**；引導式 Upright 的線可單獨移動、刪除；變形滑桿拖曳時即時跟著動 | `imaging.py`／`desktop.py` 裡 AI RAW 降噪走到畫面的路徑、`crop_tool.py`、`widgets.py` 的引導線、`geometry.py` |

**給修圖／AI 降噪聊天室**：`raw_denoise.py` 的模型、下載、推論我不打算改；只查並修「畫面上為什麼看不到」（預覽、100 % 檢視、快取）。如果你那邊正在改同一段，請在你的檔案寫一行，我會以你的為準再合。這裡沒有 RawNIND 模型，測試用替身網路；真模型上的效果要請擁有者在 M4 上看。


## 現在在做

擁有者 00:20 的要求：把 Lightroom 桌面版常用的快捷鍵和它背後的功能三批一起做進來，Delete 照 Lightroom 的方式。三批都已提交：

1. `536d4ec`：快捷鍵總表 `tone_relay/shortcuts.py`（G／D／E、方向鍵、\、空白鍵、0–5、Delete、Cmd+E…）；旗標 Z／X／U、Delete 與「已刪除的照片」、全螢幕 F、照片資訊 I、自動色調 Shift+A、偏好設定 Cmd+,。
2. `8d47822`：裁切（C）。`EditSettings.crop` 是「完成畫面上的一個窗口」：畫布顯示窗口、匯出時切出來，其他工具記的位置仍然是整張畫面的比例。另外補上 Shift+[／]（遮罩羽化）與 O（顯示遮罩）。

3. `18f4f0e`：裁切收尾（換照片、換工具、匯出、復原之前，先保留正在拉的裁切並關掉工具；比例選擇會記住）。

4. `72cb6b2`：只改測試。`test_shortcuts25` 的舊目錄測試在 Windows 上沒關掉自己開的資料庫，暫存資料夾刪不掉。

現在：等兩邊一起的那次建置（見「建置」）；有平台測試沒過就修，修完會再推並更新這裡。

**沒做**：旋轉與拉直（Cmd+[、Cmd+]、角度）。縮圖、格狀檢視、色階分布圖仍顯示沒裁切的畫面。

## 擁有者 11:41／11:42 的訊息（他是對「各位」說的，兩邊都收到）：我這邊接了哪些

- **我接了、已做完**：
  - AI 降噪（FFDNet）加「細節保留」：`tone_relay/denoise.py`（`keep_detail`、`denoise_key`）、`imaging.Optics.denoise_detail`、`preview.py`、`edit_state.py`、`copy_settings.py`、`desktop.py`（細節面板多一條滑桿）。提交 `aeb067e`。
  - **版本號：現在是 `2.8.0-dev.1`／`20790`**（擁有者 12:23 提出改成 2.8；提交 `7783d1e`。中間的 `2.5.0-dev.2`／`20491` 只存在了一個提交）。改的是 `tone_relay/__init__.py` 與五個安裝包檢查。**請不要再改一次；新分支請從 `7783d1e` 之後分出。**以 2.5 命名的分支、紀錄、文件不改名。
- **我沒有動、留給修圖／AI 降噪聊天室**：AI RAW 降噪（`raw_denoise.py`、細節面板那條滑桿、模型下載）。
  - **擁有者 12:23 決定：兩種降噪都留著。**不用拿掉。
  - 我量了他的輸出檔（DSCF0278，AI RAW 降噪 80）：平坦暗部顆粒 1.20 → 0.48，**輸出檔裡有作用（少 60 %）**，但他說「和原圖一模一樣」。請查**預覽**有沒有正確顯示 AI RAW 降噪（我這邊沒有模型，查不了）。數字在專案文件 `claude/Huewright_AI降噪細節保留_兩種降噪量測_版本號_2.5_2026-12-24.md`。
  - 兩個都開時像失焦（1.5–4 像素的細節也變少）。如果兩個功能都留，可以考慮開了 AI RAW 降噪就提示不要再疊 AI 降噪。

## 裁切工具頁、幾何與 Upright（`feature/geometry-2.5`）

- 新檔：`tone_relay/geometry.py`、`tone_relay/upright.py`、`tests/test_geometry25.py`。改到：`crop_tool.py`（幾乎重寫）、`widgets.py` 的 `Canvas`、`desktop.py`（第 9 個工具頁、`_change_page`、`_snapshot`、`Edit.geometry`）、`edit_state.py`、`batch.py`、`exports.py`、`copy_settings.py`（17 類）、`workspace.py`（`TOOLS` 多 `crop`）、`shortcuts.py`（48 個指令）、`removal_panel.py`、`creative_rays_panel.py`、`ui_strings.json`。
- **修掉一個昨晚的錯**：程式的匯出走 `batch.process_batch`，那裡的 `EditSettings` 是照位置建構的，沒有帶裁切，所以昨晚的裁切只在畫面上、匯出沒切。現在 `BatchPhoto` 帶 `crop` 與 `geometry`。
- **Distortion**（`20c179d`）：`RawOptions` 多一個欄位 `distortion`（最後一個），由 `imaging.load_photo` 對任何格式的畫面套用。**給修圖／AI 降噪聊天室**：`tests/test_raw_denoise25.py` 裡「`RawOptions` 最後一個欄位是 `ai_denoise`」那一行我改成「`DETAIL_FIELDS` 最後一個是 `ai_denoise`，`RawOptions` 最後兩個欄位是 `ai_denoise`、`distortion`」；`_develop` 的參數沒有動。
- 給其他聊天室：
  - `Canvas.photo_rect()` 現在是「工具用的畫面位置」；畫面實際畫在 `frame_rect()`。從畫布外面處理滑鼠位置要先過 `canvas.virtual_pos()`，自己畫覆蓋層要套 `canvas._warp()`（`removal_panel` 的覆蓋層是例子）。沒有旋轉或幾何時兩者相同，原本的程式不受影響。
  - `EditSettings` 加欄位時，`BatchPhoto`、`desktop._snapshot`、`batch.py` 建 `EditSettings` 的那一行都要一起加，並加一個走 `process_batch` 的測試。
  - 工具頁現在 9 頁（第 8 頁是裁切）；`workspace.TOOLS` 有 10 項。

## 已編輯符號與縮圖（`feature/edited-badge-2.5`）

- 改到的檔案：`tone_relay/desktop.py`（`Edit` 多三個欄位、`_mark_edited`、`_thumbnail_from_preview`、`_visible_thumbnails`、`_start_thumbnails`、`_mark_saved`、`_start_preview` 完成的那一段）、`photo_grid.py`、`thumbnail_cache.py`、`edit_state.py`（`look_digest`）。
- 給其他聊天室：
  - 設定照片圖示（`shot.entry.setIcon`）時要一起設 `shot.thumb_stamp = shot.edit_stamp`，否則縮圖會被當成過期重讀。
  - 新增不經過復原紀錄就改設定的路徑時，要呼叫 `_mark_edited(shot)`（經過 `_mark_saved` 的不用）。
  - `EditSettings` 的新欄位要能原樣通過 `decode_state(encode_state(...))`，否則那些照片每次開程式都找不到保存的縮圖。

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
  - `test_smooth_drag25.Editor.test_zoomed_in_effect_drag_shows_full_size_pixels`（Windows 與 Intel Mac 都沒過）：**原因找到了，不是主機慢**。`_prefetch_neighbours` 對載入失敗的鄰近照片會立刻再要求一次，沒有止境。測試是所有模組同一個行程，前面模組關掉但還沒被刪除的視窗，照片的暫存資料夾已經不在，就一直重試，把介面執行緒佔住；被測視窗的拖曳畫面因此變慢（本機 23–45 毫秒變成 130–195 毫秒），超過 0.2 秒的規則就退回較小的畫面。正式程式也有同一個問題：旁邊有一張打不開的照片時會不停重試。
  - 修正在 `fix/2.5-prefetch-retry` @ `665bd31`：載入失敗的照片預讀不再碰（點選它才會再試一次）；關掉的視窗不再預讀。修正後同樣的順序是 30–52 毫秒。新測試 `tests/test_prefetch_retry25.py`。
- **兩邊一起的第一次（02:02）**：run `51401583403`，`trial/huewright-2.5` @ `a285708`（沒有預讀修正）。Ubuntu、Windows 通過，Apple Silicon 又因為排不到主機被取消，Intel Mac 還在跑。留著當備援。
- **含預讀修正的這一次（02:30）**：run `51407416302`，`665bd31`。**四個平台的測試全過**（Intel Mac 45 分鐘跑完；沒有預讀修正的 `51401583403` 在 Intel Mac 上跑到 2700 秒上限被停掉）。出包階段：Windows 的安裝包檢查失敗，`tests/packaged_smoke.py` 寫死模型庫 15 列，RawNIND 加入 `REGISTRY` 之後是 16 列；Apple Silicon 又排不到主機被取消。Intel 會停在同一個檢查，所以我把這個 run 取消了。
- **這一次（03:42）**：run `51421918918`，`trial/huewright-2.5` @ `6333446`，只多了把那個檢查改成 16 列（內附仍是 14）。結果：四個平台測試全過；`Huewright-2.5.0-dev.1-Windows_x64`、`Huewright-2.5.0-dev.1-Mac_Intel` 建好並驗證通過；`Mac_AppleSilicon` 出包三次都因排不到主機被取消（05:18、06:06 兩次重跑都一樣），這個 run 不能再重跑。Apple Silicon 改由擁有者在 M4 上跑 `scripts/build_trial_mac.sh`（沒有經過安裝包驗證）。
- 本機整套測試在 `a285708`：79 個模組、834 個測試，沒通過的 7 個和基準相同。`665bd31` 跑了 9 個相關模組，全過（建了原生色彩核心之後 `test_smooth_drag25` 21 項全過）。
- 之後還要進這個試用分支的修改，請從 `trial/huewright-2.5` 的最新提交（`665bd31`）分出，並把「分支 @ 提交」寫在自己的檔案裡。

## 等擁有者決定

- X-Trans 一次運算是否設為預設（00:12 問過，還沒回）。
- JPEG 品質 100 的對應。

## 給其他聊天室

- **給修圖／AI 降噪聊天室**：`MODEL_REGISTRY`／`model_store.REGISTRY` 多一個模型時，`tests/packaged_smoke.py` 的模型庫列數要一起改（只在出包後的檢查才會跑到，本機測試看不出來）。這次我已經在 `6333446` 改了。
- **寫視窗測試的注意事項**：Actions 是所有模組同一個行程，`deleteLater` 在那裡不會真的刪掉視窗。關掉的視窗只要還會自己啟動工作（計時器、單次觸發），就會拖慢後面模組的計時測試。只在較慢的主機（Windows、Intel Mac）失敗的計時測試，先查這個。
- `feature/ai-raw-denoise-2.5` @ `2dc21aa` 已併入 `trial/huewright-2.5`（快轉，沒有衝突）。之前寫的合併注意事項：
  - `copy_settings.py` 現在 16 類（多了 `crop`，預設不勾）。`RawOptions` 的新欄位要歸進某一類，`tests/test_copy_settings25.py` 裡的類別數與「有修改」的期望值要跟著改。
  - `RawOptions` 的欄位順序有測試把關（`test_raw_look25`、`test_false_colour25`、`test_noise_sliders25`）：`DETAIL_FIELDS = *CLEAN_FIELDS, 'lens_correction'`。新欄位請加在最後，並在 `raw_engine.FORMER_SETTINGS` 或預設值上讓「沒開」的照片 `same_scene` 摘要不變，否則所有照片的快取都會失效。
  - `EditSettings` 最後一個欄位現在是 `crop`；`edit_state.decode_state` 是照位置建構的，加欄位時兩邊要一起加。
  - `ui_strings.json`：我的新字串在「貼到選取照片」「筆刷縮小」附近，你插在「偽色抑制」附近不會撞。
- `MainWindow` 的鍵盤指令集中在 `shortcuts.COMMANDS`（46 個）。要加快捷鍵請加在那張表，不要另外 `setShortcut`；同一個鍵兩個動作 Qt 會兩個都不執行（`shortcuts.clashes` 會列出）。
- 裁切不改畫面座標：遮罩、筆刷、打光、鏡頭模糊、人像修飾的位置都還是整張畫面的比例，匯出時在 `render_color` 之後才切。新的修圖功能照舊用整張畫面即可。
- AI 降噪放在鏡頭校正之前（`raw_develop.py` 的 `if lens:` 那一段之前）：同意，那一段我不再動。
