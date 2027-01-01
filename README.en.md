# Huewright Studio

**Formerly ToneRelay**, renamed in December 2026. Your edits carry over automatically.

[繁體中文](README.md) · [简体中文](README.zh-CN.md) · **English**

An offline RAW/JPEG photo editor for Mac (Apple silicon and Intel) and Windows. Every edit is nondestructive: your original files are never rewritten, and your photos and settings stay on your own computer.

[![Latest release](https://img.shields.io/github/v/release/BC8051/Huewright-Studio?label=latest%20release)](https://github.com/BC8051/Huewright-Studio/releases/latest)
![Platforms](https://img.shields.io/badge/platforms-macOS%20%7C%20Windows%20x64-555)

![Huewright Studio 3.0, Edit page](docs/readme/3.0/en/02-edit.jpg)

> The text on this page is for the stable release **3.2.0 (Build 32000)**. The screenshots are from 3.0.0: most of it looks the same, but the buttons new in 3.1 and 3.2 are missing. Sources of the sample photos are listed at the end.

## Contents

- [Features](#features)
- [Download and install](#download-and-install)
- [Tutorial](#tutorial)
- [Keyboard shortcuts](#keyboard-shortcuts)
- [Known limitations](#known-limitations)
- [Release history](#release-history)
- [For developers](#for-developers)

## Features

| Feature | What it does |
| --- | --- |
| **RAW development** | Fujifilm X-Trans, Sony/Canon and other Bayer RAW files; six looks (one adapts to the photo), sharpening, noise reduction and false-color suppression; the lens corrections stored in Fujifilm, Sony, Nikon Z and Panasonic files |
| **Edits travel with the photo** | Edits, ratings, flags and tags are saved automatically in an .xmp beside each photo, so they move with the folder |
| **Culling** | Ratings, flags, tags and filters; Eyes Only zooms straight to the eyes in every photo |
| **AI RAW Denoise** | A noise-reduction model that keeps detail, downloaded after you agree to its license |
| **Crop and geometry** | Crop, rotate, straighten, distortion and perspective sliders, plus automatic and guided Upright |
| **Edit panel** | Profile, Light, Color, Effects, Detail and Mask, in an order close to Lightroom's |
| **Presets** | More than 200 film and darkroom looks; imports .xmp and .cube; color and black-and-white negative conversion |
| **Color Match** | Take the look from one to eight reference photos and apply it to one photo or a batch, or only to skin, hair or clothes |
| **AI masks** | Subject, people, background, sky, architecture, vegetation, mountains, water, ground, near and far; add to, subtract from or intersect any mask, and set its texture, clarity and color grading |
| **Portrait** | Skin smoothing, flyaway hair, eye veins, face and body shape, even backdrops, smooth clothes and more |
| **AI Removal & Repair** | Draw round passers-by, wires or clutter and an on-device model fills in the background; you can work on another photo meanwhile |
| **Lens Blur (experimental)** | Bokeh from on-device depth estimation |
| **Multiple Lights** | Add up to four lamps to a photo, dim the ambient light and cast shadows |
| **Photo management** | Virtual copies, albums, steps and snapshots, filter and sort by capture data, groups of similar photos, two photos side by side, import from a memory card, client selection |
| **Export** | Several versions at once; borders, padding, collages and before/after pictures; Display P3 and Adobe RGB; edit in Photoshop and bring the result back |
| **Portrait and picture** | One person of several, character colors, eye makeup, face form, sky replacement, petals / snow / sparks / rain, blue / orange / green mist |
| **Creative Rays** | Seven light effects with up to four lights; adjustable width, intensity and color |
| **Protecting your edits** | A daily backup of the edit catalog, earlier XMP versions, and edits that follow renamed or moved photos |
| **Export** | JPEG, PNG, TIFF, WebP, PSD and DNG, with size, sharpening, watermark and metadata settings |

The interface is available in Traditional Chinese, Simplified Chinese and English (menu bar › **Language**).

## Download and install

Download the ZIP for your computer from the [**latest release**](https://github.com/BC8051/Huewright-Studio/releases/latest). Each ZIP is the complete program with its runtime and basic models, and works offline once extracted.

| Computer | File | How to open |
| --- | --- | --- |
| Mac with Apple silicon (M series) | `Huewright_3.2.0_Mac_AppleSilicon.zip` | Extract, then open `Huewright.app` |
| Mac with Intel | `Huewright_3.2.0_Mac_Intel.zip` | Extract, then open `Huewright.app` |
| Windows 10/11 (64-bit) | `Huewright_3.2.0_Windows_x64.zip` | Extract the **whole folder**, then open `Huewright.exe` |

You need macOS 13 or later for Apple silicon and macOS 14 or later for Intel. There is no native Windows ARM64 build.

### First launch on a Mac

The Mac app has an ad-hoc signature and is **not notarized by Apple**. If macOS says the developer cannot be verified, open **System Settings › Privacy & Security**, check that the app is Huewright, and click **Open Anyway**.

### First launch on Windows

The Windows app is not code-signed. If "Windows protected your PC" appears, click **More info** and then **Run anyway**. Extract the **whole ZIP** first; do not start the app from inside the archive.

### Upgrading

1. Quit the old version and back up your catalog, XMP files, presets, models and settings.
2. Extract the new ZIP to a **new folder**. Do not overwrite the old version.
3. Open Huewright. Your existing edits load automatically. They are copied once, so use the new version only from then on: edits made in the old version afterwards do not appear in the new one.
4. Version 3.1 writes `.xmp` files beside your photos (the original photos are never changed). To turn this off, open Preferences (Ctrl+,) and clear "Save the settings beside each photo while editing (XMP)".

Versions from before the rename (ToneRelay) are not notified of this update, so download it manually. The default look of RAW photos has changed: read [what changed in 3.0.0](https://github.com/BC8051/Huewright-Studio/blob/v3.0.0/docs/studio/RELEASE-3.0.0.en.md#changed) before you upgrade.

### Rolling back

- **Back to 3.1 or 3.0**: 3.0, 3.1 and 3.2 use the same folder, so your edits are still there. Features that only the newer version has have no effect, and photos that use them will look different. The virtual copies, snapshots, albums and rules of 3.2 are not shown by the older versions and are there again when you return to 3.2.
- **Back to 2.4 or earlier**: your edits from before the upgrade are still in its own folder.

Quit Huewright and open the old version. Restore XMP files that the new version has rewritten from the backup of step 1. The [installation guide](https://github.com/BC8051/Huewright-Studio/blob/v3.2.0/docs/studio/INSTALL.en.md) says where the data is.

### Checking a download

Each release page lists the SHA-256 of its ZIPs. Check yours with:

```bash
# macOS
shasum -a 256 Huewright_3.2.0_Mac_AppleSilicon.zip
# Windows (PowerShell)
Get-FileHash Huewright_3.2.0_Windows_x64.zip -Algorithm SHA256
```

## Tutorial

Shortcuts are written for Windows. On a Mac, use ⌘ instead of Ctrl.

### 1. Find your way around

- The **right edge** holds the tools: Edit, Crop, Presets, Match, Portrait, Remove, Mask, Optics, Blur and Beams. Click one to open its panel and click it again to close it.
- The **left edge** holds Photo, Folder, Filter and Model.
- The **top center** switches between Grid, Photo and Compare.
- To find a function, press **Ctrl+K** and search, or press **?** for every shortcut.

### 2. Add and pick photos

![Grid view](docs/readme/3.0/en/01-grid.jpg)

1. Drag photos into the window, or click Folder on the left edge and choose a folder.
2. Press **G** to see all photos. Double-click one or press **D** to see it alone, and use **← →** to move between photos.
3. Press **Z** to pick, **X** to reject and **U** to remove the flag. Press **1–5** to rate and **0** to clear the rating.
4. Press **Y** to see only the eyes: each cell of the grid shows the eyes, and the single view zooms straight to them. Press it again to see the whole photo. **N** goes to the next face, and **Shift+Y** shows the developed photo at 100%. If the wrong place is shown, right-click and choose The Eye Is Here.
5. Filter by flag, rating, tag, or edited and unedited in the bar at the bottom. Edited photos have a small badge at the lower right.
6. Press **Delete** to delete a photo. After you confirm, it moves to Photo › Deleted Photos…, where you can restore it. The file stays on disk.

### 3. Basic adjustments

![Edit](docs/readme/3.0/en/02-edit.jpg)

1. Click **Edit** on the right edge, or press **E**.
2. Use Light for exposure, contrast, highlights and shadows; Color for white balance, vibrance and saturation; and Effects for texture, clarity and dehaze. For a starting point, press **Shift+A** for Auto Tone.
3. Press **\\** to see the original, or use Original / Compare / Edited below the photo.
4. **Double-click a slider** to reset it. Reset on a category heading resets only that category. **Ctrl+Z** undoes.

### 4. RAW detail, noise and lens corrections

![RAW detail](docs/readme/3.0/en/03-raw-detail.jpg)

Select a RAW photo and open Edit › Detail:

- **Look** sets the basic brightness and contrast of a RAW photo.

  | Option | When to use it |
  | --- | --- |
  | Standard | The default; follows the brightness of the camera's JPEG |
  | Scene exposure (brightness in line with Lightroom) | You want brightness close to Lightroom's default |
  | Scene exposure + protected highlights | The same, with more color kept in the highlights |
  | Scene exposure + lowered highlights | Backlight, windows or pale clothes, when highlights matter most |
  | Adaptive colour | You want a starting point set from the brightness, subject and sky of this photo; strength 0 to 200% |
  | Before 3.0 | To keep the look of earlier versions |

- **Lens Corrections** are applied automatically to RAW files from Fujifilm, Sony, Nikon Z and Panasonic, with the data in the file. The line below names the lens and what was corrected. Sony, Nikon Z and Panasonic photos edited before 3.1 keep their look. If the photo already has masks or brush strokes, you can use Vignetting only.
- **Sharpening** starts at 40 and **Colour Noise Reduction** at 25. If fine texture shows colored speckles, raise **False Colour Suppression**.
- **AI RAW Denoise** is for high-ISO photos. The first time you move it, its license is shown, and the model (about 58 MB) downloads after you agree. Try 70–100, release the slider and wait for "Applied to the picture". The first run on each photo takes longer.
- **AI Denoise** works on JPEG and RAW. If the result is too smooth, raise its Detail slider. Use one of the two AI denoisers at a time.

### 5. Crop, straighten and correct perspective

![Crop and geometry](docs/readme/3.0/en/04-crop.jpg)

1. Press **C** and drag the frame on the photo. Choose an aspect ratio below it.
2. Level the horizon with Straighten, or rotate by 90° with **Ctrl+[** and **Ctrl+]**.
3. For leaning buildings, click Auto, Level, Vertical or Full under **Upright**.
4. If that does not give a good result, click Guided and drag along lines that should be vertical or horizontal. Draw two to four. You can move their ends, or click a line and press Delete to remove it.
5. Tick Constrain Crop to keep white edges out. Press **Enter** to apply or **Esc** to cancel.

### 6. Presets and film looks

![Presets](docs/readme/3.0/en/05-presets.jpg)

1. Press **Shift+P**. Each thumbnail is your current photo with that look. Point at one to preview it on the photo.
2. Select one and click Apply to Current or Apply to Selection, then adjust Amount.
3. Add your own with Import files… or Import folder…, or drop .xmp / .cube files on the panel.
4. If an .xmp is made of slider values, click Expand to sliders to continue in the Edit panel.
5. **Photographed film**: click Negative Conversion and RAW Development… to turn color or black-and-white negatives into positives.

### 7. Match the color of another photo

![Color match](docs/readme/3.0/en/06-match.jpg)

1. Click **Match** on the right edge, then Choose Reference or LUT… and pick a photo you like.
2. Click **Analyze and Match**. For several photos, select them first and click Batch Color Match. With only one selected, it matches every photo in the list.
3. Adjust with Match Brightness, Match Color and Protect Skin Tones.
4. To change only part of the photo, choose Skin, Hair or Clothes under Apply to. You can choose more than one.

For a different scene, keep the default Cross-scene · Preserve Scene Colors. It does not force the reference's sky or clothing colors onto your photo.

### 8. Masks and portraits

- **Masks**: click Mask on the right edge, choose AI Subject, AI Person, AI Background, AI Sky or Brush, and click Add Mask. Press **L** for a linear gradient or **R** for a radial one; the covered area shows while you draw, and afterwards you drag the handles on the photo to adjust it. Press **O** to show the mask, and **[** or **]** to change the brush size.
- **Adding to and subtracting from a mask**: with a mask selected, click Add, Subtract or Intersect and choose a brush, a gradient or an AI selection. For example, select the person, then Subtract › Brush and paint over what was selected by mistake; holding Alt/Option while painting erases.
- **Adjusting a mask**: besides exposure and the other sliders, each mask has Texture, Clarity and Color Grading.
- **A ⚠️ beside a mask's name** means that the fine subject model is damaged or missing and a coarser one is in use. Click Model on the left edge, select BiRefNet Lite · Detailed Subject and click Download / Resume.
- **Portrait**: click Detect Main Person, then adjust skin, face or body. For studio photos, try Even Backdrop and Smooth Clothes under Skin › Backdrop & Clothes, starting at 50. For red vessels in the white of the eye, use Face & Makeup › Eye Veins.

### 9. AI Removal & Repair

1. Click **Remove** on the right edge, open the Objects tab and use AI repair brush · LaMa. For people you can also use Detect people on the People tab.
2. Paint over the object, or **draw a ring** round it: when you release, everything inside is selected, and the ends need not quite meet. If the object touches the photo's edge, draw in from the edge and back to it.
3. If too much is selected, tick Subtract and paint it away. To start again, click Clear selection.
4. Click Apply repair (Confirm removal on the People tab). You can go to another photo or folder while it is computed: it is finished in the background and applied to its own photo. If that photo was edited meanwhile and the repair cannot be applied, go back to it and click Repair Again.
5. To take a repair away, first choose it in the Applied regions list, then press **Delete** (or click Delete region). Regenerate computes it again. If you have not chosen it in the list, Delete deletes the photo.

> A repair that is still being computed when you quit is not kept. After repairing a large area with Spots & dust · Heal, check it at 100%.

### 10. Lens Blur (experimental)

![Lens Blur](docs/readme/3.0/en/07-lens-blur.jpg)

1. Click **Blur** on the right edge and tick Apply Lens Blur. The first time, depth analysis takes a few seconds.
2. Adjust Blur Amount and Bokeh. If the focus is wrong, use Subject Focus or Point or Area.
3. Grain matching gives blurred areas the photo's own grain back.
4. Correct edges with the Focus and Blur brushes.

> [!WARNING]
> Lens Blur is not at Lightroom's level yet. Hair and body edges can be blurred by mistake, so check them at 100% before exporting.

### 11. Creative Rays

![Creative Rays](docs/readme/3.0/en/08-creative-rays.jpg)

1. Click **Beams** on the right edge, tick Enable Creative Rays and choose a light mode.
2. Drag the dot on the photo to move the light and the arrow to change its direction.
3. For the top light column and stage spotlight, use Beam width and Intensity, or drag the beam's edges on the photo.
4. Set Light Color by color temperature or with the color wheel. You can use up to four lights.
5. To line a light up with a lamp, the sun or a window in the photo, click Snap to Nearest Bright Spot.
6. To light a photo as in a studio, open **Multiple Lights** under Optics on the right edge. Click Add Light and drag it on the photo. Dim Ambient Light makes the lamps stand out, and Shadow Softness sets the edges of the shadows.
7. For the look of a soft filter in front of the lens, use **Optical Diffusion** under Optics on the right edge. Choose Blue, Orange, Green or Black Mist Style and set Diffusion Strength. For the first three, 50 is about one filter. All of them are imitations.

### 12. Apply edits to other photos

1. On the finished photo, press **Ctrl+C** and tick the groups to copy. Modified Only ticks the ones you changed.
2. Select other photos and press **Ctrl+V**.
3. To copy everything at once, press **Ctrl+Shift+C**.

### 13. Export

![Export](docs/readme/3.0/en/09-export.jpg)

1. Click **Export…** at the top right (**Shift+E**) and choose the file type, size, quality and folder.
2. After that, **Ctrl+E** exports with the same settings right away.
3. With several photos selected, **Export…** exports those. **Batch Export…** (**Ctrl+Shift+E**) exports every photo in the list when only one is selected.
4. For several formats at once, DNG or .cube, click Classic Export Dialog at the bottom of the window.

### 14. Protect your edits

- **Daily backup**: after its first start each day, the app backs up the edit catalog and keeps the five newest copies. If the catalog is damaged, it uses them by itself to bring edits back and tells you how many. The copies are in:
  - Mac: `~/Library/Application Support/Huewright/Data/catalog-backups`
  - Windows: `%LOCALAPPDATA%\Huewright\Data\catalog-backups`
- **Edits travel with the photo**: about a second after a change, the settings are saved in an `.xmp` beside the photo (`DSCF0001.xmp` for RAW files, `DSCF0001.JPG.xmp` for JPEG and others). When you move photos, move the `.xmp` files with them. You can turn this off in Preferences (Ctrl+,).
- **Earlier XMP versions**: when an `.xmp` is replaced, the version before it is kept, up to ten per photo. To replace edits made in Lightroom with the ones here, use Photo › Save XMP for Selected RAWs (**Ctrl+Shift+S**). Click File › Earlier XMP Versions…, choose a time, and click Apply This Version's Settings or Save as XMP File….
- **Changed on two computers**: when the same photo was edited on both, the app asks. Use the XMP's Settings takes the version saved on the other computer; Keep the Edits Here leaves the photo as it is.
- **A photo changed by another program**: if it only added keywords or a rating, click Apply Earlier Edits. If the picture or its size is different now, click Do not apply.
- **Renamed or moved photos**: click Apply earlier edits when you open the folder. To do it always or never, use Photo › After a photo is renamed or moved.
- **One window only**: starting the app while it is running brings its window to the front.
- **Windows, and the app quits when a file window opens**: tick File › Use Huewright's Own File Window.

Applying any of these can be undone with **Ctrl+Z**.

## Keyboard shortcuts

On a Mac, Ctrl is ⌘. Press **?** in the app for the full list.

| Shortcut | Action |
| --- | --- |
| G / D / E | Grid view / single photo / Edit panel |
| ← / → | Previous / next photo |
| \\ | Show the original |
| Space | Switch between fit and 100% |
| F / I / J | Full screen / photo information / clipping warnings |
| 0–5 | Rate |
| Z / X / U | Pick / reject / remove flag |
| Y / N / Shift+Y | Eyes only / next face / developed photo at 100% |
| Delete | Delete the photo (can be restored) |
| C | Crop |
| Ctrl+[ / Ctrl+] | Rotate left / right by 90° |
| Shift+A / W | Auto Tone / White Balance Selector |
| H / B / L / R | Heal / brush / linear gradient / radial gradient |
| O | Show the mask |
| [ / ] | Smaller / larger brush |
| Ctrl+1–4 | Light, Color, Effects and Detail panels |
| Shift+P | Presets |
| Ctrl+C / Ctrl+V | Choose and copy settings / paste onto the selected photos |
| Ctrl+E / Shift+E | Export with previous settings / open the export dialog |
| Ctrl+Z | Undo (redo: Ctrl+Y on Windows, ⌘⇧Z on a Mac) |
| Ctrl+K | Search tools |
| F6 / F7 / F8 | Hide the filmstrip / left folders / right panel |

## Known limitations

- Lens corrections support RAW files from Fujifilm, Sony, Nikon Z and Panasonic, not yet Canon and Olympus / OM System.
- The `.xmp` files saved beside your photos have not been opened in Lightroom itself yet. Lightroom does not read those of JPEG and other formats that are not RAW.
- Eyes Only does not always find the eyes, and does not judge whether a photo is sharp.
- Looks and AI RAW Denoise work with the Legacy engine only and were checked mainly on the X-T5.
- AI RAW Denoise takes a while the first time on each photo.
- **Lens Blur** is experimental; hair and body edges may need manual correction.
- **Creative Rays** can haze the foreground, fade high-key photos and look too regular in forest scenes.
- .xmp presets, Upright and Auto Tone use our own methods. Results are not identical to Lightroom's.
- Portrait V2 is a research feature and is off by default. Some of its models allow non-commercial use only; their terms are shown first.
- AI Stray Hair Removal now and then changes blurred leaves or a wall. Check the result at 100%.
- The Mac app is not notarized and the Windows app is not code-signed. Full acceptance on a physical Apple M4 and an NVIDIA RTX 3080 is still open.

The complete lists are in the release notes of [3.2.0](https://github.com/BC8051/Huewright-Studio/blob/v3.2.0/docs/studio/RELEASE-3.2.0.en.md#known-limitations), [3.1.0](https://github.com/BC8051/Huewright-Studio/blob/v3.1.0/docs/studio/RELEASE-3.1.0.en.md#known-limitations) and [3.0.0](https://github.com/BC8051/Huewright-Studio/blob/v3.0.0/docs/studio/RELEASE-3.0.0.en.md#known-limitations).

## Release history

Full notes and SHA-256 values are on each [release page](https://github.com/BC8051/Huewright-Studio/releases).

### 3.2.0 · Build 32000 (2027-01-01) · [Download](https://github.com/BC8051/Huewright-Studio/releases/tag/v3.2.0) · [Full notes](https://github.com/BC8051/Huewright-Studio/blob/v3.2.0/docs/studio/RELEASE-3.2.0.en.md)

**New**
- Photo management: virtual copies, albums, steps and snapshots, filter and sort, groups of similar photos, Side by Side (Alt+C), import from a memory card, client selection.
- Export: several versions at once, layouts and collages for social media, Display P3 and Adobe RGB, Edit in Photoshop.
- Portrait and picture: one person of several, character colors, eye makeup, face form, sky replacement, scene effects, and blue, orange and green mist in the manner of colored soft filters.
- Capture data under the histogram; lens corrections for Olympus and Canon, from `.lcp` files and Lensfun, and manual ones; Fujifilm camera settings.

**Fixed**
- Preview and export differed with AI denoise plus an AI mask and with Creative Rays; `.ORI` files could not be opened; closing during a repair did not ask first; and more.

Photos you edited before export to the same files.

### 3.1.0 · Build 31000 (2026-12-30) · [Download](https://github.com/BC8051/Huewright-Studio/releases/tag/v3.1.0) · [Full notes](https://github.com/BC8051/Huewright-Studio/blob/v3.1.0/docs/studio/RELEASE-3.1.0.en.md)

**New**
- Edits travel with the photo: edits, ratings, flags and tags are saved automatically in an .xmp beside it. You can turn this off.
- Eyes Only (Y) for culling.
- Adaptive colour, Color Match for skin, hair or clothes, and Eye Veins; texture, clarity and color grading for masks.
- Multiple Lights: dim the ambient light and cast shadows.

**Improved**
- Automatic lens corrections for RAW files from Sony, Nikon Z and Panasonic, with other makers' lenses too.
- Colored lamps glow in their own color. Creative Rays have three more sliders and protect small people.
- Stray hair, blemish and red-eye tools make fewer mistakes.

**Fixed**
- White dots in the Top light column, Enter in the grid on a Mac, downloading the AI RAW Denoise model in English and Simplified Chinese, and more.

Photos you edited before look the same.

### 3.0.1 · Build 30001 (2026-12-27) · [Download](https://github.com/BC8051/Huewright-Studio/releases/tag/v3.0.1) · [Full notes](https://github.com/BC8051/Huewright-Studio/blob/v3.0.1/docs/studio/RELEASE-3.0.1.en.md)

**Fixed**
- Colors, black level and black borders of new cameras: X-E5, GFX100RF, X-T30 III, Z50 II, Z5 II, OM-3, S1R II, R6 Mark III, A7 V and others.
- Sony Compressed / Compressed HQ and Nikon HE / HE★ RAW files open. Files from the S1, S5, G9 and others are no longer called damaged.
- Fine white dots in the sky.
- For cameras Huewright does not know yet, it says which colors it borrowed. For files it cannot unpack, it shows the camera's JPEG and the reason.

### 3.0.0 · Build 30000 (2026-12-27) · [Full notes](https://github.com/BC8051/Huewright-Studio/blob/v3.0.0/docs/studio/RELEASE-3.0.0.en.md)

**New**
- A new interface with the tools on the right edge, Lightroom-style shortcuts, flags, an edited badge and filter, and deletion you can undo.
- Crop, rotate, straighten, geometry sliders and Upright.
- Looks, Fujifilm lens and fringe corrections, AI RAW Denoise, sharpening, noise reduction, false-color suppression and hot-pixel removal.
- Preset browser with live preview, copying settings by group, and a simple export sheet.
- Masks you can add to and subtract from, a mask brush, and gradients shown while you draw; more accurate AI selections, with new ones for architecture, vegetation, mountains, water and ground.
- Draw a ring to select what to remove, and go on to another photo while a repair is computed.
- Protection of your edits: a daily backup of the edit catalog, earlier XMP versions, one window only, and edits that follow renamed or moved photos.
- Even Backdrop and Smooth Clothes; beam width and intensity.

**Fixed**
- Several ways in which edits could be lost: a failed save, a locked or damaged catalog, a clock set back, a crash.
- Freezes when browsing RAW folders and on the first AI removal; the app closing when a file window opened on Windows.
- Green previews of Fujifilm night photos, color noise and dots at high ISO, and false color on fine texture.
- Blurry picture while dragging sliders, and the mouse wheel changing sliders by accident.
- Misplaced eye and mouth masks, distant people not selected, and one photo's analysis affecting the next.

**Changed**
- RAW photos look different by default, including ones you have already edited. You can switch back to Before 3.0.
- Ctrl+E exports with the previous settings, Shift+E opens the export dialog, and Delete deletes photos.
- Fast Fuji RAW develop is on by default, and JPEG files at quality 99 and 100 are smaller.
- The old layout is gone, the edit panel is regrouped, Film Lab is now Presets, and the app is named Huewright.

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
- **AI color matching** (optional, off by default): when the reference is the same photo, its look is applied exactly; also gentle style suggestions.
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

- Every official release includes a rebuildable source ZIP (`Huewright_<version>_Source.zip`) with its SHA-256.
- The `main` branch keeps the verified Build 20009 source (origin and hashes in [BASELINE.json](BASELINE.json)). For the code of each release, see the matching [tag](https://github.com/BC8051/Huewright-Studio/tags).
- Model weights and other large assets are restored from verified sources listed in [SOURCE_ASSETS.json](SOURCE_ASSETS.json) and are not stored in Git. Third-party components and licenses: [第三方來源.txt](第三方來源.txt).
- Builds and tests: [GitHub Actions](https://github.com/BC8051/Huewright-Studio/actions).

## Sample photos

The photos in the screenshots come from the [Kodak Lossless True Color Image Suite](https://r0k.us/graphics/kodak/) (released by Kodak for unrestricted use; images kodim11, 13, 21, 22, 23 and 24) and a public Fujifilm X-T5 RAW sample from [raw.pixls.us](https://raw.pixls.us/) (CC0), edited in Huewright 3.0.0.
