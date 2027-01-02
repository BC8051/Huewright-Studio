# 3.3 — 單人選取與顏色範圍（people）

分支 `feature/3.3-people`，基底 `integration/3.3`（release/3.2.0 @ 5e9bb58）。

## 給擁有者的摘要

- **人物可以一個一個選了，而且不需要新的模型。** 程式從 2.8 起就有的場景模型（EoMT Small）其實會把每個人分開回答，
  3.2 只是把答案加總成「人物」。3.3 把它們分開用。擁有者的 25 張雙人照片：人數正確 25 張（3.2.0 是 16 張，
  有 8 張把手或腳當成第三個人、1 張把兩人當成一人）。
- **邊緣**用精細主體模型（BiRefNet Lite）在這個人自己的範圍裡再切一次：帽子、手指、髮絲都貼著照片本身的邊。
  桌子、路牌這類旁邊的東西不再被帶進來（25 張裡沒有再看到）。
- **仍然會錯的地方**（25 張，以縮圖與局部放大檢查）：兩人交握的手有 1 張分給了同一個人；約 6 張漏掉一小塊
  （4 張是放在黑色桌面上的黑手套，另有一隻黑靴、一隻舉起的手）。Lightroom 在擁有者提供的 4 張裡有 1 張把前面的人
  的大腿和膝蓋分給後面的人。這是輔助功能，可以再用筆刷加減。
- **部位**：頭髮、臉部皮膚、身體皮膚、衣服來自修圖用的人像網路（256 px），大致正確、細處會錯（腰帶被當成皮膚、
  長假髮的尾端有時不算頭髮）；眉毛、眼白、虹膜與瞳孔、嘴唇來自臉部輪廓模型，位置準；牙齒只有在張嘴露齒時才有。
  偵測不到臉的人（側臉、很暗的臉；50 張臉找到 44 張）只有整個人、頭髮、皮膚、衣服，清單上顯示上半身的圖。
- **第一次使用要等多久**（這台 2 核心測試機，其他工作同時在跑時會更久）：開啟遮罩頁找人約 3 秒；第一次建立某張照片的
  單人遮罩再加 15 秒（兩人靠在一起）到 42 秒（兩人分開、各切一次）；之後同一張照片的其他人、其他部位都是查表。
  記憶體尖峰約 2.2 GB。
- **需要 BiRefNet Lite 嗎？** 不一定。完整版已內含；精簡版要在模型庫下載，而且電腦實體記憶體要 6 GB 以上、品質不是選 Lite。
  沒有它時仍可選人，邊緣改由場景模型的格子沿照片邊緣收斂（約 3.5 秒、0.7 GB），比較粗。連場景模型都沒有時，
  改用 3.2 的找人方法（16/25 那個），功能仍在。
- **顏色範圍**已完成（不需要模型）：點一個顏色，選出同色的地方，範圍可調。
- **物件選取**（刷一下或框一下選東西）需要新模型，**沒有做**，事實與建議在下方，等擁有者決定。

## What was done

| file | what |
|---|---|
| `tone_relay/people_select.py` (new) | the people of a photo (`find`), each person's whole matte (`whole_of`), his parts (`planes_of`, `parts_of`), the kind `person@x,y/parts`, the interface of the mask page (`persons`, `matte`, `mask_for`, `part_for`, `everybody`), `Labels` |
| `tone_relay/colour_range.py` (new) | the kind `colour@r,g,b/range`, `sample`, `matte`, `mask_for`, `part_for`, `with_range` |
| `tone_relay/scene.py` | `persons_of`, `people`: the model's person queries one by one; `analyze` unchanged in what it returns; the last answer is kept so that the model runs once per photo for classes and people |
| `tone_relay/ai_masks.py` | `AI_MASK_LABELS` is a `Labels` (the 13 fixed kinds listed as before; person and colour kinds known without being listed); `scene_key`; `resolve_ai_mattes` resolves person and colour kinds; `_outline(..., radius=)` |
| `tone_relay/edit_state.py` | person and colour kinds accepted for masks, parts and operands (`_mask_kind`); `FEATURES['masks']` 3 → 4, written only by a record that uses such a kind |
| `tone_relay/frame_change.py` | the place in a person kind moves with a change of frame; through it with the lens correction (`lens_move`) |
| `tone_relay/ui_strings.json` | 13 strings, en and zh-Hans |
| `tests/test_people_select33.py`, `tests/test_colour_range33.py` (new) | 42 + 13 tests |

No field was added to `LightMask` or `MaskPart`: a record has nothing new while no such mask exists. A plain record encodes to
the same bytes as with 3.2.0 (compared).

### How a person is selected
1. `scene.persons_of`: queries of class person with a score of at least .8; only people compete for cells; a query that keeps
   less than 60 % of its mask is a second answer for the same person.
2. Cells that are person by class and of no such query go whole to one person (`_with_loose_cells`).
3. Faces (`retouch.detect_faces` on a 1560 px frame) are given to the person who owns their middle; the place of a person is the
   middle of his face, else a point well inside his cells.
