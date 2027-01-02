# 3.3 — 物件選取（object）

分支 `feature/3.3-object`，基底為整合分支的合併 7a28daf。

## 給擁有者的摘要

- 遮罩頁多了「物件」（沒有快捷鍵，S 是「相似照片」）：在東西上大致刷一下，或拖一個方框，程式就選出那個東西；也可以用在「加入／減去」。
- 用的是 MobileSAM（Apache-2.0，45 MB）。**不隨程式附帶**，要在模型庫下載；沒裝時頁面會說要裝什麼、並提供開啟模型庫的按鈕，
  已經有這種遮罩的照片仍能顯示與編輯（該遮罩暫時不作用，並說明原因），匯出則會停下來提示。
- 速度（2 核心測試機）：每張照片第一次約 2–5 秒（模型看一次照片），之後每選一次 0.3–0.5 秒。記憶體尖峰約 0.5 GB。
- 在擁有者的照片上試了路牌、地上的告示牌、桌面、手上的道具：刷一下或框一下都選得到，邊緣再沿照片本身的邊收斂。
  框得太大時會把桌腳等相連的東西一起選進來；刷的位置決定選到的是整件還是其中一塊。
- 複製貼上到另一張照片：貼過去的是「同一個位置」，選到的是那張照片在該位置的東西。
- 3.2.0 開啟含這種遮罩的紀錄不會出錯，只是略過該遮罩（若在 3.2.0 再存檔，該遮罩就從紀錄消失）。

## The model

| | |
|---|---|
| model | MobileSAM (Zhang et al., "Faster Segment Anything", 2023): TinyViT image encoder + SAM's prompt encoder and mask decoder |
| licence | Apache-2.0, code and weights (github.com/ChaoningZhang/MobileSAM, LICENSE). Text in `tone_relay/assets/LICENSE-MobileSAM.txt` |
| upstream weights | `weights/mobile_sam.pt` at commit f706ad9c4eb7f219c00d9050e46328518ffb65d2, sha256 6dbb90523a35330fedd7f1d3dfc66f995213d81b29a5ca8108dbcdd4e37d6c2f |
| pinned files | huggingface.co/Acly/MobileSAM at revision 0d3b403339b4674a82493d5e97964dd78089ddc8: `mobile_sam_image_encoder.onnx` 28 157 093 bytes sha256 580f5fb6…c749, `sam_mask_decoder_multi.onnx` 16 496 559 bytes sha256 8976b90a…2ffe (whole digests in MODEL_REGISTRY.json) |
| licence of the export | its model card declares MIT; the repository has no licence file of its own. The weights inside are MobileSAM's |
| why this export | the authors publish no ONNX. It is the export other projects mirror; it takes points and boxes; its card names the scripts it was made with |

**Checked against an export of our own.** On the work machine, outside the repository, encoder and decoder were exported from
the upstream checkpoint (loaded as plain weights) with `torch.onnx.export`, opset 17, the decoder through the repository's own
`SamOnnxModel`. Both pairs were run with ONNX Runtime on 8 pictures (noise, drawn shapes, the public demo photograph, five
photographs) with 48 prompts (boxes, and points with a negative one):

| | worst difference |
|---|---|
| image embeddings (values up to 0.67) | 1.0e-6 |
| low-resolution mask logits | 2.1e-4 |
| mask IoU, each of the four masks | 0.99994 at the least, 0.999999 on average |

The inputs and outputs of the two decoders are the same by name and shape. Our own export is not published anywhere: hosting
it would be a publication and is the owner's decision. It would only be needed if the licence statement of the pinned export
(a card that says MIT, no licence file) were held to be too thin.

## What was done

| file | what |
|---|---|
| `tone_relay/object_select.py` (new) | kinds `object@box:x0,y0,x1,y1` and `object@pts:x,y;…` (up to 8 points of a stroke, evenly along it); `embed` (once per photo, 1024 px frame), `select`, `matte` (the model's 256 px outline drawn to the photo's edges with the guided filter of the scene selections), `mask_for`, `part_for`, `moved`, `available` |
| `tone_relay/mask_object.py` (new) | the page's part: the row 物件 with 筆刷選取 / 框選, the tool (a transparent sheet over the photo; no code in `widgets.py`), 物件 in 加入 and 減去 of the chosen mask, `install(page)` |
| `tone_relay/model_store.py`, `MODEL_REGISTRY.json` | `OBJECT` (family `object`): on demand, in no package and no quality profile; the active one of its family when installed |
| `tone_relay/model_dialog.py` | the library lists it under 物件選取, can verify, download, remove and time it |
| `tone_relay/ai_masks.py` | object kinds are AI selections; resolved with the others; without the model `_failed[kind]` says what to install and an export raises it; the sessions are dropped with the others |
| `tone_relay/edit_state.py`, `tone_relay/frame_change.py` | the kinds in records (masks, components, operands); their places move with the frame and, through it, the lens correction. `FEATURES['masks']` stays 4 |
| `tone_relay/desktop.py` | two lines: the window's table of mask names knows the kinds that name what they select (it raised KeyError for them) |
| `tone_relay/ui_strings.json` | 16 strings, en and zh-Hans |
| tests | `test_object_select33` (20), `test_mask_object33` (12, a real window with mouse and key events) |

Not done on purpose: no GPU provider (CPU only, as the scene model; the encoder is small); no negative points from the
interface (减去 with a second object does that); no edit of `mask_page.py` and `mask_people.py`.

## What the integrator (or "connect") adds — four lines
1. end of `MaskPage.__init__`: `mask_object.install(self)` (gives `self.object_entry`; the row goes under 放射漸層).
2. `MaskPage.escape`, first: `if self.object_entry.put_down(): return True`.
3. `MaskPage.retranslate`: `self.object_entry.retranslate()`.
4. `shortcuts.py`: `('object', '工具', '物件遮罩', ('S',), lambda w: w.mask_page.object_entry.key())` and its strings in three languages
   (check first that S is free).
Ledgers: LICENSES.md and 第三方來源 get an entry for MobileSAM (text in the status file of this task).

## Measured with the real model (photographs outside the repository)
2 cores, aarch64, shared: first selection of a photo 2.2–4.8 s (encoder), each further one 0.3–0.5 s, peak 0.48 GB. Eight
selections on five photographs (road signs by a stroke and by a box, a sign on the floor, a table top, a hand prop): the thing
in each; a box round the table takes its leg along; one box drawn beside a small sign took the thing under it.

## Tests run (one module at a time)
`test_object_select33` 20 OK · `test_mask_object33` 12 OK · `test_mask_page33` 26 OK · `test_mask_list33` 25 OK ·
`test_model_library_22` 6 OK · `test_model_library23` 2 OK · `test_languages28` 2 OK · `test_people_select33` 42 OK ·
`test_colour_range33` 13 OK · `test_ai_masks28` 21 OK. `scripts/audit_sources.py` passes. The whole suite was not run here.

## Not verified
- The download through the model library itself (the files were fetched by hand and their digests compared with the entry).
- The model dialog's timing button with the real files; macOS, Windows, any GPU.
- Preview and export each look at their own frame, as every AI selection does: the prompt is the same, the answer is resolved
  on each.
- The tool while the photo is shown with a geometry correction that is not plain, at zoom, or in the compare views: the
  places come from the canvas's own `image_point`; tested at fit size only.
- With the hook not yet in `mask_page.py`, Esc before the first press on the photo leaves the page instead of putting the tool
  down (after a press, the sheet has the keys and Esc puts it down).
