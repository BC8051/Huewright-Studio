# ToneRelay 2.2 model qualification

## BiRefNet Lite for subject and complementary background masks

The full package adds one pinned model, bringing the library to 14 entries. Balanced uses the same U²-Net-P default as 2.1. Select Professional or Maximum Quality in Model Library, or activate BiRefNet Lite directly, to use it for the existing AI Subject and AI Background tools. The latter uses the complement of a shared foreground matte. A manual per-family model choice takes priority over a profile. Returning to the default clears the manual choice for that family.

| Profile | Subject preference | Depth preference | Restoration preference |
| --- | --- | --- | --- |
| Lite | U²-Net-P | Depth Anything V2 Small Q4 | LaMa compact weights |
| Balanced | U²-Net-P | Depth Anything V2 Small FP32 | LaMa FP32 |
| Professional | BiRefNet Lite | Depth Anything V2 Small FP32 | LaMa compact weights |
| Maximum Quality | BiRefNet Lite | Depth Anything V2 Small FP32 | LaMa FP32 |

The automatic subject selection reserves 2 GiB of physical RAM for the editing process, with a 4 GiB model budget. A missing, corrupt or over-budget BiRefNet model uses U²-Net-P. The BiRefNet adapter checks the ONNX result shape and finite values before applying sigmoid to its logits. It uses RGB float32 input with ImageNet normalization and a fixed 1024 × 1024 model grid. Foreground probabilities are edge guided without the hardening curve used by the older generic mask path. Fine subject boundaries remain an estimate from foreground segmentation. Alpha matting and hair-only classification need separate qualification.

CUDA, Core ML and DirectML are candidates when available in the installed runtime. A requested provider is accepted after a successful inference. A provider failure releases its session and tries the CPU path. Core ML reports the execution provider, which may assign work to the CPU or GPU. Device utilization still needs device-level measurement. Model Library distinguishes available providers from recorded inference results. Its local benchmark entry stores only the provider, output dimensions, timestamp and first/repeat times for the selected version.

### Weight and license

- Paper and official source [Bilateral Reference for High-Resolution Dichotomous Image Segmentation](https://arxiv.org/abs/2401.03407) · [ZhengPeng7/BiRefNet](https://github.com/ZhengPeng7/BiRefNet/tree/7982911c8eaf343995f73bf7d73f48a9a0e4fef6)
- Official Lite checkpoint [ZhengPeng7/BiRefNet_lite](https://huggingface.co/ZhengPeng7/BiRefNet_lite/tree/7838f1c), published as MIT. The upstream safetensors SHA-256 is recorded in MODEL_REGISTRY.json.
- Installed artifact [CoderViking/birefnet-lite-onnx](https://huggingface.co/CoderViking/birefnet-lite-onnx/tree/dc06453148f01ef4131f17e9b791345e32e8ee78), 199,681,624 bytes, SHA-256 `50a57872cc739192446da2a934159f957c81af8b5a161dfda8e3daa51660ca67`. The exporter publishes an MIT repackage and documents its GridSample-based deformation conversion and upstream weight hash. The distribution includes the upstream copyright and MIT notice. Runtime uses the verified ONNX asset and executes no remote Python.
- Publisher-provided checkpoint licensing and conversion provenance were reviewed. Training-data rights were not independently audited.

### Measurements and visual review

Linux x86-64, ONNX Runtime 1.23.2 CPU, two photographs, two executions per image. The benchmark includes cold model loading on the first inference. Peak RSS is process-wide high-water memory. These measurements are not GPU or release-package performance claims.

The standard ONNX Community FP32 and FP16 exports were evaluated at their fixed 1024 × 1024 input. They reached approximately 6.44 and 7.10 GiB peak RSS on their first real inference, respectively, then the OS killed both probe processes during repeat inference. They are excluded from the package. The pinned GridSample export completed all four real-picture tests with peak RSS around 1.88 GiB when CPU memory arena and memory patterns were disabled. The full application adapter was then benchmarked in separate fresh processes. Its timings include input preprocessing.

| Real inference, CPU | First | Three following calls | Process peak RSS |
| --- | ---: | --- | ---: |
| 2.1 U²-Net-P | 0.277 s | 0.264, 0.157, 0.164 s | 471 MiB |
| 2.2 BiRefNet Lite | 8.131 s | 6.601, 6.632, 6.887 s | 2,108 MiB |

The increased compute cost motivates the preserved Balanced default. [Benchmark runner](../../benchmarks/subject_22.py) · [Raw JSON evidence](../../benchmarks/results/subject-22-linux.json)

The public pose fixture was inspected using both masks over the same background. BiRefNet gave a crisper outline around the hands and feet and reduced residual ground outside the legs in this case. With the bundled astronaut portrait, it also excluded the carried helmet, which U²-Net-P largely kept. The existing model remains available for photos where the wider foreground is desirable. These are two visual examples without ground-truth masks. White wigs, backlit hair, distant or crowded groups, cosplay and professional matting scores remain open.

## Other model candidates

| Candidate | Evaluation state |
| --- | --- |
| [SAM 2](https://github.com/facebookresearch/sam2) and [SAM 3](https://github.com/facebookresearch/sam3) | Promptable object selection. Each needs an explicit encoder/decoder and prompt UI with independently qualified native packages. SAM 3 publishes a separate checkpoint license. |
| [ViTMatte](https://github.com/hustvl/ViTMatte) | Requires a validated trimap source and alpha-matting fixtures. The current foreground score is a candidate input for a future trimap workflow. |
| [Depth Anything V2 Base/Large](https://github.com/DepthAnything/Depth-Anything-V2#license) | Upstream weights are CC BY-NC 4.0. The embedded Apache 2.0 Small variants remain available. |
| [RTMPose](https://github.com/open-mmlab/mmpose/tree/main/projects/rtmpose), [ViTPose](https://github.com/ViTAE-Transformer/ViTPose), [SCRFD](https://github.com/deepinsight/insightface/tree/master/detection/scrfd) and [RetinaFace](https://github.com/deepinsight/insightface/tree/master/detection/retinaface) | Candidate body or facial localization adapters. Checkpoint rights vary. Verify the specific weights, landmarks, crowded and side-view photos before replacing existing models. |
| [MAT](https://github.com/fenglinglwb/MAT), [ZITS](https://github.com/DQiaole/ZITS_inpainting), [PowerPaint](https://github.com/open-mmlab/PowerPaint), RORem | Existing LaMa remains the qualified inpainting route. These candidates need licenses for fixed checkpoints and representative repair edges. |
| [Restormer](https://github.com/swz30/Restormer) and [NAFNet](https://github.com/megvii-research/NAFNet) | Compare matched degradations, tiling seams and detail retention before switching the current restoration model. |
| [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) and [SwinIR](https://github.com/JingyunLiang/SwinIR) | Super-resolution candidates. Validate halo and generated detail against the intended photography workflow. |
| [IC-Light](https://github.com/lllyasviel/IC-Light) | Generative relighting requires its own weight stack, disk/RAM qualification and rendered result labeling. Studio relighting remains an explicitly controlled depth-based effect. |

The listed candidates are research references. Their weights were not added to the package.