4. Whole matte: BiRefNet Lite on the person's crop (people whose crops nearly coincide share one run); it counts up to 3 cells
   from his own cells, not on things the scene model names; deep inside his cells he is whole; what the cutout left out of his
   cells and is wider than a rim keeps the plain outline; between people each pixel is shared by their guided-filtered cells.
5. Parts: hair, face skin, body skin, clothes as `match_region` reads the portrait network, made a partition and drawn to the
   photo's edges, times the whole matte; brows, sclera, iris, lips, teeth from the face mesh, drawn four times oversampled.
6. A place that lies on nobody means the nearest person within 0.2 of the frame (a mask pasted onto the next photo of a series);
   further away it selects nothing.

### A 3.3 record opened by 3.2.0
Checked with the source of 3.2.0: `decode_state` raises nothing; it notes `{'masks': 4}` (a newer feature); a mask of a person or
colour kind is left out, a component of such a kind is left out of its mask, an operand of such a kind becomes empty (that mask
then selects more than in 3.3). If 3.2.0 saves the photo again those masks are gone from the record.

## Measured (the owner's 25 two-person photos; no picture of them is in the repository)

| way | right number of persons | notes |
|---|---|---|
| 3.2.0 `one_person.find` | 16 / 25 | 8× three persons, 1× one |
| scene-model queries (3.3) | 25 / 25 | one clasped hand to the wrong person; a part left out on about 6 (black glove on a black table ×4, a boot, a hand) |
| RF-DETR-Seg Medium (evaluation only) | 25 / 25 | a hand to the wrong person on 3; 139 MB more |
| SAM 2.1 tiny / MobileSAM prompted with the scene model's boxes (evaluation only) | 25 / 25 | blotches where the two overlap; 126 / 45 MB more |

Times on 2 cores (aarch64, shared): scene model 2.5 s; find with faces 2.7 s; BiRefNet Lite 15 s a crop (up to 35 s under load);
parts 1.9 s; peak 2.2 GB. Without BiRefNet 3.5 s and 0.7 GB. The full evaluation with licences and sources of the candidates is
in the report on the work machine, outside the repository.

## Tests run (one module at a time, Linux, Python 3.13, offscreen)
`test_people_select33` 42 OK · `test_colour_range33` 13 OK · `test_ai_masks28` 21 OK · `test_mask_items33` 12 OK ·
`test_mask_parts28` 10 OK · `test_edit_features` 5 OK · `test_languages28` 2 OK · before the last two commits also:
`test_newer_edits30` 6 OK · `test_one_person32` 45 OK · `test_scene_look28` 55 OK (13 skipped) · `test_scene_effects32` 30 OK ·
`test_sky32` 39 OK · `test_match_region33` 35 OK · `test_copy_settings25` 23 OK · `test_frame_change301` 24 OK ·
`test_lens_move32` 8 OK. `scripts/audit_sources.py` passes. The whole suite was not run here (memory); it runs on GitHub.

## Not verified
- No window test: the mask page is another branch; nothing here has an interface of its own.
- The real scene model and BiRefNet are not in the tests (their answers are given); they were run on the owner's photos only.
- Preview and export are each resolved on their own frame, as every AI selection is; equality is tested for the same frame only.
- GPU providers, macOS, Windows: not run. More than two people, children, people far away: no photos.
- `test_integration31_*` were not run after these changes.

## For the integrator
- The mask page calls `people_select.persons / matte / mask_for / part_for / everybody` and, for 顏色範圍,
  `colour_range.sample(image, place)` → `colour_range.mask_for(colour, amount)`; a range slider replaces the mask's kind with
  `colour_range.with_range(kind, amount)`. Names for the list: `AI_MASK_LABELS[kind]`, `people_select.title(kind)`.
- `FEATURES['masks']` is 4 here; if another branch raises it too, keep the higher and one meaning per level.
- Pass the frame the preview resolves its selections on and `known=` the preview's cache, so that nothing is found twice.
- 所有人: the first person as the mask's kind and the others as added components (`everybody`).

## Object selection — not built (a new model; for the owner)
| | MobileSAM | SAM 2.1 Hiera-Tiny |
|---|---|---|
| licence, code and weights | Apache-2.0 (https://github.com/ChaoningZhang/MobileSAM; no separate statement for the weights) | Apache-2.0, stated for the checkpoints (https://github.com/facebookresearch/sam2) |
| ONNX | none from the authors: our own export from their checkpoint, digest pinned | the same |
| size | 45 MB | 126 MB |
| time on 2 cores | 1.3–4.5 s once a photo, 0.2 s a click | 3.6–16 s once a photo, 0.2 s a click |
| peak memory | about 1.05 GB | about 1.9 GB |
| on three objects of the owner's photos, by a stroke and by a box | the object, clean | the same within 3 % of the area |
Recommendation: MobileSAM.

## Questions for the owner
1. 物件選取要不要加 MobileSAM（45 MB，Apache-2.0）？
2. 「所有人」要做成一個遮罩（各人是它的組成），還是每人各一個遮罩？目前介面提供前者。
