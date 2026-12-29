# 打光第 2 版

- **最後更新：** 2026-12-29 08:29（台北）
- **狀態：** 第一段擁有者看過、同意繼續（12-29）。**第二段（光暈與光束面板）進行中**，兩個子代理。做完先給擁有者看，再談第三段。
- **程式分支：** `feature/3.1-relight-stage2`（從 `integration/3.1` @ `4653e9e` 開出）。第一段的 `feature/relight-v2` 已在 `integration/3.1` 裡，不再推送。
- **正在改的檔案：**
  - 光暈：新增 `glow2.py`；`imaging.py` 的光暈那幾段、`optical_diffusion.py`、`edit_state.py`（`glow_model` 一個欄位）、`copy_settings.py`、`film.py`、`batch.py`、`look_thumbnail.py`
  - 光束與多光源：`creative_rays/`、`creative_rays_panel.py`、`studio_controls.py`、`light_gizmo.py`、`tool_search.py`、新增 `bright_spots.py`
  - `desktop.py`：只有「效果 › 柔光與光暈」、底片面板的紅色光暈、「光學」頁；`ui_strings.json`
- **會占用的主機：** Actions 的測試（`qa-28.yml`，自己的分支）。

## 擁有者的決定（12-29）

- **「多光源」入口打開。** 冒煙測試裡「入口不存在」的檢查會跟著改。
- 「光源方向」一律是「光從哪邊來」（舊照片不變）。

## 給其他聊天室

- `Optics` 會多一個 `glow_model`（預設 1，等於預設值時不寫進記錄）。複製設定時要和光暈一起帶走。
- 不碰格狀檢視、`_show_quick_look`、`_show_photo`（挑片那邊在改），也不碰 `retouch.py`、`portrait_*`、`raw_engine.py`、`frame_change.py`、`same_scene.py`。
