# Huewright Studio 3.0.0 · Build 30000

[繁體中文](RELEASE-3.0.0.md) · [简体中文](RELEASE-3.0.0.zh-CN.md) · **English**

The first stable release named **Huewright** (formerly ToneRelay), and the successor of 2.4.0. It has a reworked interface, crop and geometry tools, AI RAW noise reduction, lens corrections, Lightroom-style shortcuts and a new default look for RAW photos. Before release every function was tested again and more than a hundred problems were fixed, which is why the version goes straight to 3.0.

> **Before you upgrade, read the first three items under "Changed"**: the default look of RAW photos, some shortcuts and the way export works are different.

## New

### Interface and browsing
- **A new interface.** The editing tools are on the right edge; one panel is open at a time, and a second click puts it away. Photos, folders, the filter and the model library are on the left edge. Grid, Photo and Compare are at the top.
- **Lightroom-style shortcuts.** G / D for grid and photo, C to crop, 0–5 to rate, Z / X / U for flags, arrow keys to move between photos, Space to zoom, and more. Press **?** for the full list.
- **Deleting photos.** Delete moves a photo to the Deleted Photos list, where you can restore it. The file goes to the system trash only if you choose to delete it permanently there and confirm again.
- **Edited badge.** Edited photos carry a small badge, and their thumbnails show the edit. The filter bar can show edited or unedited photos, or filter by flag.
- **Full screen (F), photo information (I), Auto Tone (Shift+A) and Preferences (Ctrl+,).**
- **Renamed or moved photos keep their edits.** Opening a folder asks once whether to apply the earlier edits. Photos › After a photo is renamed or moved can make that always or never. Edits, ratings, flags and tags are brought over.

### Crop and geometry
- **Crop (C)** with fixed or free aspect ratios. You can change it again at any time.
- **Rotate, flip and straighten**, plus sliders for Distortion, Vertical, Horizontal, Rotate, Aspect, Scale and offset.
- **Upright**: Auto, Level, Vertical and Full. With Guided you draw two to four lines on the photo; their ends can be moved and each line can be removed on its own.

### RAW development (Edit › Detail)
- **Five looks**: Standard, three Scene exposure looks, and Before 3.0 to keep the earlier rendering.
- **Lens Corrections** read the data inside Fujifilm RAF files to correct vignetting and distortion, and reduce red and blue fringes automatically.
- **AI RAW Denoise**, a noise-reduction model that keeps detail. It shows its GPL-3.0 licence first and downloads (about 58 MB) only after you agree.
- Sliders for **Sharpening, Luminance Noise Reduction, Colour Noise Reduction, False Colour Suppression and Hot Pixel Removal**.
- The existing **AI Denoise** has a new Detail slider that reduces smearing.

### Presets, copying and export
- **Preset browser.** Import several .xmp / .cube files or a whole folder. Each thumbnail is your current photo with that look, and pointing at one previews it on the photo. An .xmp made of slider values can be expanded to sliders and adjusted.
- **Copy Settings (Ctrl+C / Ctrl+V).** Choose which groups to copy; Modified Only ticks the ones you changed.
- **Simple export sheet**, with a preview on the left and one column of settings. The full dialog is still there and you can switch at any time.
- **Export is for the selected photos**: with several photos selected, Export… exports those, and the button says how many.
- **Live histogram**: while you drag Exposure, Contrast and the other sliders, the histogram above them and the clipped shares follow; you no longer wait for the release.

### Protecting your edits
- **A daily backup of the edit catalog.** A copy is made after the first start of each day, and the five newest are kept. When the catalog file is damaged, the repair brings back from the backup the edits that can no longer be read from the damaged file, and tells you how many and from which day's backup.
- **One window only.** Starting the app while it is running brings its window to the front. Before, a second copy opened, and of two edits of the same photo the one saved last replaced the other.
- **Earlier XMP versions** (File › Earlier XMP Versions…). The versions that saving an XMP replaces are kept, up to ten per photo; you can apply the settings of one (it can be undone) or save it as a file. No `.bak` files are left in the photo folder any more; those left earlier are taken in the next time that photo's XMP is saved or this window is opened.
- **After another program has changed a photo's file, you can choose to apply the earlier edits all the same** (it can be undone). Before, you were only told that they had not been applied.
- **Windows: Huewright's own file window** (File › Use Huewright's Own File Window). Turn it on for a computer on which the app quits by itself when a file is opened or chosen: nothing that other software has put into File Explorer is loaded then.

### Masks
- **You see a gradient while you draw it**: the covered area and the adjustment follow the pointer. Afterwards, drag the handles on the photo to move it, turn it or change its size; there is no need to draw it again.
- **Masks can be added to and subtracted from**: any mask takes further components with Add, Subtract or Intersect: a brush, a gradient or an AI selection. For example, select the person, then brush away what was selected by mistake.
- **Brush mask**: paint on the photo; hold Alt/Option or tick Erase to remove. **[** and **]** change the brush size.
- **More accurate AI selections**: AI Person and AI Sky use a new scene model, and the edges of people (hair, fingers, clothes) are refined separately; things beside the person, tree trunks and floors are no longer taken in. AI Subject and AI Background use the fine model by default and leave out the walls, ground and sky around the subject.
- **New selections**: AI Architecture, AI Vegetation, AI Mountains, AI Water, AI Ground.
- **No feather on a new AI mask**: its edge is the outline that was found; pull Feather for a softer one.

