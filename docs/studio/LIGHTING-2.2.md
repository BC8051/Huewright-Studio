# Lighting Studio 2.0

Build 20200 adds up to four movable point, directional, spot, softbox or ring lights. Point and area sources fall off with distance. Directional lights use a parallel incoming direction. Spots add a cone with a feathered edge. Softbox and ring lights sample rectangular and circular emitters. Azimuth is measured clockwise from the right of the image. The controls use image coordinates and relative depth. Lamp color uses a simple three-wavelength approximation, with 6500 K neutral.

Lights can target the whole image, a relative depth range, the subject, or the background. The subject and background scopes use the existing selection model. Light shafts use relative inverse depth and sample along the screen-space path to the light. The default background scope also uses the subject matte to protect foreground clothing and other details. Beam density controls the optical depth and the amount of visible scattering.

The implementation works in display-linear RGB. It saves settings inside schema-v1 edits, and an empty new rig preserves the 2.1 point-light result. It rolls exposure into the existing highlight shoulder and protects clipped colors. The CPU evaluates the field at depth-map resolution and the renderer composites it at output resolution.

Relative depth from a single image leaves material response, indirect light and occlusion behind visible surfaces uncertain. The approximate volume samples screen space. Thin, missegmented, or transparent structures can still produce artifacts. Generative relighting, calibrated physical lamps and full-scene shadow rendering remain open.

## Research

- Pharr, Jakob and Humphreys describe Lambertian diffuse reflection, positional and spot emitter geometry, and beam transmittance. The approximation uses image-space normals, bounded distance falloff, and an extinction term. [Diffuse Reflection](https://pbr-book.org/4ed/Reflection_Models/Diffuse_Reflection) · [Point Lights](https://pbr-book.org/4ed/Light_Sources/Point_Lights) · [Transmittance](https://pbr-book.org/4ed/Volume_Scattering/Transmittance)
- Mitchell demonstrates screen-space scattering with an occlusion mask. ToneRelay samples a learned relative-depth map and an optional semantic matte with its own CPU implementation. [Volumetric Light Scattering as a Post-Process](https://developer.nvidia.com/gpugems/gpugems3/part-ii-light-and-shadows/chapter-13-volumetric-light-scattering-post-process)

## Evidence

- Nine lighting unit tests passed on Linux, covering the v2.1 point-light regression, identity when disabled, state validation, multiple lights, directional and spot geometry, clipping, local scope, and foreground occlusion.
- The verified FP32 depth model and U²-Net-P each ran locally on the 512 × 512 bundled demo photograph. Among 143,014 depth-grid samples selected by the subject matte at 0.99 or greater, mean shaft alpha fell from 0.0604264 with depth alone to zero with depth and subject protection. This measures the generated veil on the model-selected area. Ground truth for segmentation accuracy and physical lighting remains unavailable. A side-by-side review of that demo confirmed that the dark collar no longer picked up the beam veil.
- Five same-host timing samples gave a median of 48.96 ms for the legacy point-light calculation and composite. The new two-light rig plus shafts took 53.88 ms median for field construction and 43.31 ms median for map scaling and composite. Cold depth and subject inference took 810.79 ms and 372.52 ms respectively. Warm depth inference had a 495.53 ms median and a 544.11 ms p95. Peak process RSS was 590.66 MiB including both model sessions. These timings cover the separate kernels on a shared Linux x86-64 worker using ONNX Runtime 1.23.2 CPU, OpenCV 4.13.0 with one OpenCV worker thread, NumPy 2.3.5 and Python 3.12.16.
- No native Mac or Windows speed, GPU acceleration, commercial application match, or clinical-quality portrait result is inferred from this benchmark. The benchmark creates a reproducible comparison strip for manual review. [Raw timing samples, hashes and parameters](LIGHTING-2.2-BENCHMARK.json)

Run the component tests with `python -m unittest discover -s tests -p test_lighting22.py -v`. For the real-image benchmark, point `PYTHONPATH` to the repository, then run `python tests/benchmark_lighting22.py DEMO_JPEG MODEL_STORE --runs 5` with the pinned depth and subject models installed.

## Optical diffusion

- Orton uses multiplied crisp and defocused exposures with a display-linear highlight shoulder. The effect follows the photographic idea of combining an in-focus exposure with an out-of-focus exposure. [Michael Orton's account of the original slide technique](https://www.canadiannaturephotographer.com/Michael_Orton.html)
- Black Mist uses highlight-gated multiscale spread with reduced scatter in deep shadows. Glimmer also spreads midtone energy to create a softer, broader veil. The controls approximate styles described by optical filter makers. Measured filter or spectral equivalence remains open. [Tiffen diffusion guide](https://tiffen.com/pages/diffusion-guide)
- The diffusion compositor supports a per-pixel blend weight and uses zero strength as an exact bypass. Three component tests verify the preset response, radius, preserved white point and mask behavior. The mean absolute linear RGB change on the same demo photograph at 60% amount and 35% radius was 0.040599 for Orton, 0.007697 for Black Mist and 0.032507 for Glimmer. These differences measure the effect strength, with no calibrated optical reference.
