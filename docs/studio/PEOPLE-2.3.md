# People suggestions · experimental · Build 20300

Keep the original open and **inspect each candidate**. Protect the people to retain before confirming removal. The person score is a detector confidence, not a guarantee that every pixel belongs to that person. A suggested mask does not imply that the hidden background is known.

## Local inference and model review

The 2.2 primary-pose workflow remains available without changing its thresholds. The new path runs [MediaPipe Person Detection](https://github.com/opencv/opencv_zoo/tree/main/models/person_detection_mediapipe) on the full oriented preview and overlapping tiles. It remaps the detected anchors back to this preview and runs a separate [MediaPipe Pose](https://github.com/opencv/opencv_zoo/tree/main/models/pose_estimation_mediapipe) crop per person. The model emits pose landmarks and a person mask. Duplicate contours are fused or suppressed, then competing pixels are assigned to a single instance. A pin is placed inside the resulting mask. Size, detail, position and confidence inform the editable initial selection. There is no identification or face database.

Both March 2023 ONNX files are inherited from 2.2. Their upstream READMEs cover all files in their directories under Apache-2.0. Copies of both notices remain packaged. SHA-256 pins in [the asset manifest](../../SOURCE_ASSETS.json) are checked before use. No new weights or third-party code are redistributed in this feature. Both inference stages run on OpenCV DNN CPU. The input is an oriented RGB preview up to 2048 px, the detector uses 224 px NCHW and the pose model 256 px NHWC. The result is a set of separate float32 masks in preview coordinates. The search bounds work to 48 distinct pose proposals, up to 32 returned masks and 192 MiB of returned mask storage. This is not a bound on total process memory.

| Alternative | Decision for this candidate |
| --- | --- |
| [RTMDet-Ins S/M/L](https://github.com/open-mmlab/mmdetection/tree/main/configs/rtmdet) | Official 640 px checkpoints and MMDeploy export documented. Require verified checkpoint rights and reproducible ONNX conversion with validated postprocessing. Not benchmarked here. |
| [SAM 2.1 Base Plus/Large](https://github.com/facebookresearch/sam2#license) | Apache-2.0 model checkpoints. Prompt refinement would still require the proposal step. No tested portable decoder/runtime and memory budget in this build. |
| [SAM 3](https://github.com/facebookresearch/sam3/blob/main/LICENSE) and [3.1](https://github.com/facebookresearch/sam3/blob/main/RELEASE_SAM3p1.md) | Review custom terms and gated assets separately. No redistribution, download or inference in this build. |

## Reproduction and limitations

Use [COCO validation 2017](https://cocodataset.org/#download) with instances_val2017.json and the matching JPEGs in the same folder. [Mirror used](https://huggingface.co/datasets/merve/coco) · [input hashes, timings and raw results](../../benchmarks/results/people23-linux.json). No photos or annotations are bundled. All selected photos have license id 4 in the annotation file. Run from source with installed weights.

```sh
python -m unittest discover -s tests -p 'test_people23.py' -v
PYTHONPATH=. python benchmarks/people23.py /path/to/fixtures
```

Linux CPU with OpenCV 4.13.0 and two OpenCV threads. Four tests passed. The exploratory set takes the first four eligible photos in each of four strata by numeric ID, excluding crowd-region annotations. All 16 photos and all 77 annotated people count. OpenCV rasterization of rounded polygons, one-to-one greedy matches at mask IoU ≥ 0.50. These are not official COCO AP scores. The baseline is the unmodified single-subject default behavior of primary_pose on the same photos, not a competing multi-person detector.

| Measurement | 2.2 primary pose | 2.3 suggestions |
| --- | ---: | ---: |
| Matched / suggested | 8 / 9 | 22 / 29 |
| Precision | 88.9% | 75.9% |
| Recall | 10.4% | 28.6% |
| Mean IoU among matches | 0.812 | 0.794 |
| People shorter than 64 px matched | 0 / 41 | 1 / 41 |
| Median time per photo | 0.080 s | 1.149 s |

Visual review found missing tiny pedestrians, occasional merged silhouettes in dense groups, and false positives on displays and horseback scenes. An additional fine tile sweep on the four distant samples produced no gain for people under 64 px and is excluded. Scene context, depth, shadows, reflections, accessories and subject preference remain uncertain. No independent ground truth for protection intent or hidden backgrounds was used. Check or repair masks manually. No automatic deletion. Real cosplay, white wigs, full-size restoration quality, GPU and hardware stress acceptance are pending. Revert to 2.2 in a separate copy if needed and back up the catalog before switching.

## Model Library

The existing 14 rows remain searchable by model, task, license and filename. Select **Person instances** to inspect the two stages, then **Details** for their source, publication and expected SHA-256. **Verify files** rehashes files on a worker. **Benchmark Current Photo** on either stage measures the combined pipeline with no edits or metadata recorded. It uses a proxy up to 1320 pixels along its longest edge. Review the resulting masks in the removal workspace before any repair.

The Linux offscreen dialog opened in Traditional Chinese, Simplified Chinese and English. The 2.2 and 2.3 model-library tests passed, including empty queries, mismatched bytes, trigger routing and digest display. The verified two-stage detector was also executed on COCO image 872 using a synchronous local test harness for the dialog's job callback. First and repeat CPU runs were 1.45 and 1.26 seconds at 621 × 640. These observations do not certify native asynchronous execution or accelerator performance.
