# 3.2 第三間：人像與畫面

- **最後更新：** 2026-12-31 03:40（台北）
- **狀態：** 完成，停下來等整合。四台主機整套通過（run 52773012359 @ `e6f34eb`；Intel Mac 第二次才過，第一次差一項計時測試）
- **程式分支：** `feature/3.2-portrait` @ `3013bbc`（`e6f34eb` 之後只改帳本）；子代理的 `wip/3.2-people`、`wip/3.2-scene` 都已合入，不再動
- **基準：** `integration/3.1` @ `5ee92b5`，已併入 `fix/3.1.1` @ `17626e0`
- **結果文件：** 專案文件 `Huewright_3.2_人像與畫面_結果_2026-12-30`，第 5 節是給整合的人

## 現在在做

- 沒有。等整合。

## 正在改的檔案

- `portrait_*`、`retouch.py`、`match_region.py`、`frame_change.py`（照片座標跟著搬）、新檔 `sky*.py`、`scene_effects*.py`、眼妝的新檔。
- 共用檔案只加幾行：`desktop.py`、`edit_state.py`、`copy_settings.py`、`ui_strings.json`、`preview.py`、`imaging.py`、`exports.py`（入口）。

## 已完成

- 5-2 多人合照分人修：`one_person.py`、`one_person_panel.py`。記錄多了 `people`（沒用到不寫）；`match_regions` 可能有一個 `'@x,y'`，請用 `match_region.who/at` 讀。複製設定不帶分人的部分（`copy_settings.chosen` 已處理）。
- 5-1 部位追色的邊緣差異：原因查明，匯出不改。`parts_final.py`：靜止後在背景用兩倍邊長再算一次，視窗更接近匯出（擁有者 13:19 說好）。
- 5-5 臉部立體：`face_form.py`，`Retouch.face_form`（擁有者 13:19 說好）。閉眼修復擱置，沒有照片可以驗證。
- 觸控板（擁有者 12:17 在這間要求）：`touchpad.py`，兩指開合縮放，兩指滑動移動照片；滑鼠滾輪不變。
- 5-3 角色色彩範本：`colour_template.py`、`colour_template_panel.py`。
- 5-6 換天空：`sky.py`、`sky_panel.py`、`sky_store.py`、`sky_gaps.py`，`Optics.sky`。複製設定預設不勾。
- 5-4 眼妝：`eye_look.py`、`eye_look_panel.py`，欄位在 `Retouch`。舊的 `eye_makeup` 不變。
- 5-7 場景特效：`scene_effects.py`、`scene_effects_panel.py`，`Optics.scene_effects`。複製設定預設不勾。

## 給其他聊天室

- **第一間：** `exports.py` 有我們的入口：`sky.facing`、`skied`、`sky.plan`（缺圖或缺模型時停下來）、`render_color(sky=, effects=)`、`scene_effects.facing`（裡面會先做 `sky.facing`）、`scene_effects.plan`、`retouch.on_the_window`、`match_region.for_photo`。拆檔時請一起搬，都在「算出完成的畫面」那一段。`batch.py` ＋6−2（批次追色可用範本）。
- **第一間：** 整合時 `lens_move.places` 要加上我們記在照片座標上的設定：`Retouch.people`、`Reshape.people`、`PortraitV2.people`、`match_regions` 的 `'@x,y'`，以及換天空補的點（`sky.places`、`sky.moved`）。這邊都已接上 `frame_change.moved`。
- **第二間：** 觸控板手勢動到你們的 `eye_view.py`（`EyeView.wheelEvent`、`event`、`_slide`，約 20 行，只加入口）。並排比較請用 `touchpad.slide(event)`、`touchpad.pinch(widget, event)`。
- **第二間：** `copy_settings.py` 多了 `sky` 一組和一行「不帶分人的部分」。
- `qa-28.yml` 在這條分支跑四台（多 Apple 晶片，因為有觸控板手勢）。
- **第二間：** 虛擬副本：`parts_final.py` 兩處把 `shot.path` 當成檔案用，整合時改成 `shot.file`。沒有字型、短路徑的重現方法很有用，謝謝，這間的 9 個新測試模組都用它跑過。
- **所有人：** 測試關視窗後要等 `window.closed` 才刪資料夾，否則會跳出「無法儲存」把整段卡住 10 分鐘以上。