### Removal and repair
- **Draw round it to select it.** In AI Removal & Repair, draw a ring round what should go with the brush and release: everything inside is selected, with no need to paint it in. The ends need not quite meet. For something at the photo's edge, draw in from the edge and back to it: the edge counts as part of the ring.
- **Changing photos no longer interrupts a repair.** While a repair is being computed you can go to another photo or page: it is finished in the background and applied to its photo (it can be undone), and the next photo's preview does not wait for it. If that photo was edited meanwhile and the repair cannot be applied, the photo offers Repair Again on your return.
- In Applied Regions, **Delete** removes the selected repair. The clone stamp keeps its source after a repair, so you can stamp again.

### Portrait, beams and blur
- **Even Backdrop and Smooth Clothes** (Portrait › Skin › Backdrop & Clothes).
- **Reference color match** recognises a reference that is the same photo (graded again or cropped) and applies its look exactly; an ungraded reference changes nothing. References of other scenes have more effect than before, and the panel says how much the photo changed and which control makes the match stronger.
- **Clothes protection**: when clothes keep a leg slider from working, a button beside it turns the protection off for that photo.
- **Creative Rays**: set the width and intensity of the top column and stage spotlight, or drag the beam's edge lines on the photo.
- **Lens Blur** (experimental): finer subject selection, and blurred areas get the photo's own grain back.
- **Portrait V2** (research) can show its masks and can use a MediaPipe parser instead.

## Fixed
- The interface froze for seconds when browsing RAW folders and on the first AI removal.
- The app kept retrying, and slowed down, next to a photo that could not be opened.
- Some Fujifilm night photos had a green preview (exports were correct).
- Colour noise, single coloured dots, hot pixels and tinted shadows in high-ISO photos.
- False colour on fine texture.
- The picture turned blurry while a slider was dragged and jumped on release.
- The mouse wheel changed sliders it passed over. It now only scrolls the panel.
- Misaligned grid view, and double-clicks that sometimes did not open the photo.
- The app jumped back to the first photo after one was removed from the list or filtered out. It now goes to the next photo, or the previous one at the end. Deleting works the same way.
- Eye and mouth masks were misplaced on tilted faces, and distant people were not selected.
- Portrait V2 sliders lagged, and one photo's analysis could be applied to the next.
- Resetting the Develop page also cleared Lens Blur and Creative Rays. Each category now has its own Reset.
- Some headings, notes and messages were untranslated in the English and Simplified Chinese interface.
- **Edits could be lost** after one failed save, while the catalog was in use by another program or damaged, after the clock was set back, in a crash during quick adjustments, and for photos on a memory card after a change of time zone. Saving is now tried again, and the app says so when it cannot read the catalog.
- The app closed when a file dialog opened (Windows).
- The app waited forever for a graphics driver that did not answer, on the first use of AI RAW Denoise, or when closing with work still running.
- A RAW file that was not copied completely used up all memory. The app now says that the file is incomplete.
- Changing photos with a key while a slider, curve or mask handle was held also edited the next photo.
- One AI model that could not run made the whole preview and export fail.
- Cut-out PNGs ignored crop and rotation.
- Grainy film scans were exported lighter than the preview after conversion.
- Batch export overwrote color matches made photo by photo. It now matches only photos that have none.
- Strong height or leg sliders weakened the other reshaping sliders; the chest was misplaced on people turned sideways or away; and face retouching was misplaced on people lying down and on upside-down photos.
- Blemish removal took eyelashes, eyebrows and nostrils for blemishes.
- Scatter Density and Haze of Creative Rays had almost no effect.
- Without the depth model, or without the LaMa version that a stored repair needs, the photo had no preview at all. Now only that effect is left out, and the status line says what is missing and which model to install in the Model Library.
- When the fine subject model was damaged or missing, AI Subject, Background and People masks silently used the coarser model. A ⚠️ beside the mask now says so.
- Very flat or very narrow photos had no thumbnail.
- A RAW file with unusual data made Hot Pixel Removal use several GB of memory.
- A folder moved away and back showed the edits from before the move; a name whose letter case alone changed lost its edits; and burst photos that could not be told apart after renaming were passed over without a word.
- Settings from a newer version in a photo's XMP were opened without a warning and overwritten by the next edit.
- When the XMP beside a RAW file was newer than the edits on this computer and differed from them (saved after editing on another computer, for example), the edits of this computer were shown without a word. The app now asks which to use.
- After undoing "Apply earlier edits", the question was not asked again at the next start; the note of a same-scene precise match disappeared after a restart.
- A large classical repair can show another texture in the fitted preview than in the export; the app now says to check it at 100%.
- Tool search still showed the names of the old tabs.
- Batch export into the photo's own folder added "_02" to every file name.
- In Focus view, F6, F7 and F8 did nothing at the first press; and an editor panel that had been put away was open again after a restart.

