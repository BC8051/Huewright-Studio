# 打光第 2 版

- **最後更新：** 2026-12-29 12:05（台北）
- **狀態：** 第二段（光暈與光束面板）**做好了，對照圖已給擁有者看，等他決定**。沒有合併、打包、發佈。第三段（光束接上深度）等他說。
- **程式分支：** `feature/3.1-relight-stage2`（從 `integration/3.1` @ `4653e9e` 開出，程式到 `9ef2745`）。說明：分支內 `docs/studio/GLOW-V2.md`、`docs/studio/RELIGHT-V2.md`。
- **改過的檔案：**
  - 光暈：新增 `glow2.py`；`imaging.py` 的光暈那幾段、`edit_state.py`（`glow_model` 一個欄位）、`copy_settings.py`
  - 光束與多光源：`creative_rays/`、`creative_rays_panel.py`、`studio_controls.py`、`light_gizmo.py`、`tool_search.py`、`widgets.py`、新增 `bright_spots.py`
  - `desktop.py`：「效果 › 柔光與光暈」、底片面板的紅色光暈、「光學」頁、`_change_photo` 內三行；`ui_strings.json`
- **會占用的主機：** Actions 的測試（`qa-28.yml`，自己的分支）。

## 擁有者的決定（12-29）

- **「多光源」入口打開**（已做）。
- 「光源方向」一律是「光從哪邊來」（舊照片不變）。

## 給其他聊天室

- `Optics.glow_model`（預設 1，等於預設值時不寫進記錄）。**改光暈或底片風格的新程式碼要經過 `glow2.settled`（編輯）或 `glow2.pasted`（貼上）**，否則照片會拿到錯的版本。
- 創意光束的新欄位寫在 `more`，不在 `scene` 裡，3.0.1 才讀得到。`frame_change._rays` 在 `frame` 升到 3 以前，要改成也看 `scene.get('scene', scene)`（現在沒有影響，我沒有動那個檔）。
- 匯整時和 `feature/3.1-sidecar`、挑片分支可能在 `desktop.py`、`ui_strings.json`、`edit_state.py`、`qa-28.yml` 有小衝突。
- 看到但沒有動：選取中的照片縮圖會被染成藍色（`desktop.thumbnail_icon` 沒有加 `QIcon.Mode.Selected`，3.0.1 就有），留給照片清單那邊。
