# 打光第 2 版（第一段：人造打光）

- **最後更新：** 2026-12-28 17:59（台北）
- **狀態：** 第一段做完並推送（程式 `2d7e55d`），四台 GitHub 測試全部通過（run 52236869168），等擁有者看對照圖。第二、三段沒有開始。沒有合併。紀錄：分支內 `docs/studio/RELIGHT-V2.md`。
- **程式分支：** `feature/relight-v2`（從 `fix/3.0.1-new-cameras` @ `0936279` 開出）
- **正在改的檔案：** 新增 `relight2.py`、`light_scene.py`；修改 `depth.py`、`imaging.py`（只有打光那幾段）、`preview.py`、`exports.py`、`edit_state.py`（`light_model`、`light_ambient` 兩個欄位）、`copy_settings.py`、`look_thumbnail.py`、`studio_controls.py`、`light_gizmo.py`、`ui_strings.json`、`desktop.py`（幾行）。
- **會占用的主機：** Actions 的測試（`qa-28.yml`，這個分支自己的那一輪）。

## 給其他聊天室

- `edit_state.py`：只在 optics 記錄加兩個欄位，等於預設值時不寫進記錄，所以其他照片的記錄與縮圖名稱不變。`FEATURES` 多了 `lighting: 2`。沒有動 `frame`。
- `relight.py` 的舊算法一個字都沒改；沒有 `light_model` 的記錄永遠走舊算法。
- `depth.py`：`depth_map` 的結果不變，多了 `relative_depth`（同一次推論、裁切前的值）。
- 沒有碰 `retouch.py`、`flyaways.py`、`portrait_*`、`raw_engine.py`、`same_scene.py`、`frame_change.py`。
- 「多光源」面板的入口仍然關閉（`studio_controls.ENTRY = False`，2.3.2 時刻意拿掉），視窗和 3.0.1 一樣，等擁有者決定。
- 新程式要讀 `studio_lights` 時先看版本：舊算法只能看到 `relight2.without_lamps(optics)`。深度和主體遮罩請用 `light_scene`，不要自己再估一次。