## Changed
1. **RAW photos look different by default** (Legacy engine). Shadows are deeper, highlights brighter and colours more saturated, with Sharpening 40, Colour Noise Reduction 25, False Colour Suppression 50 and lens corrections on. **RAW photos you have already edited change too.** To get close to the earlier look, set Look to "Before 3.0 (follows the camera JPEG's brightness)", set Lens Corrections to Off and set those sliders to 0. Older photos with masks, brush strokes or portrait edits get the vignetting correction only, so nothing moves out of place.
2. **Ctrl+E now exports with the previous settings.** The export dialog is on **Shift+E**.
3. **Delete now deletes photos** (it asks first, and the file stays on disk).
4. Fast Fuji RAW develop is on by default for full-size X-Trans photos, and the Mac app now uses several cores. Turn it off in the Compute menu to go back to the slower three-pass develop.
5. JPEG quality 99 and 100 use compression close to Lightroom's highest quality. A test photo at 100 is about 37% smaller. Quality 98 and below is unchanged.
6. The edit panel is regrouped into Profile, Light, Color, Effects, Detail and Mask. The Film Lab tab is now called Presets.
7. The old layout (folders on the left, tabs across the top) has been removed; only the new interface remains. Photos open on the Edited view, and the histogram shows the cropped and rotated picture.
8. Saved same-scene color matches have to be analysed again once.
9. The app, its files and its folders are named Huewright and have a new icon. The first start copies your edits, settings and models from the ToneRelay folder to the new one; the old folder stays as it is.
10. **B is now the mask brush** (AI Removal is H). Ratings, flags and tags can be undone with Ctrl+Z.
11. Older edits with several reshaping sliders look stronger, because the sliders no longer weaken each other.
12. The most saturated colors (one of red, green or blue already at its limit) are no longer changed by an edit. Against earlier versions these colors differ by at most 4/255, nearer to the original, and by more only behind a very steep curve or levels.
13. The version is 3.0.0. Test builds were shown as 2.5 and 2.8; the look "Before 2.8" is now called "Before 3.0", and stored settings are unaffected.

## Install and roll back
1. Quit the old version and back up your catalog, XMP files, presets, models and settings.
2. Extract the ZIP to a **new folder** and open `Huewright.app` or `Huewright.exe`. Your existing edits carry over.
3. The Mac app has an ad-hoc signature and is not notarized by Apple. If macOS blocks the first launch, open System Settings › Privacy & Security and click Open Anyway.
4. To roll back, quit 3.0, open the old version and restore the backup from step 1.
5. Versions from before the rename (ToneRelay) are not notified of this update. Download it manually.
6. After upgrading, use the new version only. The old folder is copied once, at the first start; edits made in an old version afterwards stay in the old folder and do not appear in 3.0.

## Known limitations
- Lens corrections, looks and AI RAW Denoise work with the Legacy engine only and were checked mainly on the Fujifilm X-T5. Lens corrections support Fujifilm RAF files only.
- The fringe correction does nothing when it cannot measure a photo reliably. Noticeable coloured dots can remain in fine detail such as hair.
- AI RAW Denoise takes a while the first time on each photo (about 2 minutes for 40 megapixels on a two-core test machine without a GPU); changing its amount afterwards is quick. Using it together with AI Denoise makes the picture soft, so use one at a time.
- Upright, Auto Tone and the .xmp conversion are our own methods. Results are not identical to Lightroom's.
- Lens Blur is still **experimental**. Hair and body edges can be blurred by mistake, so check them at 100% before exporting.
- Some Portrait V2 research models allow non-commercial use only. Their terms are shown before you turn it on.
- The packages were verified on GitHub's Mac and Windows test machines. Full acceptance on a physical Apple M4 and an NVIDIA RTX 3080 is still open.
- AI Stray Hair Removal can take window frames, stone walls or lettering for hair, and Protect Hairstyle has limited effect. Check the result at 100%.
- Reference color match brings over only part of a look when the reference shows another scene; high-contrast looks least of all. A reference that is the same photo is matched most closely.
- Height, leg length and similar reshaping sliders stop having more effect beyond about 50 to 70 on most photos.
- Uncompressed RAW files of a burst can have exactly the same size and time. After renaming they cannot be told apart, and their earlier edits are then not applied (you are told). Rename a file back and its edits return.
- The catalog backups and the earlier XMP versions are kept in Huewright's folder on this computer and do not travel with the photos. The app's own file window and the single window were verified on test machines only, not on a physical Windows computer.
- A repair still being computed in the background when the app is quit is not kept. On a photo that was straightened but not cropped, the photo's edge does not count as part of a ring: draw the ring whole.
- An XMP file saved by 3.0 opens in older versions without the settings of the new features.
- 3.0 is this app's version number. The new RAW engine and the new relighting mentioned in earlier notes are still research and are not in this release.
