# Lens Blur reference and deployment decisions

Reviewed 2026-12-13. [Classic What's New](https://helpx.adobe.com/lightroom-classic/desktop/introduction-to-lightroom-classic/whats-new.html) lists November 2026 v16.0. This identifies the documentation generation only. The exact patch, installed binary, visual match and numerical mapping remain unverified. [Classic Lens Blur](https://helpx.adobe.com/lightroom-classic/desktop/process-and-develop-photos/lens-blur.html) and [Camera Raw](https://helpx.adobe.com/camera-raw/desktop/edit-and-enhance-images/sharpening-and-noise/lens-blur.html) describe these controls.

| Documented control | ToneRelay design and acceptance probe |
| --- | --- |
| Apply, Blur Amount | Default off. Zero amount must bypass inference and preserve codes. |
| Circle, Bubble, 5-blade, Ring, Anamorphic | Test point-source footprints on linear RGB and natural texture. |
| Cat Eye, Boost | Clip pupils according to radial position. Increase compact highlights without lifting white surfaces. |
| Focus Range, Subject, Point/Area | Movable interval with independent ends. Robust weighted depth selection on the subject or clicked region. |
| Visualize Depth, device depth | Warm near, cool far, identify focus. Validate direction and registration before offering device maps. |
| Refine Focus or Blur, Amount, Size, Feather, Flow | Reapply normalized corrections when the interval changes. Provide erase and edge guidance. |
| Adaptive presets, copy, previous and sync | Reanalyze each frame. Keep spatial corrections local by default. |

[Adobe Research](https://research.adobe.com/publication/estimating-spatially-varying-defocus-blur-from-a-single-image/) discusses estimating existing blur. Focus corrections here can only change added defocus. [Dr.Bokeh](https://arxiv.org/abs/2308.08843) motivates separate visibility and radiance treatment at partial occlusions. Our independent CPU design uses signed distance to a relative disparity interval, aperture convolution of premultiplied layers and far-to-near visibility. Normalized extension is an approximation for hidden textures.

## Model screen

Only [the registry](../../tone_relay/model_store.py) supplies runtime downloads, revisions, sizes, SHA-256 for each component and memory policy. Keep [locked dependencies](../../requirements.txt). Do not execute remote code or ship new weights. Apache-2.0 and MIT candidates require corresponding notices and checks on exports and third-party assets before redistribution. This is a screen of published terms and engineering hypotheses. No quality ranking or device throughput follows from parameter counts.

| Candidate and source | Signal, constraints and decision |
| --- | --- |
| [DA V2](https://github.com/DepthAnything/Depth-Anything-V2) | Small Apache-2.0. Keep FP32 and Q4 ONNX. RGB ImageNet normalized NCHW at multiples of 14, long edge 518. Relative disparity scaled at P4/P96, near = 1. Test saturation and tiny distant subjects. Base and Large weights are CC BY-NC 4.0, exclude from commercial path. |
| [DA3 Base](https://huggingface.co/depth-anything/DA3-BASE), [Mono Large](https://huggingface.co/depth-anything/DA3MONO-LARGE) | Both cards list Apache-2.0. Relative depth, 0.12B and 0.35B parameters. Test positive depth inversion, scale and invalid points before adapting. Roughly 480 and 1400 MB of FP32 weights alone. No pinned ORT conversion or measured memory yet. |
| [Depth Pro](https://huggingface.co/apple/DepthPro), [Depth Pro 2 B](https://huggingface.co/apple/DepthPro2-B) | Sharp metric depth candidates. Apple research [weight terms](https://huggingface.co/apple/DepthPro/blob/main/LICENSE) restrict product use. Do not infer weight rights from source code. |
| [MoGe](https://github.com/microsoft/MoGe) | Geometry, valid mask and version-dependent scale. Check z versus distance and alignment. CC BY-NC-SA 4.0 weights exclude commercial deployment. |
| [BiRefNet](https://huggingface.co/ZhengPeng7/BiRefNet), [HR](https://huggingface.co/ZhengPeng7/BiRefNet_HR), [HR matting](https://huggingface.co/ZhengPeng7/BiRefNet_HR-matting), [dynamic matting](https://huggingface.co/ZhengPeng7/BiRefNet_dynamic-matting) | MIT cards. General and HR segmentation confidence can aid selection. Matting variants target opacity. Test thin strands and holes separately. Doubling both axes quadruples input pixels. Only registered Lite has a local 1024 square ONNX path with sigmoid logits. |
| [ViTMatte](https://huggingface.co/hustvl/vitmatte-small-composition-1k), [MODNet](https://huggingface.co/Xenova/modnet) | ViTMatte card lists Apache-2.0, requires RGB and a trimap. Existing Apache-2.0 MODNet adapter estimates portrait opacity. Guard against background people and false opacity across glasses. |

Compare identical TIFFs on CPU, M4 and RTX 3080 before enabling new candidates. Score per-person depth order and within-person spread, hair and white/pink/silver wig edge error, veils, glasses, gaps, small items and far architecture separately. Record first and warm inference, process RSS and device allocation, provider profile and disabled-provider CPU replay. Core ML, DirectML and CUDA operator coverage, peak activation budgets, native performance and redistribution of any new export remain open. Metal color processing does not imply Metal bokeh.
