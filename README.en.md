# Huewright Studio

**Formerly ToneRelay**, renamed in December 2026. Your edits carry over automatically.

[繁體中文](README.md) · [简体中文](README.zh-CN.md) · **English**

An offline RAW/JPEG photo editor for Mac (Apple silicon and Intel) and Windows. Every edit is nondestructive: your original files are never rewritten, and your photos and settings stay on your own computer.

[![Latest release](https://img.shields.io/github/v/release/BC8051/Huewright-Studio?label=latest%20release)](https://github.com/BC8051/Huewright-Studio/releases/latest)
![Platforms](https://img.shields.io/badge/platforms-macOS%20%7C%20Windows%20x64-555)

![Huewright Studio 3.2, Edit page](docs/readme/3.2/en/02-edit.jpg)

> The text and the screenshots on this page are for the stable release **3.2.0 (Build 32000)**. Sources of the sample photos are listed at the end.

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
| **RAW development** | Fujifilm X-Trans, Sony/Canon and other Bayer RAW files; six looks (one adapts to the photo), sharpening, noise reduction and false-color suppression; automatic lens corrections (Fujifilm, Sony, Nikon Z, Panasonic), and others from Lensfun, .lcp files or by hand |
| **Edits travel with the photo** | Edits, ratings, flags and tags are saved automatically in an .xmp beside each photo, so they move with the folder |
| **Culling** | Ratings, flags, tags and filters; Eyes Only zooms straight to the eyes in every photo |
| **AI RAW Denoise** | A noise-reduction model that keeps detail, downloaded after you agree to its license |
| **Crop and geometry** | Crop, rotate, straighten, distortion and perspective sliders, plus automatic and guided Upright |
| **Edit panel** | Profile, Light, Color, Effects and Detail, in an order close to Lightroom's |
| **Presets** | More than 200 film and darkroom looks; imports .xmp and .cube; color and black-and-white negative conversion |
| **Color Match** | Take the look from one to eight reference photos and apply it to one photo or a batch, or only to skin, hair or clothes |
| **AI masks** | A page of their own: subject, sky, background, landscape, objects and color range; pick one person by the face, or only skin, hair or clothes; add to, subtract from or intersect any mask |
| **Portrait** | Skin smoothing, flyaway hair, eye veins, face and body shape, even backdrops, smooth clothes and more |
| **AI Removal & Repair** | Draw round passers-by, wires or clutter and an on-device model fills in the background; you can work on another photo meanwhile |
| **Lens Blur (experimental)** | Bokeh from on-device depth estimation |
| **Multiple Lights** | Add up to four lamps to a photo, dim the ambient light and cast shadows |
| **Photo management** | Virtual copies, albums, steps and snapshots, filter and sort by capture data, groups of similar photos, two photos side by side, import from a memory card, client selection |
| **Portrait and picture** | One person of several, character colors, eye makeup, face form, sky replacement, petals / snow / sparks / rain, blue / orange / green mist |
| **Creative Rays** | Seven light effects with up to four lights; adjustable width, intensity and color |
| **Protecting your edits** | A daily backup of the edit catalog, earlier XMP versions, and edits that follow renamed or moved photos |
| **Export** | JPEG, PNG, TIFF, WebP, PSD and DNG; several versions at once; borders, padding, collages and before/after pictures; Display P3 and Adobe RGB; edit in Photoshop and bring the result back |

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
4. Since version 3.1 the app writes `.xmp` files beside your photos (the original photos are never changed). To turn this off, open Preferences (Ctrl+,) and clear "Save the settings beside each photo while editing (XMP)".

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

Shortcuts are written for Windows. On a Mac, use ⌘ instead of Ctrl and ⌥ instead of Alt. Features marked **3.2** are new in this version. They do nothing until you turn them on or choose them.

| I want to… | Read |
| --- | --- |
| Edit my first photo | [1](#1-find-your-way-around), [2](#2-add-photos-and-import-from-a-memory-card), [4](#4-basic-adjustments) |
| Pick the best of many photos | [3](#3-cull-filter-and-compare-side-by-side) |
| Retouch portraits and cosplay | [8](#8-color-match-and-character-colors), [10](#10-portraits-one-person-of-several-and-eye-makeup) |
| Change the sky, weather, light or softness | [13](#13-creative-rays-and-multiple-lights), [14](#14-replace-the-sky-and-add-scene-effects), [15](#15-soft-filters-black-blue-orange-and-green-mist) |
| Make several versions of one photo | [16](#16-virtual-copies-steps-snapshots-and-albums) |
| Deliver, let a client choose, post | [18](#18-export-several-versions-at-once), [19](#19-collages-before-and-after-and-photoshop), [20](#20-let-a-client-choose) |

### 1. Find your way around

![Edit page](docs/readme/3.2/en/02-edit.jpg)

- The **right edge** holds the tools: Edit, Crop, Presets, Match, Portrait, Remove, Mask, Optics, Blur and Beams. Click one to open its panel and click it again to close it.
- The **left edge** holds Photo, Folder, Filter, Albums, Steps and Model.
- The **top center** switches between Grid, Photo, Compare and Side by Side. Compare shows one photo before and after editing; Side by Side shows two different photos.
- Under the histogram are ISO, focal length, aperture, shutter speed, camera and lens. With the pointer on the photo it shows the R, G and B of that spot (3.3).
- If a histogram says little to you, change it to Tonal Zones (3.3): five zones from blacks to whites, with one sentence about how much is pure black or white. Point at a zone to see where it is in the photo.
- To find a function, press **Ctrl+K** and search, or press **?** for every shortcut.
- On a touchpad, pinch to zoom and slide two fingers to move the photo (on Windows, sliding two fingers zooms).

### 2. Add photos and import from a memory card

Drag photos into the window, or click Folder on the left edge and choose a folder.

**Import from a memory card** (3.2): File › Import from Memory Card…

![Import from a memory card](docs/readme/3.2/en/11-import-card.jpg)

1. Insert the card. If it is not found by itself, click Find Again or Choose Folder….
2. Choose the destination. For a backup, tick Also back up to a second place, best on another disk.
3. Set the new names from date, character, original name and number. The list on the right shows every new name first.
4. Click Start Import. Every file is read back and compared after copying. If the card is pulled out or the app crashes, you can click Resume Import next time. Files imported earlier are skipped.

The app never writes to the card or deletes anything on it. Videos are not copied; the window only says how many there are.

### 3. Cull, filter and compare side by side

![Grid view](docs/readme/3.2/en/01-grid.jpg)

1. Press **G** to see all photos. Double-click one or press **D** to see it alone, and use **← →** to move between photos.
2. Press **Z** to pick, **X** to reject and **U** to remove the flag. Press **1–5** to rate and **0** to clear the rating.
3. Press **Y** to see only the eyes: each cell of the grid shows the eyes, and the single view zooms straight to them. Press it again to see the whole photo. **N** goes to the next face, and **Shift+Y** shows the developed photo at 100%. If the wrong place is shown, right-click and choose The Eye Is Here.
4. Filter by flag, edited or not, rating and tag at the bottom. **Filters** (3.2) adds camera, lens, ISO, focal length and date; the File Name ↑ button beside it changes the order.
5. **Similar** (3.2): choose Group Similar Photos and each burst becomes one group. Press **S** to collapse or expand it. Mark Eyes That May Be Shut is only a hint, is sometimes wrong and is off by default.
6. Press **Delete** to delete a photo. After you confirm, it moves to Photo › Deleted Photos…, where you can restore it. The file stays on disk.

**Side by Side** (3.2): select two or more photos and press **Alt+C**.

![Side by Side](docs/readme/3.2/en/10-side-by-side.jpg)

- The left photo stays; **← →** changes the candidate on the right. If the right one is better, press **↑**: it moves to the left and the next one comes.
- Zooming and moving act on both. Hold Shift while dragging to move one. **Y** takes each photo to its own eye.
- Click a photo (gold frame) and press **Z**, **X** or **0–5** to mark it. **Esc** goes back.

### 4. Basic adjustments

1. Click **Edit** on the right edge, or press **E**.
2. Use Light for exposure, contrast, highlights and shadows; Color for white balance, vibrance and saturation; and Effects for texture, clarity and dehaze. For a starting point, press **Shift+A** for Auto Tone.
3. Press **\\** to see the original, or use Original / Compare / Edited below the photo.
4. **Double-click a slider** to reset it. Reset on a category heading resets only that category. **Ctrl+Z** undoes.
5. To start again, right-click the photo and choose Reset All Settings (3.3). It resets the crop too, and every selected photo; **Ctrl+Z** brings the edits back.

### 5. RAW detail, noise and lens corrections

![RAW detail](docs/readme/3.2/en/03-raw-detail.jpg)

Select a RAW photo. Look is under Edit › Profile (since 3.3), the rest under Edit › Detail:

- **Look** sets the basic brightness and contrast of a RAW photo.

  | Option | When to use it |
  | --- | --- |
  | Standard | The default; follows the brightness of the camera's JPEG |
  | Scene exposure (brightness in line with Lightroom) | You want brightness close to Lightroom's default |
  | Scene exposure + protected highlights | The same, with more color kept in the highlights |
  | Scene exposure + lowered highlights | Backlight, windows or pale clothes, when highlights matter most |
  | Adaptive colour | You want a starting point set from the brightness, subject and sky of this photo; strength 0 to 200% |
  | Before 3.0 | To keep the look of earlier versions |

- **Lens Corrections** are applied automatically to RAW files from Fujifilm, Sony, Nikon Z and Panasonic, and from the OM-3 with the 17mm F1.2, with the data in the file. The line below names the lens and what was corrected. Sony, Nikon Z and Panasonic photos edited before 3.1 keep their look.
- **Lenses that are not corrected automatically** (3.2): under Data from, choose a lens with Choose a Lens from Lensfun… (1,480 lenses) or Import a Profile (.lcp)…. For other Canon and Olympus lenses the app says when the file has data; choose The file itself to apply it. Without any data, use Distortion (manual) and Vignetting (manual).
- **Sharpening** starts at 40 and **Colour Noise Reduction** at 25. If fine texture shows colored speckles, raise **False Colour Suppression**.
- **AI RAW Denoise** is for high-ISO photos. The first time you move it, its license is shown, and the model (about 58 MB) downloads after you agree. Try 70–100, release the slider and wait for "Applied to the picture". The first run on each photo takes longer.
- **AI Denoise** works on JPEG and RAW. If the result is too smooth, raise its Detail slider. Use one of the two AI denoisers at a time.

**Fujifilm cameras** (3.2): click the camera's name under the histogram to see what the camera was set to: film simulation, grain, white balance shift and more. If you like the colors out of the camera, use Photo › Use the Colors of the Camera JPEG. The result comes close to the camera's JPEG but does not equal Fujifilm's own color.

### 6. Crop, straighten and correct perspective

![Crop and geometry](docs/readme/3.2/en/04-crop.jpg)

1. Press **C** and drag the frame on the photo. Choose an aspect ratio below it.
2. Level the horizon with Straighten, or rotate by 90° with **Ctrl+[** and **Ctrl+]**.
3. For leaning buildings, click Auto, Level, Vertical or Full under **Upright**.
4. If that does not give a good result, click Guided and drag along lines that should be vertical or horizontal. Draw two to four. You can move their ends, or click a line and press Delete to remove it.
5. Tick Constrain Crop to keep white edges out. Press **Enter** to apply or **Esc** to cancel.

### 7. Presets and film looks

![Presets](docs/readme/3.2/en/05-presets.jpg)

1. Press **Shift+P**. Each thumbnail is your current photo with that look. Point at one to preview it on the photo.
2. Select one and click Apply to Current or Apply to Selection, then adjust Amount.
3. Add your own with Import files… or Import folder…, or drop .xmp / .cube files on the panel.
4. If an .xmp is made of slider values, click Expand to sliders to continue in the Edit panel.
5. **Photographed film**: click Negative Conversion and RAW Development… to turn color or black-and-white negatives into positives.

### 8. Color Match and Character Colors

![Color match](docs/readme/3.2/en/06-match.jpg)

1. Click **Match** on the right edge, then Choose Reference or LUT… and pick a photo you like.
2. Click **Analyze and Match**. For several photos, select them first and click Batch Color Match. With only one selected, it matches every photo in the list.
3. Adjust with Match Brightness, Match Color and Protect Skin Tones.
4. To change only part of the photo, choose Skin, Hair or Clothes under Apply to. You can choose more than one.

For a different scene, keep the default Cross-scene · Preserve Scene Colors. It does not force the reference's sky or clothing colors onto your photo.

**Character Colors** (3.2) keeps a character's wig and costume the same color across different places and lights.

1. On a finished photo, click Save as Template…, give it a name and tick hair, skin and clothes.
2. Go to another photo, click the template in the list and then Apply Template. For several photos, click Batch Color Match.
3. Manage lets you rename, delete, or export a template as a file for somebody else. A template holds colors only, no photo.

With painted or white make-up on the face, skin is neither saved nor applied by default. Fur collars and props in the hand may change color too, so look at the result.

### 9. Masks (3.3)

Click Mask on the right edge to open the masks' own page. Click it again to return to the Edit panel.

**Make a mask**

- The three large buttons are Subject, Sky and Background. Below them are Landscape, Brush (**B**), Linear Gradient (**L**), Radial Gradient (**R**), Object and Range.
- **People**: the people in the photo are shown as faces. Click one, tick Entire Person or parts such as face skin, hair or clothes, and click Create. Everyone selects all of them. The first selection takes a moment, on a slow computer up to some tens of seconds.
- **Object**: brush roughly over something, or drag a box around it. The first time, download MobileSAM (about 45 MB) from the Model Library.
- **Color Range** (under Range): click a color in the photo, then set how much is selected with the Range slider.

**Adjust, add and subtract**

- Radial gradient: drag the solid handle outside the ellipse to turn it, with Shift in steps of 15°. Drag a point on its edge to change a radius and the center to move it.
- When you leave the mask page, the lines and the mask color on the photo go away by themselves.
- Select a mask in the list and use the sliders below it. Amount makes the whole mask stronger or weaker.
- Click Add or Subtract to correct the area with a brush, a gradient or another selection. With the mask brush, hold Alt/Option to erase.
- A mask's menu has Rename, Duplicate, Invert and Delete; the eye hides it for now. Hide All Effects only changes what you see: exported photos still have their masks.
- Click Float, or drag the title bar, to let the list float over the photo, and Dock to put it back. Its place is remembered.
- Press **O** to show the mask. **Delete** removes the selected mask; it deletes the photo only after you have clicked in the filmstrip.
- **A ⚠️ beside a mask's name** means that the fine subject model is damaged or missing and a coarser one is in use. Click Model on the left edge, select BiRefNet Lite · Detailed Subject and click Download / Resume.

### 10. Portraits, one person of several, and eye makeup

![Portrait and eye makeup](docs/readme/3.2/en/18-portrait.jpg)

1. Click **Portrait** on the right edge, then Detect Main Person.
2. Adjust under Skin, Face & Makeup and Body. For red vessels in the white of the eye, use Eye Veins.
3. For studio photos, try **Even Backdrop** and **Smooth Clothes** under Skin › Backdrop & Clothes, starting at 50.
4. **Face Form** (3.2, under Skin) gives the face more depth with light and shade only. The shape of the face does not change.

**Retouch one person in a group** (3.2)

1. Click Pick. Every person gets a number on the photo; click the one you want, or choose from the Person menu.
2. The sliders now act on that person only. To adjust everybody again, set Person back to Everyone.
3. To drop a person's own settings, click Reset to Everyone.

The app remembers where a person is in the photo and does not recognize faces. Where people overlap, a hand or a piece of clothing may be taken for somebody else's.

**Eye makeup** (3.2): open Eye Shadow, Liner, Lashes, Iris at the bottom of Face & Makeup.

- The swatches beside Eye Shadow and Iris Color choose the color.
- Under Paint on, you can choose only the left or the right eye.
- If nothing happens, the line below says why, for example that the eyes are too small or covered.

### 11. AI Removal & Repair

1. Click **Remove** on the right edge, open the Objects tab and use AI repair brush · LaMa. For people you can also use Detect people on the People tab.
2. Paint over the object, or **draw a ring** round it: when you release, everything inside is selected, and the ends need not quite meet. If the object touches the photo's edge, draw in from the edge and back to it.
3. If too much is selected, tick Subtract and paint it away. To start again, click Clear selection.
4. Click Apply repair (Confirm removal on the People tab). You can go to another photo or folder while it is computed: it is finished in the background and applied to its own photo. If that photo was edited meanwhile and the repair cannot be applied, go back to it and click Repair Again.
5. To take a repair away, first choose it in the Applied regions list, then press **Delete** (or click Delete region). Regenerate computes it again. If you have not chosen it in the list, Delete deletes the photo.

> If you quit while a repair is being computed, the app first asks whether to wait for it or to stop and quit. After repairing a large area with Spots & dust · Heal, check it at 100%.

### 12. Lens Blur (experimental)

![Lens Blur](docs/readme/3.2/en/07-lens-blur.jpg)

1. Click **Blur** on the right edge and tick Apply Lens Blur. The first time, depth analysis takes a few seconds.
2. Adjust Blur Amount and Bokeh. If the focus is wrong, use Subject Focus or Point or Area.
3. Grain matching gives blurred areas the photo's own grain back.
4. Correct edges with the Focus and Blur brushes.

> [!WARNING]
> Lens Blur is not at Lightroom's level yet. Hair and body edges can be blurred by mistake, so check them at 100% before exporting.

### 13. Creative Rays and Multiple Lights

![Creative Rays](docs/readme/3.2/en/08-creative-rays.jpg)

1. Click **Beams** on the right edge, tick Enable Creative Rays and choose a light mode.
2. Drag the dot on the photo to move the light and the arrow to change its direction.
3. For the top light column and stage spotlight, use Beam width and Intensity, or drag the beam's edges on the photo.
4. Set Light Color by color temperature or with the color wheel. You can use up to four lights.
5. To line a light up with a lamp, the sun or a window in the photo, click Snap to Nearest Bright Spot.

**Light a photo as in a studio**: open **Multiple Lights** under Optics on the right edge. Click Add Light and drag it on the photo. Dim Ambient Light makes the lamps stand out, and Shadow Softness sets the edges of the shadows.

### 14. Replace the sky and add scene effects

Both are new in 3.2 and are under **Optics** on the right edge.

![Replace Sky](docs/readme/3.2/en/15-sky.jpg)

**Replace Sky**

1. Click Add Sky Photo… and choose a sky of your own. The app comes without sky pictures; the ones you add stay in the list.
2. Place it with Height, Left / Right and Scale. Match Light sets how far the ground follows the brightness and color of the new sky.
3. If the old sky still shows at the edges, move Sky Edge to the right. If hair or branches are eaten away, move it to the left.
4. If a gap enclosed by hair or an arm still has the old sky, click Click What Was Missed and then the gap.
5. To take the sky away, choose This Photo's Own Sky in the list.

White roofs and snowy mountains in front of a white sky can lose a little. Reflections and the direction of the light are not changed.

![Scene Effects: snow](docs/readme/3.2/en/16-snow.jpg)

**Scene Effects**

1. Choose Petals, Snow, Sparks or Rain, then set Amount, Size, Direction, Motion Blur and Out of Focus.
2. If you do not like where they fall, click Rearrange.
3. Keep Off Faces is on by default. Hoods and masks are not recognized as faces, so check such photos at 100%.

### 15. Soft filters: black, blue, orange and green mist

Under Optics on the right edge, in **Optical Diffusion**. Blue, orange and green are new in 3.2.

![Four pictures to compare](docs/readme/3.2/soft-filters.jpg)

Top left without a filter, top right Blue, bottom left Orange, bottom right Green, all at strength 50.

![Optical Diffusion](docs/readme/3.2/en/17-soft-filters.jpg)

1. Choose an effect and set Diffusion Strength. For Blue, Orange and Green Mist Style, 50 is about one filter and 100 about two stacked.
2. Spread Radius sets how far the light spreads.
3. With a single strong light in the picture, such as the sun, Color Ring can put a ring round it. It is 0 by default.

| | Effect |
| --- | --- |
| Blue | The strongest softening; shadows turn a little blue and fade |
| Orange | Colors the whole picture a warm orange; little softening, blacks stay deep |
| Green | A pale green over everything; blue sky leans towards cyan |

These are software imitations and will not equal a real filter.

### 16. Virtual copies, steps, snapshots and albums

All new in 3.2.

![Steps and snapshots](docs/readme/3.2/en/14-steps.jpg)

- **Virtual copy** (**Shift+M**): another version of the same photo, for example one in color and one in black and white. It begins with the current edits and then goes its own way, without a second file of the photo.
- **Steps**: click Steps on the left edge, then any step to go back to it.
- **Snapshots**: click Create Snapshot… and give it a name. Click it later to return to that look, even after the app was closed.
- **Albums** (**Ctrl+N**): collect photos from different folders. Select photos first and Create Album… can put them in at once. Delete inside an album only takes a photo out of it; the photo is not deleted.

> [!NOTE]
> Virtual copies, snapshots and albums are kept only in the edit catalog of this computer. They are not written to `.xmp` and do not move to another computer.

### 17. Apply edits to other photos

1. On the finished photo, press **Ctrl+C** and tick the groups to copy. Modified Only ticks the ones you changed.
2. Select other photos and press **Ctrl+V**.
3. To copy everything at once, press **Ctrl+Shift+C**.
4. **Even Out Faces When Pasting** (3.2): turn it on in the copy window or in the Photo menu. After pasting, the face in each photo is compared and exposure and white balance are corrected, so that skin looks alike across the set. The values are on the ordinary sliders, and one **Ctrl+Z** takes everything back.
5. **Rules for Newly Opened Photos** (3.2): Photo › Rules for Newly Opened Photos…, for example "ISO 3200 and up: AI Denoise 40". They act only on photos that have no edits and bring no settings.

### 18. Export, several versions at once

![Export](docs/readme/3.2/en/09-export.jpg)

1. Click **Export…** at the top right (**Shift+E**) and choose the file type, size and quality. When you click Export, you are asked for the folder (3.3).
2. After that, **Ctrl+E** exports with the same settings right away.
3. With several photos selected, **Export…** exports those. **Batch Export…** (**Ctrl+Shift+E**) exports every photo in the list when only one is selected.
4. For DNG or .cube, click Classic Export Dialog at the bottom of the window.

**Several versions at once** (3.2)

1. Tick some under Versions on the left, and one click exports them all. Three examples are there to begin with. With none ticked, one file is exported with the settings on the right.
2. Add makes a version from the current settings. Edit… changes its name, size, quality, sharpening, watermark, file name and folder.
3. For a white border, or padding to 4:5, 1:1 or 9:16, set Sheet, Border and Paper Color in Edit…. They are added to the exported file only.
4. Color Space offers Display P3 and Adobe RGB. For the web and most deliveries, sRGB is right.

### 19. Collages, before and after, and Photoshop

All new in 3.2, in the Photo menu.

![Collage](docs/readme/3.2/en/13-collage.jpg)

- **Collage…**: select 2 to 9 photos first. Choose the arrangement, sheet, spacing and paper color, and drag a photo on the sheet to choose the part that is shown.
- **Before and After…** puts the current photo before and after editing into one picture.
- **Edit in Photoshop…** makes a 16-bit TIFF with the current edits and opens it. Click Save in Photoshop and the file appears in the list by itself, with its layers. Save as TIFF; PSD files cannot be read. If Photoshop is not found, you can choose the program yourself.

### 20. Let a client choose

New in 3.2. The client installs nothing and chooses in a browser. The app uploads no photos.

![The page the client sees](docs/readme/3.2/en/12-client.jpg)

1. Select photos, click File › Client Selection…, enter a title and click Make.
2. Send the finished `.html` file to the client. The pictures are inside, so it is one file.
3. The client ticks photos, clicks Copy Numbers and sends you the text.
4. Click File › Paste Client Selection… and paste it. Those photos are flagged as picked.

- Paste it on the computer that made the page: only that one knows which number is which photo.
- The file preview on an iPhone may not allow ticking. The page then asks the client to write the numbers down.
- 200 photos make about 46 MB, too large for many mailboxes. Use a cloud drive or a messenger instead.

### 21. Protect your edits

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
| [ / ] | Smaller / larger brush (with Shift: feather) |
| Wheel | With a brush: its size, and with Shift its feather. Without a brush: zoom |
| Ctrl+1–4 | Light, Color, Effects and Detail panels |
| Shift+P | Presets |
| Alt+C | Compare two photos side by side |
| S | Collapse / expand similar photos |
| Shift+M / Ctrl+N | Create a virtual copy / an album |
| Ctrl+C / Ctrl+V | Choose and copy settings / paste onto the selected photos |
| Ctrl+E / Shift+E | Export with previous settings / open the export dialog |
| Ctrl+Z | Undo (redo: Ctrl+Y on Windows, ⌘⇧Z on a Mac) |
| Ctrl+K | Search tools |
| F6 / F7 / F8 | Hide the filmstrip / left folders / right panel |

## Known limitations

- Automatic lens corrections cover RAW files from Fujifilm, Sony, Nikon Z and Panasonic, and the OM-3 with the 17mm F1.2. Other Canon, Olympus / OM System and Lensfun lenses were not compared one by one; you switch them on yourself.
- The `.xmp` files saved beside your photos have not been opened in Lightroom itself yet. Lightroom does not read those of JPEG and other formats that are not RAW.
- Eyes Only does not always find the eyes, and does not judge whether a photo is sharp.
- Looks and AI RAW Denoise work with the Legacy engine only and were checked mainly on the X-T5.
- AI RAW Denoise takes a while the first time on each photo.
- **Lens Blur** is experimental; hair and body edges may need manual correction.
- **Creative Rays** can haze the foreground, fade high-key photos and look too regular in forest scenes.
- .xmp presets, Upright and Auto Tone use our own methods. Results are not identical to Lightroom's.
- Portrait V2 is a research feature and is off by default. Some of its models allow non-commercial use only; their terms are shown first.
- AI Stray Hair Removal now and then changes blurred leaves or a wall. Check the result at 100%.
- **Import from Memory Card** has not been tried with a real card and reader, nor **Edit in Photoshop** with the real Photoshop. The first time, check the result before you format the card.
- The **Client Selection** page has not been tried on a real iPhone.
- **Replace Sky**, **Scene Effects** and retouching **one person in a group** can go wrong at complex edges, with hoods, or where people overlap. Check at 100% before exporting.
- **Selecting a person** (3.3) was tried with photos of two people only, not with three or more. Hands that overlap, or gloves and boots as dark as the background, may be missed or go to the other person; correct them with Add and Subtract.
- **Object** (3.3) now and then takes something beside it as well.
- A photo edited in 3.3 loses the mask settings that are new in 3.3 if 3.2 saves it.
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

The photos in the screenshots come from the [Kodak Lossless True Color Image Suite](https://r0k.us/graphics/kodak/) (released by Kodak for unrestricted use; images kodim04, 07, 08, 11, 13, 16, 21, 22, 23 and 24) and from public RAW samples (CC0) of [raw.pixls.us](https://raw.pixls.us/): Fujifilm X-T30 III, Fujifilm X-T5, Canon EOS R6 Mark III and OM System OM-3. All were edited in Huewright 3.2.0.
