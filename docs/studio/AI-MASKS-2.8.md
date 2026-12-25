# AI selections, 2.8 (2026-12-25)

Owner, 2026-12-25: "the AI masks are not accurate; selecting people or the background easily takes in the foreground, the
background, or things around the character. Find more accurate models for people, background, sky and other things."

## Why they were not accurate

1. **AI 人物** was PP-HumanSeg (6 MB, 192 x 192 px), run on the whole photo and on tiles. At that size a tree trunk, a chair back or
   a dark corner looks like a person, and the outline of a real one is some 1/100 of the photo wide.
2. **AI 主體 and AI 背景** ran U²-Net-P (4.5 MB, 320 px) although every package carries BiRefNet Lite: the default quality profile
   (Balanced) named the small network, and nobody had looked at what the default actually selects.
3. **AI 天空** (SkySeg, 320 px) has no idea of the scene: it took dark floors and foliage for sky.
4. The **edge filter** after the networks made BiRefNet's edges a third worse (below).
5. A new AI mask had a **feather of 28 %**: a blur of about 20 px (sigma) on a 40 MP photo, a rim of background around every selection.

## What is used now

- `scene.py`: **EoMT Small** (TU Eindhoven, CVPR 2025; code and weights MIT; DINOv2 backbone Apache-2.0), COCO panoptic, 133 classes,
  640 px. Where people, sky, buildings, plants, mountains, water and ground are. The authors' `model.safetensors` is used as published
  (96 MB, pinned revision and SHA-256); the graph that runs it (213 KB, no weights) is made by `scripts/make_scene_graph.py`.
- **People** (`ai_masks.person_matte`): the person cells of the scene model, with what they wear or carry; BiRefNet Lite on a crop of
  each larger person gives the edge, and counts only on and close to those cells. Smaller people keep the scene model's outline.
- **Subject, background** (`subject_matte`): BiRefNet Lite, less walls, sky and ground away from the things it selected.
- **Sky** (`sky_matte`): the scene model decides where sky can be; SkySeg adds what shows between branches where the colour is the sky's.
- **Buildings, plants, mountains, water, ground**: the scene model with a colour-guided outline (`_outline`).
- No edge filter after BiRefNet; no feather on a new AI mask.

## Measurements

Photos with ground truth, not used by any of this code for tuning thresholds other than by looking at failures; downloaded for
evaluation only, not in the repository. IoU = overlap with the truth (1 = identical); "extra" = share of the photo selected by mistake;
edge = mean error of the alpha in a 15 px band along the outline (0 = perfect).

| | photos | 2.4–2.7 | 2.8 |
|---|---|---|---|
| People, everyday scenes (COCO val; carried things count) | 18 | IoU 0.684, worst five 0.296, extra 3.5 % | **0.880, worst five 0.771, extra 1.2 %** |
| People, portraits (P3M-500-NP) | 8 | IoU 0.912, edge 0.243 | **0.978, edge 0.109** |
| Sky (ADE20K val) | 60 | IoU 0.897, worst five 0.400, extra 1.35 % | **0.918, worst five 0.560, extra 0.63 %** |
| BiRefNet's edge with the old filter / without | 14 | 0.095 | **0.072** |

Compared and not taken: EoMT Base (374 MB; people 0.902 against 0.893, sky 0.933 against 0.929: not worth four times the size);
RF-DETR-Seg Large and RTMDet-Ins S (people only, 0.871 and 0.864 on the same 44 photos where EoMT Small has 0.893);
BiRefNet-V2 Lite (general photos 0.945 on objects, but trained on DIS5K alone; its general weights are not published yet; DINOv3 licence);
SAM 3 (3 GB, own licence); SegFormer (NVIDIA, non-commercial); RMBG 2.0 (non-commercial).

## Limits

- Runs on the CPU. On this 2-core Linux machine the scene model takes 2–3 s and each BiRefNet crop 13 s (at most two for people);
  not measured on the owner's M4 or on Windows.
- The seven classes are COCO's: a "mountain" far away may be "tree", an unpaved path "ground" or "plants" (grass counts as plants).
- Masks stored by an earlier version are computed with the new models when the photo is opened, so their area can change.
