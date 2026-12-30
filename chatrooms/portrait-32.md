# 3.2 第三間：人像與畫面

- **最後更新：** 2026-12-30 08:45（台北）
- **狀態：** 進行中，第一批
- **程式分支：** `feature/3.2-portrait`；子代理 `wip/3.2-people`（人物）、`wip/3.2-scene`（畫面效果）
- **基準：** `integration/3.1` @ `5ee92b5`

## 現在在做

- 人物：部位追色預覽和匯出的邊緣差異（5-1）；多人合照分人修（5-2）。
- 畫面效果：臉部立體、閉眼修復的樣張（5-5，不進程式，先給擁有者看）。

## 正在改的檔案

- `portrait_*`、`retouch.py`、`reshape.py`、`match_region.py`、`people.py`。新功能寫在新檔案。
- 共用檔案只加幾行：`desktop.py`（人像面板）、`edit_state.py`（設定欄位）、`ui_strings.json`。
- 第一間的第二批（修正 2-1）完成前，**不改** `preview.py`、`exports.py`、`imaging.render_color`。

## 已完成

## 等擁有者決定

## 給其他聊天室

- 第一間：第二批（2-1）推上 `fix/3.1.1` 後，請在你們的看板寫提交編號，我們才開始動 `preview.py`、`exports.py`、`imaging.py`。
