# Huewright Studio

**Formerly ToneRelay**, renamed in December 2026. Features, your edits and the licences are unchanged.

[繁體中文](README.md) · [简体中文](README.zh-CN.md) · **English**

An offline RAW/JPEG photo editor for Mac (Apple silicon and Intel) and Windows. Every edit is nondestructive: your original files are never rewritten, and your photos and settings stay on your own computer.

[![Latest release](https://img.shields.io/github/v/release/BC8051/Huewright-Studio?label=latest%20release)](https://github.com/BC8051/Huewright-Studio/releases/latest)
![Platforms](https://img.shields.io/badge/platforms-macOS%20%7C%20Windows%20x64-555)

![ToneRelay Studio 2.4, Develop page](docs/readme/03-fine-tuning.jpg)

> The current download, **2.4.0, still uses the old name**: its files, app and interface say ToneRelay. The new name starts with 2.5.
>
> Screenshots on this page come from the official release **2.4.0 (Build 20410)** with the interface in Traditional Chinese; switch to English under **Language** in the menu bar. The sample photos are from the Kodak test image suite (see [Sample photos](#sample-photos)).

## Contents

- [Features](#features)
- [Download and install](#download-and-install)
- [Getting started](#getting-started)
- [Keyboard shortcuts](#keyboard-shortcuts)
- [Known limitations](#known-limitations)
- [Release history](#release-history)
- [For developers](#for-developers)

## Features

| Feature | What it does |
| --- | --- |
| **RAW development** | Three engines: Legacy, FP32 and the optional Native C++ CPU engine. Fujifilm X-Trans, Sony/Canon and other Bayer RAW files, HEIF/HIF, JPEG, TIFF, PNG |
| **Color Match** | Take the look from one to eight reference photos and apply it to the current photo or a whole batch, with skin-tone and scene-color protection; .cube LUTs work too |
| **Develop** | Panels follow the order of Lightroom's edit panel: Basic, Tone Curve, Color Mixer, Color Grading, Detail, Effects, Mask |
| **AI masks** | Subject, people, background, sky, near/far depth; combine with union, intersect and subtract |
| **Film Lab** | More than 200 film and darkroom looks; import Lightroom .xmp presets; color and black-and-white negative conversion |
| **Portrait** | Skin smoothing, under-eye circles, local brightening and darkening, flyaway hair removal and more |
| **AI Removal & Repair** | Remove passers-by, wires and clutter with the local LaMa model; draw a closed loop to select an area |
| **Lens Blur (experimental)** | Bokeh from on-device depth estimation, with bokeh shapes, focus range and separate foreground/background blur |
| **Creative Rays** | Seven light effects (window light, forest light, backlit sun, stage spotlight and more), up to four lights, each with its own color temperature or custom color |
| **Export** | JPEG, PNG, TIFF, WebP, PSD, DNG; size, output sharpening, watermark, and which capture and copyright metadata to keep |

The interface is available in Traditional Chinese, Simplified Chinese and English (menu bar › **Language**).

## Download and install

Download the full ZIP for your computer from the [**latest release**](https://github.com/BC8051/Huewright-Studio/releases/latest). Each ZIP includes its runtime and models and works offline once extracted. It is a full installer, not a patch.

| Computer | File | How to open |
| --- | --- | --- |
| Mac with Apple silicon (M series) | `ToneRelay_<version>_Mac_AppleSilicon.zip` | Extract, then open `ToneRelay.app` |
| Mac with Intel | `ToneRelay_<version>_Mac_Intel.zip` | Extract, then open `ToneRelay.app` |
| Windows 10/11 (64-bit) | `ToneRelay_<version>_Windows_x64.zip` | Extract the **whole folder**, then open `ToneRelay.exe` |

System requirements from the quick-start file in the package: macOS 13 or later for Apple silicon, macOS 14 or later for Intel. There is no native Windows ARM64 build.

### First launch on a Mac

The Mac app has an ad-hoc signature and is **not notarized by Apple**. If macOS says the developer cannot be verified, open **System Settings › Privacy & Security**, check that the app is ToneRelay, and click **Open Anyway**.

### Upgrading

1. Quit the old version and back up your catalog, XMP files, presets, models and settings.
2. Extract the new ZIP into a **new folder**. Do not overwrite the old version.
3. Open the new version. Your existing edits are read automatically.

### Rolling back

Quit the new version, open the old one (or extract the old ZIP again), and restore the backup from step 1. When an older version finds settings it does not know, it skips them instead of crashing.

### Verifying a download

Every release page lists the SHA-256 of each ZIP:

```bash
# macOS
shasum -a 256 ToneRelay_2.4.0_Mac_AppleSilicon.zip
# Windows (PowerShell)
Get-FileHash ToneRelay_2.4.0_Windows_x64.zip -Algorithm SHA256
```

## Getting started

### 1. Add photos and browse folders

![Grid View](docs/readme/01-grid.jpg)

- Pick a folder under **Photo Folders** on the left, or click **＋ Add Photos**.
- Below the photo area, switch between **Grid View** and the single-photo view. In Grid View, **double-click a thumbnail** to open it.
- In the single-photo view, **Original / Compare / Edited** change what you see. In Compare, drag the divider.
- Shift-click selects a range; ⌘/Ctrl-click adds single photos. Right-click a thumbnail to copy settings, paste them to the selection, or reset to the original.
- Edits are saved automatically in a local catalog. Your original files are never changed.

### 2. Color Match: borrow the colors of another photo

![Color Match](docs/readme/02-color-match.jpg)

1. Open the **Color Match** tab at the top.
2. Click **Choose Reference or LUT…** and pick a photo you like (or a .cube LUT).
3. Click **Analyze and Match**. To process several photos, select them below and click **Batch Color Match**.
4. Fine-tune with **Match Brightness**, **Match Color** and **Protect Skin Tones**.

> For photos from different scenes, keep the default **Cross-scene · Preserve Scene Colors**. It carries over the shared color mood without copying the reference's sky or clothing colors onto your photo.

### 3. Develop

![Develop](docs/readme/03-fine-tuning.jpg)

The **Develop** tab follows the order of Lightroom's edit panel:

- **Basic**: Profile (apply a built-in film look or an imported LUT/XMP directly), White Balance, Exposure, Contrast, Highlights, Shadows, Whites, Blacks, Texture, Clarity, Dehaze.
- **Tone Curve**, **Color Mixer** (hue/saturation/luminance), **Color Grading** (shadows/midtones/highlights).
- **Detail** (AI Denoise), **Effects** (Post-Crop Vignetting, Grain), **Mask** (AI subject, people, background, sky, or linear/radial gradients).

Tips: **double-click any slider** to reset it; double-click a group title to reset the group; every group can be collapsed.

### 4. Film Lab

![Film Lab](docs/readme/04-film.jpg)

In the **Film Lab** tab, search by film name or brand (for example Portra, Velvia, Tri-X) and click a look to preview it on the current photo. Click **Apply to Current** or **Apply to Selection** to keep it, then adjust **Amount**, **Film Grain** and the other sliders. **Import LUT / XMP…** adds your own presets.

### 5. Lens Blur (experimental)

![Lens Blur](docs/readme/05-lens-blur.jpg)

1. Open the **Lens Blur** tab and tick **Apply Lens Blur**. The first time, Huewright analyzes depth, which takes a few seconds.
2. Set **Blur Amount** and choose a **Bokeh** shape. Use **Foreground blur**, **Background blur** and **Focus transition** to shape the depth of field.
3. **Visualize Depth** shows what the app thinks is near and far. **Mark low-confidence depth** hatches the least reliable areas.
4. Fix wrong edges by hand with the **Focus** and **Blur** brushes below.

> [!WARNING]
> Lens Blur is still experimental and **does not yet match Lightroom's bokeh quality**. Hair and body edges can be blurred by mistake, so zoom in and check before you export.

### 6. Creative Rays

![Creative Rays](docs/readme/06-creative-rays.jpg)

1. Open the **Creative Rays** tab and tick **Enable Creative Rays**.
2. Under **Light mode**, choose window light, forest light, backlit sun, stage spotlight, top light column, indoor smoke or soft ambient light. Switch between **Natural** and **Dramatic** at the top.
3. **Drag the dot** on the photo to move a light (it can go outside the frame) and **drag the arrow tip** to change its direction.
4. Under **Light Color**, use a color temperature (2000–12000 K) or pick a custom color on the color wheel. **Add** creates up to four lights.

> Rays are added to the scene before Lens Blur, so rays in the background go out of focus along with it.

### 7. Export

- **Export…** (top right) exports the current photo; **Batch Export…** exports every selected photo.
- Choose JPEG, PNG, TIFF, WebP, PSD or DNG, and set the long edge, output sharpening, watermark, and which capture and copyright metadata to keep (size, sharpening and watermark apply to JPEG, PNG, TIFF, WebP and PSD).

### 8. Model Library

**Model Library** (top right) lets you view, switch and repair the local AI models (depth, subject segmentation, LaMa inpainting and so on). The official packages already include the models they need, so there is normally nothing to download.

## Keyboard shortcuts

On a Mac, use ⌘ instead of Ctrl.

| Shortcut | Action |
| --- | --- |
| Ctrl+K | Search tools |
| Ctrl+Shift+G | Grid View |
| Ctrl+Alt+F | Focus view (hide all side panels) |
| F7 / F8 / F6 | Hide or show the folder list / edit panel / filmstrip |
| Ctrl+Shift+C / Ctrl+Shift+V | Copy / paste edit settings |
| Ctrl+Z | Undo (Redo: Ctrl+Y on Windows, ⌘⇧Z on Mac) |
| Double-click a slider | Reset that slider |

## Known limitations

- **Lens Blur** is experimental and below Lightroom quality; hair and body edges may need manual fixes.
- **Creative Rays**: the foreground can look hazy, high-key photos can fade, and forest rays can look too regular. It runs on the CPU only.
- The Mac app is not notarized. Acceptance testing on a physical Apple M4 and an NVIDIA RTX 3080 is not finished, and GPU acceleration is not enabled.
- **Portrait V2** is a research feature and is off by default. Some of its models allow non-commercial use only; the license terms are shown before it is enabled.

Each release page has the full list.

## Release history

See each [release page](https://github.com/BC8051/Huewright-Studio/releases) for full notes and SHA-256 checksums.

### 2.4.0 · Build 20410 (2026-12-18) · [Download](https://github.com/BC8051/Huewright-Studio/releases/tag/v2.4.0)

**Interface**
- Collapse arrows around the photo area hide the folder list (F7), edit panel (F8) and filmstrip (F6).
- Develop now follows the order and grouping of Lightroom's edit panel. **Profile** can apply film looks, imported .cube LUTs or Lightroom .xmp presets directly.
- The reference photo area moved to the top of the Color Match tab and can be collapsed. A quieter, professional color scheme throughout.

**Loading speed**
- Selecting a RAW file shows the camera's embedded preview first (about 0.1–0.3 s), then swaps in the developed image.
- The next and previous photos are decoded in the background, so switching is nearly instant.
- Thumbnails load on several threads and are cached locally. Camera HEIF/HIF thumbnails now use the embedded JPEG, about 40× faster.

**New**
- **Creative Rays** tab: 7 light effects × Natural/Dramatic, up to 4 lights, each with a color temperature (CIE Planckian locus) or custom color, draggable on the photo.
- **Lens Blur**: native CPU acceleration; new foreground blur, background blur and focus transition; a low-confidence depth marker.
- **Portrait V2** (research, optional): models download only after you accept their terms; sliders for skin, 28 face and feature controls, 13 body controls.
- **AI color matching**: precise same-scene matching (research) and gentle style suggestions, both off by default.
- Fujifilm X-Trans Legacy decoding now uses a single thread, so the same RAF gives the same result every time (slightly slower).

### 2.3.3 · Build 20303 (2026-12-16) · [Download](https://github.com/BC8051/Huewright-Studio/releases/tag/v2.3.3)

- Fixed FP32 previews of Sony, Canon and other Bayer cameras: red and blue were offset by about a quarter of a preview pixel, so previews looked softer than the full development. Full-size development and exports are unchanged.
- At fit-to-window zoom, FP32 Bayer previews no longer exaggerate the RAW noise reduction slider.

### 2.3.2 · Build 20302 (2026-12-15) · [Download](https://github.com/BC8051/Huewright-Studio/releases/tag/v2.3.2)

- New optional **RAW Lab · Native C++ CPU** development. Legacy and FP32 remain, and the default is unchanged.
- Drawing a closed shape with the object removal brush now selects the area inside it.
- The single light, multi-light, AI relighting and Tyndall rays editors were temporarily removed. Existing photos still play back their lighting.

### 2.3 · Build 20301 (2026-12-13) · [Download](https://github.com/BC8051/Huewright-Studio/releases/tag/v2.3.0)

- New **Lens Blur**: bokeh from on-device depth, five aperture shapes, cat's-eye, highlight boost, brush touch-ups and full-size export.
- New offline Tyndall rays and canvas lighting with draggable direction and range, including off-frame light sources.
- A separate AI Removal & Repair workspace, experimental passer-by removal, and an optional MODNet portrait matte.
- GitHub update center, tool search in three languages, resizable side panels and focus view.
- Better tile blending for large LaMa selections; the selection is kept when inference fails or is cancelled.

### 2.2 RC 1 · Build 20200 (2026-12-12, release candidate) · [Download](https://github.com/BC8051/Huewright-Studio/releases/tag/v2.2.0-rc.1)

- X-Trans FP32 previews and full-size output share the native CFA development.
- Multi-reference color matching checks for consensus and protects the original scene colors.
- Light Studio: multiple lights, volumetric light with depth occlusion, three optical diffusion styles.
- Bundled BiRefNet Lite for fine subject masks, four quality profiles in the Model Library, and mask union, intersect and subtract.
- Portrait local brightening and darkening; ratings, labels and filters; export sharpening, encoding options and metadata choices.

### 2.1 · Build 20100 (2026-12-12) · [Download](https://github.com/BC8051/Huewright-Studio/releases/tag/v2.1)

- New **Model Library** at the top right to view, switch and manage local models; the full ZIP includes 13 model versions.
- Light Studio › AI relighting: depth from Depth Anything V2 with an adjustable point light.
- Background repair and flyaway removal can use LaMa FP32.

### 2.0.0-beta.1 and Builds 20006–20010 (early test builds)

- Per-photo FP32 RAW development; color and black-and-white negative conversion; a local model center (SHA-256 checks, resumable downloads, rollback).
- Color matching from one to eight reference photos; under-eye circle and eye-bag retouching; progress, time remaining and cancel.
- Three-language interface, export watermarks, live RAW white-balance preview with a separate original/edited comparison, and preview stability fixes.

### 1.8.1 (2026-12-12) · [Download](https://github.com/BC8051/Huewright-Studio/releases/tag/v1.8.1)

- The first full offline installer release, with 10 bundled ONNX models and its runtime. [Source](https://github.com/BC8051/Huewright-Studio/tree/release/1.8.1)

## For developers

- Every official release includes a rebuildable source ZIP (`ToneRelay_<version>_Source.zip`) with its SHA-256.
- The `main` branch keeps the verified Build 20009 source (origin and hashes in [BASELINE.json](BASELINE.json)). For the code of each release, see the matching [tag](https://github.com/BC8051/Huewright-Studio/tags).
- Model weights and other large assets are restored from verified sources listed in [SOURCE_ASSETS.json](SOURCE_ASSETS.json) and are not stored in Git. Third-party components and licenses: [第三方來源.txt](第三方來源.txt).
- Builds and tests: [GitHub Actions](https://github.com/BC8051/Huewright-Studio/actions).

## Sample photos

The photos in the screenshots come from the [Kodak Lossless True Color Image Suite](https://r0k.us/graphics/kodak/), which Kodak released for unrestricted use (images kodim11, 13, 21, 22, 23 and 24). They were upscaled and edited in ToneRelay 2.4.0.
