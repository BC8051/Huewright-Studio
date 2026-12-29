# Huewright Studio 3.1.0 · Build 31000

[繁體中文](RELEASE-3.1.0.md) · [简体中文](RELEASE-3.1.0.zh-CN.md) · **English**

In this version your edits travel with your photos. It adds a view that shows only the eyes, Adaptive colour, Color Match for skin, hair or clothes, and lighting with several lamps. RAW files from Sony, Nikon Z and Panasonic now get lens corrections too.

> **Before you upgrade**
>
> - **You will find `.xmp` files beside your photos.** Edits, ratings, flags and tags are now saved there automatically. Photos you edited before get theirs when you open their folder. Your original photos are never changed. To turn this off, open Preferences (Ctrl+,) and clear "Save the settings beside each photo while editing (XMP)".
> - **Photos you edited before look the same.** To use the new glow, lighting or retouching on one of them, click "Use the new…" or "Switch to new…" in its panel. You can undo this.
> - **Unedited RAW files from Sony, Nikon Z and Panasonic get lens corrections**, so they look different than in 3.0.1.
> - **Upgrading from 2.4.0 or earlier**: the default look of RAW photos, some shortcuts and exporting have changed as well. Please read [what changed in 3.0.0](https://github.com/BC8051/Huewright-Studio/blob/v3.0.0/docs/studio/RELEASE-3.0.0.en.md#changed) first.

## New

### Edits travel with the photo
- About a second after a change, the settings are saved beside the photo. Move the whole folder to another computer, open it in Huewright, and the edits and ratings are there.
- RAW files get `DSCF0001.xmp`, the name Lightroom uses. JPEG, HEIF, TIFF, PNG and DNG files get `DSCF0001.JPG.xmp`, which Lightroom does not read.
- Edits that Lightroom has already saved in an `.xmp` are kept. Ours are stored separately in the same file.

### Culling: Eyes Only
- Press **Y**. In the grid each cell shows only the eyes; in the single view you go straight to the eye and stay there as you move to the next photo.
- Press **N** for the next face, or **Shift+Y** to see the developed photo at 100%.
- You see the JPEG that the camera stored in the file, so there is no wait for the RAW. Huewright does not judge whether a photo is sharp and does not change your ratings.

### Adaptive colour
- A new choice in Edit › Detail › Look. It decides how much to lighten or darken each area from the brightness, subject and sky of this RAW photo. Set its strength from 0 to 200%. The default is still Standard.

### Color Match for parts of a photo
- Match has a new row, Apply to: Whole photo, Skin, Hair, Clothes. You can choose more than one. Hair is matched to the hair in the reference photo, and so on.

### Portrait and masks
- **Eye Veins** (Portrait › Face & Makeup) removes only the red vessels on the white of the eye.
- Masks now have **Texture**, **Clarity** and **Color Grading**.

### Multiple Lights
- Optics › Multiple Lights adds up to four lamps to a photo. You can dim the ambient light. The lamps cast shadows, and you can set how soft they are.

### Creative Rays
- New sliders: Source threshold, Haze variation and Light on surfaces. Sliders that would do nothing are hidden.
- Snap to Nearest Bright Spot moves a light to the nearest lamp, sun or window. It works for Multiple Lights too.

## Improved

- **Lens corrections.** RAW files from Sony, Nikon Z and Panasonic are straightened and freed of red and blue fringes with the data in the file. Nikon Z files also have their vignetting corrected. Lenses of other makers work too, as long as the camera wrote the data into the file.
- **Glow.** Red, blue and magenta lamps glow in their own color. Warm Halation appears only around bright lights in the dark, and white backdrops no longer turn red. Dragging the sliders is faster.
- **AI Stray Hair Removal** rarely mistakes the background for hair now, and is much faster.
- **Blemishes** look the same in the preview and the export, with fewer false finds.
- **Red eyes.** Photos without red eyes are no longer changed by mistake. Natural Portrait no longer includes Red-Eye Reduction.
- **Creative Rays** also protect small people in the picture. A window no longer blocks its own light.

## Fixed

- Small white dots where a Top light column begins. Columns already on your photos stay as they are; click Reset Creative Rays to use the new method.
- On a Mac, Enter did nothing in the grid.
- The photo jumped by a few pixels whenever the app was busy.
- In English and Simplified Chinese, "Download the AI RAW Denoise Model" did nothing.
- After a photo file was replaced by another picture, Undo stored the settings of the old one for the new one.
- A single damaged record in the edit catalog was not restored from the daily backup.
- Huewright could not find its own settings in an `.xmp` that ExifTool had changed.

## Known limitations

- **We have not opened these `.xmp` files in Lightroom itself.** If you rate a photo in both programs, the later rating counts.
- Eyes Only does not always find the eye, above all in faces that are partly hidden, in full profile or under a helmet. If it is wrong, right-click and choose The Eye Is Here.
- Adaptive colour works on RAW files developed with Legacy only, and will not match the Lightroom feature of a similar name. At high strength, dark edges against a bright sky can show a faint bright line.
- Color Match for parts takes the skin, hair and clothes of the whole photo. You cannot pick one person out of several, and a backdrop or veil of the same color may change as well.
- Eye Veins is cautious. Very faint vessels and those close to the eyelid stay.
- Multiple Lights cannot remove the light that is already in the photo. Shadows do not show single hairs or lashes.
- There are no lens corrections for Canon and Olympus / OM System yet.
- RAW files from Sony, Nikon Z and Panasonic take a little longer to open and export than in 3.0.1. Exporting with Color Match for parts takes about two to three times as long as for the whole photo.
- With AI Denoise and "Soft style suggestion (keep content)" on together, the preview and the export differ slightly.

## Installing and going back
1. Close the earlier version. Back up the photo catalog and the XMP files beside your photos.
2. Unzip into a **new folder** and open `Huewright.app` or `Huewright.exe`. Your earlier edits are used automatically.
3. If you go back to 3.0.1, your edits are still there, but the new features of 3.1 have no effect, so photos that use them will look different. You can leave the `.xmp` files where they are.
