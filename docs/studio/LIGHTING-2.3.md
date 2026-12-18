# ToneRelay Studio 2.3 • Visual lighting and Tyndall beams

The 2.3 work starts at the 2.2 RC source snapshot `b4abf23158211f372497d688ac3bdf03abd508ff`. This note covers the renderer, panel and Linux photo tests. Canvas input, installer and native device acceptance run separately.

## Working with the panel

In **Light Studio → Tyndall · Light rays**, apply a preset or switch on **Enable rays**. Applying a preset makes one editable change. Select **Background** to preserve the subject. The default 65% strength and 55% density make a new beam visible on a typical background. An image entirely occupied by a protected subject may still show no beam. Check the source position, direction and range before reducing occlusion. Disabling rays retains their parameters.

- **繁體中文**　在「光影工作室 → 丁達爾／體積光」選擇「森林斜光」並按「套用」。需要更細的光束時，可縮小「光束寬度」或展開「進階光束設定」調整間距。背景模式會保護主體。
- **简体中文**　在「光影工作室 → 丁达尔／体积光」选择「森林斜光」并按「套用」。需要更细的光束时，可缩小「光束宽度」或展开「高级光束设置」调整间距。背景模式会保护主体。

Choose **Multiple Lights** for up to four emitters. Add, duplicate, move beyond the image, disable or remove each lamp independently. A duplicate is offset to keep both handles accessible. The colored square shows the custom tint before the temperature setting is applied. With no lamps, the empty panel collapses so the single-light and bloom controls below remain accessible.

## Reproduction and implementation

The former volume control started at zero intensity. Its renderer traced the maximum occlusion along the full ray. With a 108 × 160 inverse-depth fixture, depth set to 1 over rows 13–26 and columns 54–67 around the source and zero elsewhere, the old maximum shaft opacity was exactly zero. The regression test requires a peak above 0.1 on the background and zero on the blocker. The panel now has an explicit toggle and seven editable presets.

The new renderer computes a fan or parallel array on the relative depth plane, with angles measured clockwise from image right. Length is in fractions of the longest side. The spread slider controls the fan half-angle from 7° to 76° or the projected span in parallel mode. The nearest opening in the array determines the beam core and edge. Width, spacing, softness and count are independent. Density controls optical depth, haze adds a soft component confined to the same envelope, and the seed makes the particles reproducible.

A 24-sample screen-space visibility pass combines inverse depth with the subject matte. Near the source it decreases the influence of ambiguous occluders. The final holdout happens **after** filtering so opaque subject pixels remain protected in background mode. The angular response approximates Henyey–Greenstein scattering with a bounded lobe and projected direction. Beer–Lambert transmittance modulates the beam. The result is blended into display-linear RGB with existing highlight protection. This single-image approximation lacks metric depth, hidden geometry, physically measured haze and multiple scattering.

Immutable model depth grids up to 518 pixels cache their derived normals, limited to one surface per worker. The interactive preview uses the available depth and subject maps. Without cached depth the existing live path waits for the settled preview to run inference. Switching off the entire rig avoids requesting its AI masks.

Pre-2.3 active shaft edits retain the old algorithm until the user alters a shaft parameter or applies a preset. Undo can restore the old settings. A rollback to 2.2 should use a backup of the prior edit database. That version cannot interpret new controls, inactive lamps or off-frame coordinates. Photos are never rewritten by the benchmark.

## Evidence

Run from the source root in the project environment with the pinned FP32 Depth Anything V2 Small files and bundled U²-Net-P present. Supply the five local JPEGs named by their Unsplash photo IDs as recorded in [the measured JSON](../../benchmarks/results/lighting23-linux.json). The remote CDN may re-encode a file, so compare SHA-256 before interpreting a rerun. Neither photos nor rendered proof strips are included in source.

```sh
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -p 'test_lighting*.py' -v
PYTHONPATH=. python benchmarks/lighting23.py /path/to/photos /path/to/fp32-c3b67641 --proof /tmp/lighting-proof > /tmp/lighting.json
```

The Linux x86-64 CPU run passed 18 tests with no skips, including a trilingual Qt offscreen panel, real edit codec round trips, disabled identity, deterministic particles, a change in rendered pixels from each control, semantic holdouts and cache invalidation. A manual 339-pixel panel review with the desktop stylesheet found an empty panel reserving 568 pixels. After the height correction the same empty panel used 135 pixels in the Traditional Chinese test.

The following table measures the peak of the shaft opacity plane. Both paths run in the current checkout with identical image, depth and matte inputs. The compatibility path ignores new parameters as the original renderer did. These numbers measure effect visibility and do not rate photographic quality.

| Photograph | Preset | 2.2 compatibility | 2.3 | 520 px proxy (ms) |
|---|---|---:|---:|---:|
| Forest | Forest sunbeams | 0.061 | 0.260 | 57.217 |
| Window | Window light | 0.162 | 0.284 | 59.418 |
| Backlit portrait | Backlit haze | 0.145 | 0.303 | 60.149 |
| Indoor architecture | Cathedral rays | 0.208 | 0.389 | 61.378 |
| Concert | Stage spotlight | 0.242 | 0.501 | 58.578 |

On each 960-pixel-wide JPEG, the settled preview and independently read 16-bit TIFF matched pixel-for-pixel. Moving the beam changed the settled result, and the proxy at the new angle differed from its effect-off control. The settled preview reused the same depth and subject arrays. Disabling the effect restored the input pixels and each source SHA-256 was unchanged. The field-only medians across 20 runs per path were 24.66 ms and 24.95 ms respectively. Proxy timings are single CPU samples that exclude model inference and UI event handling.

Reviewing the downsampled contact sheets showed separate forest shafts, a more concentrated concert beam, a protected portrait face with peripheral haze and a stronger light fan inside the corridor. The window shot is subtler over clipped panes. The presets use manual positions and may require alignment with actual openings. The photographic review has no ground-truth lighting. Visibility and depth errors can cause halos around fine hair and small occluders. This test does not establish full-RAW versus reduced-preview parity or verify native Metal, CUDA, Apple M4, Intel Mac or Windows behavior.

## Research and sources

- Pharr, Jakob and Humphreys, *Physically Based Rendering*, fourth edition, [Transmittance](https://pbr-book.org/4ed/Volume_Scattering/Transmittance) and [Phase Functions](https://pbr-book.org/4ed/Volume_Scattering/Phase_Functions). The implementation uses relative screen-space distances and an artistic normalized response.
- Kenny Mitchell, [Volumetric Light Scattering as a Post-Process](https://developer.nvidia.com/gpugems/gpugems3/part-ii-light-and-shadows/chapter-13-volumetric-light-scattering-post-process), *GPU Gems 3*, chapter 13. This implementation independently samples a depth and matte visibility plane. No shader source was copied.
- [Unsplash license](https://unsplash.com/license) for the individually retrieved evaluation images. Provenance, image hashes, model versions and tensor hashes are recorded in the JSON. No new model weights or software dependencies were added by this change.
