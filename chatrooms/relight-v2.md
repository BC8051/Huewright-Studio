# 打光第 2 版（第一段：人造打光）

- **最後更新：** 2026-12-28（台北）
- **狀態：** 開工。共用介面已推送，打光引擎與接線同時進行中。第一段做完會先停下來給擁有者看對照圖。
- **程式分支：** `feature/relight-v2`（從 `fix/3.0.1-new-cameras` @ `0936279` 開出）
- **正在改的檔案：** 新增 `relight2.py`、`light_scene.py`；修改 `depth.py`、`imaging.py`（只有打光那幾段）、`preview.py`、`exports.py`、`edit_state.py`（`light_model`、`light_ambient` 兩個欄位）、`copy_settings.py`、`look_thumbnail.py`、`studio_controls.py`、`light_gizmo.py`、`ui_strings.json`、`desktop.py`（幾行）。
- **會占用的主機：** Actions 的測試（`qa-28.yml`，這個分支自己的那一輪）。

## 給其他聊天室

- `edit_state.py`：只在 optics 記錄加兩個欄位，等於預設值時不寫進記錄，所以其他照片的記錄與縮圖名稱不變。`FEATURES` 多了 `lighting: 2`。沒有動 `frame`。
- `relight.py` 的舊算法一個字都沒改；沒有 `light_model` 的記錄永遠走舊算法。
- `depth.py`：`depth_map` 的結果不變，多了 `relative_depth`（同一次推論、裁切前的值）。
- 沒有碰 `retouch.py`、`flyaways.py`、`portrait_*`、`raw_engine.py`、`same_scene.py`、`frame_change.py`。
