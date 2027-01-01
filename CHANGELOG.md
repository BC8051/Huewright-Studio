# Huewright Studio changelog

[繁體中文](CHANGELOG.zh-TW.md) · [简体中文](CHANGELOG.zh-CN.md)

## 3.2.0 · Build 32000

For installing, see the [3.2.0 release notes](docs/studio/RELEASE-3.2.0.en.md).

This version adds photo management (virtual copies, albums, snapshots, filters, two photos side by side, importing from a memory card, client selection), exporting several versions at once with layouts for social media, and retouching one person of several, character colors, eye makeup, sky replacement and scene effects. It also fixes more than ten problems of 3.1.0.

> **Before you upgrade**
>
> - **Photos you edited before export to the same files.** Every new feature does nothing until you turn it on.
> - **The preview in the window differs from 3.1.0 in two cases**: photos that use AI denoise together with an AI mask, and photos with Creative Rays. In 3.1.0 their preview did not match the export; now the preview shows what is exported. The exported files are the same as before.
> - **Unedited RAW files from an OM-3 with the 17mm F1.2 get their distortion corrected**, so they look different than in 3.1.0.
> - **Virtual copies, snapshots, albums and the rules for newly opened photos are kept in this computer's catalog only.** They are not written to the `.xmp` beside the photo and do not travel to another computer.
> - **3.1.0 and 3.0.1 can open folders that 3.2 has used**, but they do not show these. If you go on editing a photo in the older version, the settings only 3.2 has are lost for that photo (the older version tells you first).
> - **Upgrading from 3.0 or earlier**: please read ["Before you upgrade" for 3.1.0](https://github.com/BC8051/Huewright-Studio/blob/v3.1.0/docs/studio/RELEASE-3.1.0.en.md) first.

### New

#### Photo management
- **Virtual copies** (Photo › Create Virtual Copy, **Shift+M**): several versions of one photo, each with its own edits, stars and name, without a second file.
- **Albums** (on the left, **Ctrl+N**): photos from different folders in one list. No file is moved. A photo whose file is gone is marked "Not found".
- **Steps and snapshots** ("Steps" on the left): click any step to go back to it. A snapshot you name is kept, also after you close the program.
- **Filter and sort** (under the grid): by capture time, ISO, focal length, camera, lens and rating.
- **Similar photos**: a burst is gathered into one group that you can fold. "Mark Eyes That May Be Shut" is off by default.
- **Rules for newly opened photos** (Photo › Rules for Newly Opened Photos…): for example "ISO 3200 and above: AI denoise 40". They apply only to photos without edits and without settings of their own. There are no rules until you make one.
- **Edits follow renamed photos**: after photos of a burst are renamed, exchange names or move to another folder, each keeps its own edits.

#### Culling
- **Side by Side** (**Alt+C**): two or more selected photos next to each other, zoomed and moved together. Each can be shown at its own eyes, and you can rate them right there.
- **Capture data**: under the histogram you see ISO, focal length, aperture and shutter speed, and below them camera, lens and exposure compensation. Canon CR3 files are read too.
- **Even Out Faces When Pasting** (in the Copy Settings window): when you paste to a whole set, exposure and temperature are adjusted a little for each photo by the brightness and skin tone of its main face. The ordinary sliders are changed, so you can see and change the result, and one undo takes it all back.

#### Importing and delivering
- **Import from Memory Card** (File › Import from Memory Card…): copies, renames by a rule, can make a second copy elsewhere, and reads every file back to compare it. An import that was interrupted can go on. Nothing on the card is deleted or written; videos are not copied, only counted.
- **Client Selection** (File › Client Selection…): makes a web page that opens offline, with a number printed on each photo. Your client ticks photos and sends you the numbers; "Paste Client Selection…" marks those photos as picks. Nothing is uploaded anywhere.
- **Several versions in one export**: save format, long edge, sharpening, watermark, folder and file name as a named set, tick a few and export them all with one click. Each photo is worked out once.
- **Layouts for social media**: a border in white or a color of your choice, padding to 4:5, 1:1 or 9:16, collages of 2 to 9 photos, and before/after pictures, all with a live preview. They are added on export only and do not change the photo's edits.
- **Edit in Photoshop…**: writes a 16-bit TIFF with the current edits and opens it. When you save, the result appears beside the original photo. If Photoshop is not found you can choose another program.
- **Color Space**: export in Display P3 or Adobe RGB, with the profile embedded. There is also "Smooth gradients", off by default.

#### Portrait
- **One person of several**: click a person in the photo, and skin, features, makeup, face shape, body and Color Match for parts apply to that person only. The person is remembered by the place in the photo. Faces are not recognized.
- **Character Colors**: save the colors of hair, skin and clothes from a finished photo under a name, and apply them to another photo or a whole batch with one click. A template holds colors only, no photo, and can be exported for others.
- **Eye Makeup**: eye shadow, eyeliner, lashes and iris color, for one eye or both, and for one person only if you wish.
- **Face Form**: one slider that changes light and shade only, not the shape of the face.

#### The picture
- **Replace Sky**: use a sky photo of your own. Color temperature and brightness of the whole picture follow it, and the amount can be set. A gap that was missed can be added with a click. No sky pictures come with the program.
- **Scene Effects**: petals, snow, sparks and rain, all drawn by the program. Set amount, size, direction, blur and color. They are placed in front of and behind things by depth, and keep off faces by default. The same photo gives the same result every time.
- **Blue, Orange and Green Mist Style** (Optics › Optical Diffusion): imitations of blue, orange and green soft filters. Blue softens strongly and gives shadows a little blue; orange tints the whole photo warm orange and keeps blacks solid; green tints it pale green. Strength 50 is about one filter, 100 about two stacked. Color Ring adds a ring of colored light around a single strong light such as the sun and is off by default. They are modeled on measurements of published comparison photos, not on data from a filter maker, and are not promised to be identical.

#### Lenses and cameras
- **Lens corrections**: new for Olympus / OM System and Canon, with your own `.lcp` files, with the Lensfun database (1,480 lenses), and with manual distortion and manual vignetting.
- **Fujifilm camera settings**: click the camera line of a Fujifilm photo to see the film simulation, grain, white balance shift and other settings it was taken with.
- **Use the Colors of the Camera JPEG**: adjusts the colors toward the camera's own JPEG inside the RAF. It is applied only when you click, and can be undone. It is not Fujifilm's own color.
- **Trackpad gestures**: pinch to zoom, slide with two fingers to move the photo. The mouse wheel works as before.

### Improved

- **Color Match for parts**: when the window comes to rest it is worked out once more in the background, so edges are closer to the export.
- When a lens correction changes, masks, repairs, lights and the crop move with the picture, in the same undo step.
- Pressing **B** with several masks no longer pauses.

### Fixed

- AI denoise together with an AI mask: the window, the 100% view and the export differed.
- Creative Rays: preview and export differed. A quick version is shown first and replaced by export quality when it is ready.
- The selected photo in the strip at the bottom was tinted blue.
- `.ORI` files could not be opened. They open now, and their settings are saved as `P1.ORI.xmp`, apart from those of `P1.ORF`.
- Photos smaller than 8 pixels could not be exported with content protection on.
- "-4.00 EV" was cut off in the value field.
- Closing the program while a repair was being worked out dropped it. Now you are asked: wait until it is done, stop and close, or cancel.
- Single-channel RAW files from monochrome cameras could not be opened. The program now tries to open them, with fully neutral color.
- Photos of a burst that exchanged file names got each other's AI denoise result.
- After the first right-click, the menu no longer followed the selected photos.
- A photo of only a few pixels gave a warning every time its eyes were looked for.
- When the text in the bottom row changed between Chinese and Latin letters, the photo above it moved by 3 pixels.

### Known limitations

- **Lens corrections**: the only new lens applied automatically is the 17mm F1.2 on the OM-3. Other Olympus, Canon and Lensfun lenses have not each been compared with the camera's JPEG; the program tells you about them, and you turn them on yourself.
- **Display P3 and Adobe RGB**: the colors are correct, but there are no more colors than in sRGB.
- **Edit in Photoshop** has not been tried with a real Photoshop. **Import from Memory Card** has not been tried with a real card and reader; a camera or phone connected by cable is not seen.
- **Client Selection**: which number belongs to which photo is known only on this computer, so paste the selection on the same computer. The file preview of an iPhone may not let the client tick photos; the page then asks them to write the numbers down. With the pictures inside the page, 200 photos are about 46 MB, more than many mailboxes accept.
- **Eyes that may be shut** is cautious, and eyes looking down may be marked too, so it is off by default. The program does not judge whether a photo is sharp, and never excludes or deletes photos by itself.
- **Even Out Faces When Pasting** has been checked with very few photos of real people. With painted skin, masks or heavy makeup only brightness is adjusted, or nothing.
- **One person of several**: where people overlap, hands and clothes may go to the wrong person. Group photos of five or more people have not been checked.
- **Character Colors**: fur collars, props in the hand and a background of the same color may change with them. A template applied to a different costume gives unpredictable results.
- **Eye Makeup**: on a face in profile with hair over it, eyeliner may be drawn on the white of the eye. Under colored light the iris color often has no effect.
- **Replace Sky**: white roofs and snowy mountains before a white sky lose a little; haze on the horizon and the sun in the picture leave traces; reflections and the direction of light are not handled. An exported `.cube` and a DNG that keeps the RAW do not contain the new sky. Without a graphics card the first preview after choosing a sky takes about 11 seconds.
- **Scene Effects**: a full mask or helmet is not recognized as a face; snow at night is rather dark; with petals at their maximum, dragging stutters.
- **Trackpad**: on Windows a two-finger slide cannot be told from the wheel and still zooms.
- **Colors of New Cameras** (Update Center) can read updates, but there is nothing to download yet; it says that the built-in camera colors are in use.
- `.ORI` files and RAW files of monochrome cameras have not been checked with files from real cameras.
- Most of the known limitations of 3.1.0 still apply; see the [3.1.0 notes](https://github.com/BC8051/Huewright-Studio/blob/v3.1.0/docs/studio/RELEASE-3.1.0.en.md#known-limitations).

## 3.1.0 · Build 31000

For installing, see the [3.1.0 release notes](docs/studio/RELEASE-3.1.0.en.md).

In this version your edits travel with your photos. It adds a view that shows only the eyes, Adaptive colour, Color Match for skin, hair or clothes, and lighting with several lamps. RAW files from Sony, Nikon Z and Panasonic now get lens corrections too.

> **Before you upgrade**
>
> - **You will find `.xmp` files beside your photos.** Edits, ratings, flags and tags are now saved there automatically. Photos you edited before get theirs when you open their folder. Your original photos are never changed. To turn this off, open Preferences (Ctrl+,) and clear "Save the settings beside each photo while editing (XMP)".
> - **Photos you edited before look the same.** To use the new glow, lighting or retouching on one of them, click "Use the new…" or "Switch to new…" in its panel. You can undo this.
> - **Unedited RAW files from Sony, Nikon Z and Panasonic get lens corrections**, so they look different than in 3.0.1.
> - **Upgrading from 2.4.0 or earlier**: the default look of RAW photos, some shortcuts and exporting have changed as well. Please read [what changed in 3.0.0](https://github.com/BC8051/Huewright-Studio/blob/v3.0.0/docs/studio/RELEASE-3.0.0.en.md#changed) first.

### New

#### Edits travel with the photo
- About a second after a change, the settings are saved beside the photo. Move the whole folder to another computer, open it in Huewright, and the edits and ratings are there.
- RAW files get `DSCF0001.xmp`, the name Lightroom uses. JPEG, HEIF, TIFF, PNG and DNG files get `DSCF0001.JPG.xmp`, which Lightroom does not read.
- Edits that Lightroom has already saved in an `.xmp` are kept. Ours are stored separately in the same file.

#### Culling: Eyes Only
- Press **Y**. In the grid each cell shows only the eyes; in the single view you go straight to the eye and stay there as you move to the next photo.
- Press **N** for the next face, or **Shift+Y** to see the developed photo at 100%.
- You see the JPEG that the camera stored in the file, so there is no wait for the RAW. Huewright does not judge whether a photo is sharp and does not change your ratings.

#### Adaptive colour
- A new choice in Edit › Detail › Look. It decides how much to lighten or darken each area from the brightness, subject and sky of this RAW photo. Set its strength from 0 to 200%. The default is still Standard.

#### Color Match for parts of a photo
- Match has a new row, Apply to: Whole photo, Skin, Hair, Clothes. You can choose more than one. Hair is matched to the hair in the reference photo, and so on.

#### Portrait and masks
- **Eye Veins** (Portrait › Face & Makeup) removes only the red vessels on the white of the eye.
- Masks now have **Texture**, **Clarity** and **Color Grading**.

#### Multiple Lights
- Optics › Multiple Lights adds up to four lamps to a photo. You can dim the ambient light. The lamps cast shadows, and you can set how soft they are.

#### Creative Rays
- New sliders: Source threshold, Haze variation and Light on surfaces. Sliders that would do nothing are hidden.
- Snap to Nearest Bright Spot moves a light to the nearest lamp, sun or window. It works for Multiple Lights too.

### Improved

- **Lens corrections.** RAW files from Sony, Nikon Z and Panasonic are straightened and freed of red and blue fringes with the data in the file. Nikon Z files also have their vignetting corrected. Lenses of other makers work too, as long as the camera wrote the data into the file.
- **Glow.** Red, blue and magenta lamps glow in their own color. Warm Halation appears only around bright lights in the dark, and white backdrops no longer turn red. Dragging the sliders is faster.
- **AI Stray Hair Removal** rarely mistakes the background for hair now, and is much faster.
- **Blemishes** look the same in the preview and the export, with fewer false finds.
- **Red eyes.** Photos without red eyes are no longer changed by mistake. Natural Portrait no longer includes Red-Eye Reduction.
- **Creative Rays** also protect small people in the picture. A window no longer blocks its own light.

### Fixed

- Small white dots where a Top light column begins. Columns already on your photos stay as they are; click Reset Creative Rays to use the new method.
- On a Mac, Enter did nothing in the grid.
- The photo jumped by a few pixels whenever the app was busy.
- In English and Simplified Chinese, "Download the AI RAW Denoise Model" did nothing.
- After a photo file was replaced by another picture, Undo stored the settings of the old one for the new one.
- A single damaged record in the edit catalog was not restored from the daily backup.
- Huewright could not find its own settings in an `.xmp` that ExifTool had changed.

### Known limitations

- **We have not opened these `.xmp` files in Lightroom itself.** If you rate a photo in both programs, the later rating counts.
- Eyes Only does not always find the eye, above all in faces that are partly hidden, in full profile or under a helmet. If it is wrong, right-click and choose The Eye Is Here.
- Adaptive colour works on RAW files developed with Legacy only, and will not match the Lightroom feature of a similar name. At high strength, dark edges against a bright sky can show a faint bright line.
- Color Match for parts takes the skin, hair and clothes of the whole photo. You cannot pick one person out of several, and a backdrop or veil of the same color may change as well.
- Eye Veins is cautious. Very faint vessels and those close to the eyelid stay.
- Multiple Lights cannot remove the light that is already in the photo. Shadows do not show single hairs or lashes.
- There are no lens corrections for Canon and Olympus / OM System yet.
- RAW files from Sony, Nikon Z and Panasonic take a little longer to open and export than in 3.0.1. Exporting with Color Match for parts takes about two to three times as long as for the whole photo.
- With AI Denoise and "Soft style suggestion (keep content)" on together, the preview and the export differ slightly.

## 3.0.1 · Build 30001

Installation is in the [3.0.1 release notes](docs/studio/RELEASE-3.0.1.en.md).

### Fixed

- **Wrong colors from new cameras.** The X-E5, GFX100RF, X-T30 III, Nikon Z50 II and Z5 II, OM-3, Panasonic S1R II and S1 IIE, Sony A7 V and RX1R III now use their own colors. They were off, and nothing said so.
- **Magenta pictures from the Canon R6 Mark III and PowerShot V1.** Their black level was read wrongly.
- **Black (or green) borders at the right and the bottom** of lossless files from the A7 V, A1 II and RX1R III, and of files from the X-T30 III and X-M5.
- **Sony Compressed and Compressed HQ, and Nikon High Efficiency (HE and HE★) did not open.** 3.0.0 called them incomplete or damaged. They open and can be edited now. Tried with files from the A7 V, Z8, Z9, Z f, Z6 III, Z5 II and Z50 II. Opening one takes about half a second longer than a lossless file.
- **RAW files from the Panasonic S1, S1H, S1R, S5, G9, LX3, FZ28 and FX150 and the Leica D-LUX 4 did not open.** 3.0.0 called them incomplete or damaged. The files were fine, and they open now.
- **Canon CR3 files taken with HDR PQ on did not open.** Their built-in preview is HEVC, not JPEG. They open now.
- **Fine white dots in the sky.** With the default Legacy engine and the Standard look, some photos showed fine white dots in a large, even sky or on a plain wall. Huewright now checks each photo and corrects only those where the dots can be seen. Their brightness also comes closer to the camera's JPEG.

### Changed

- **Cameras Huewright does not know** use the average colors of the maker's other cameras, and Edit › Detail says so. Until now their photos were shown with wrong colors.
- **Newer colors** for the R50 V, S1 II, A1 II, OM-5 II, OM-1 II and Panasonic FZ80 / FZ82 / FZ83 / FZ85. The difference is small and invisible in most photos.
- **RAW files that cannot be unpacked** show the camera's JPEG and the reason. They are no longer always called damaged.

### Your earlier edits

- Where a border is gone, masks, brush strokes, repairs, lights and the crop are moved to the new frame. They stay on the same things in the photo.
- A custom color temperature is converted to the new number. The photo looks almost exactly as warm as before; extreme values such as 2500 K may differ a little.
- If you ran Color Match on a photo with wrong colors, analyze it again.

### Known limitations

- Sony Compressed and Nikon HE were tried only with the cameras listed above. Such files from other cameras may not open. Native F cannot unpack these two; use FP32 or Legacy.
- If a file cannot be unpacked, convert it to DNG with Adobe DNG Converter first (we have not tested this), or set the camera to lossless compression.
- Textured surfaces such as wallpaper or concrete can still show small white patches; FP32 renders them more smoothly. Very noisy skies can also keep some dots.
- Canon HDR PQ files have no JPEG preview to match. They can look dark with Legacy; raise Exposure or use FP32.

### Cameras we could not check with a real photo

- X-T6, Canon C50, Nikon ZR, Sony A7R VI and RX10 V, OM System PEN, Panasonic L10 / ZS300, Hasselblad X2D II. They use their published colors, but we had no files from them. Edit › Detail says so.

## 3.0.0 · Build 30000

A tutorial for the new features, installation and known limitations are in the [3.0.0 release notes](https://github.com/BC8051/Huewright-Studio/blob/v3.0.0/docs/studio/RELEASE-3.0.0.en.md).

### New

#### Interface and browsing
- **A new interface.** The editing tools are on the right edge; one panel is open at a time, and a second click puts it away. Photos, folders, the filter and the model library are on the left edge. Grid, Photo and Compare are at the top.
- **Lightroom-style shortcuts.** G / D for grid and photo, C to crop, 0–5 to rate, Z / X / U for flags, B for the mask brush, H for the healing brush, arrow keys to move between photos, Space to zoom, and more. Press **?** for the full list.
- **Deleting photos.** Delete moves a photo to the Deleted Photos list, where you can restore it. The file goes to the system trash only if you choose Delete for Good there and confirm again.
- **Edited badge.** Edited photos carry a small badge, and their thumbnails show the edit. The filter bar can show edited or unedited photos, or filter by flag.
- **Full screen (F), photo information (I), Auto Tone (Shift+A) and Preferences (Ctrl+,).**
- **Renamed or moved photos keep their edits.** Opening a folder asks once whether to apply the earlier edits. Photo › After a photo is renamed or moved can make that always or never. Edits, ratings, flags and tags are brought over.

#### Crop and geometry
- **Crop (C)** with fixed or free aspect ratios. You can change it again at any time.
- **Rotate, flip and straighten**, plus sliders for Distortion, Vertical, Horizontal, Rotate, Aspect, Scale and offset.
- **Upright**: Auto, Level, Vertical and Full. With Guided you draw two to four lines on the photo; their ends can be moved and each line can be removed on its own.

#### RAW development (Edit › Detail)
- **Five looks**: Standard, three Scene exposure looks, and Before 3.0 to keep the earlier rendering.
- **Lens Corrections** read the data inside Fujifilm RAF files to correct vignetting and distortion, and reduce red and blue fringes automatically.
- **AI RAW Denoise**, a noise-reduction model that keeps detail. It shows its GPL-3.0 license first and downloads (about 58 MB) only after you agree.
- Sliders for **Sharpening, Luminance Noise Reduction, Colour Noise Reduction, False Colour Suppression and Hot Pixel Removal**.
- The existing **AI Denoise** has a new Detail slider that reduces smearing.

#### Presets, copying and export
- **Preset browser.** Import several .xmp / .cube files or a whole folder. Each thumbnail is your current photo with that look, and pointing at one previews it on the photo. An .xmp made of slider values can be expanded to sliders and adjusted.
- **Copy Settings (Ctrl+C / Ctrl+V).** Choose which groups to copy; Modified Only ticks the ones you changed.
- **Simple export sheet**, with a preview on the left and one column of settings. The full dialog is still there and you can switch at any time.
- **Export is for the selected photos**: with several photos selected, Export… exports those, and the button says how many.
- **Live histogram**: while you drag Exposure, Contrast and the other sliders, the histogram above them and the clipped shares follow; you no longer wait for the release.

#### Protecting your edits
- **A daily backup of the edit catalog.** A copy is made after the first start of each day, and the five newest are kept. When the catalog file is damaged, the repair brings back from the backup the edits that can no longer be read from the damaged file, and tells you how many and from which day's backup.
- **One window only.** Starting the app while it is running brings its window to the front. Before, a second copy opened, and of two edits of the same photo the one saved last replaced the other.
- **Earlier XMP versions** (File › Earlier XMP Versions…, for camera RAW files). The versions that saving an XMP replaces are kept, up to ten per photo; you can apply the settings of one (it can be undone) or save it as a file. No `.bak` files are left in the photo folder any more; those left earlier are taken in the next time that photo's XMP is saved or this window is opened (beyond ten, the older ones stay where they are).
- **After another program has changed a photo's file, you can choose to apply the earlier edits all the same**, and the rating, flag and tag come back with them (it can be undone). A rating given since is not replaced. Before, the photo opened unedited, without a word.
- **Windows: Huewright's own file window** (File › Use Huewright's Own File Window). Turn it on for a computer on which the app quits by itself when a file is opened or chosen: nothing that other software has put into File Explorer is loaded then.

#### Masks
- **You see a gradient while you draw it**: the covered area and the adjustment follow the pointer. Afterwards, drag the handles on the photo to move it, turn it or change its size; there is no need to draw it again.
- **Masks can be added to and subtracted from**: any mask takes further components with Add, Subtract or Intersect: a brush, a gradient or an AI selection. For example, select the person, then brush away what was selected by mistake.
- **Brush mask**: paint on the photo; hold Alt/Option or tick Erase to remove. **[** and **]** change the brush size.
- **More accurate AI selections**: AI Person and AI Sky use a new scene model, and the edges of people (hair, fingers, clothes) are refined separately; things beside the person, tree trunks and floors are no longer taken in. AI Subject and AI Background use the fine model by default and leave out the walls, ground and sky around the subject.
- **New selections**: AI Architecture, AI Vegetation, AI Mountains, AI Water, AI Ground.
- **No feather on a new AI mask**: its edge is the outline that was found; pull Feather for a softer one.

#### Removal and repair
- **Draw round it to select it.** In AI Removal & Repair, draw a ring round what should go with the brush and release: everything inside is selected, with no need to paint it in. The ends need not quite meet. For something at the photo's edge, draw in from the edge and back to it: the edge counts as part of the ring.
- **Changing photos no longer interrupts a repair.** While a repair is being computed you can go to another photo, page or folder: it is finished in the background and applied to its photo (it can be undone), and the next photo's preview does not wait for it. If that photo was edited meanwhile and the repair cannot be applied, the photo offers Repair Again on your return.
- In Applied regions, **Delete** removes the selected repair. The clone stamp keeps its source after a repair, so you can stamp again.

#### Portrait, beams and blur
- **Even Backdrop and Smooth Clothes** (Portrait › Skin › Backdrop & Clothes).
- **Reference color match** recognizes a reference that is the same photo (graded again or cropped) and applies its look exactly; an ungraded reference changes nothing. References of other scenes have more effect than before, and the panel says how much the photo changed and which control makes the match stronger.
- **Clothes protection**: when clothes keep a leg slider from working, a button beside it turns the protection off for that photo.
- **Creative Rays**: set the width and intensity of the top column and stage spotlight, or drag the beam's edge lines on the photo.
- **Lens Blur** (experimental): finer subject selection, and blurred areas get the photo's own grain back.
- **Portrait V2** (research) can show its masks, so you can see what it recognized.

### Fixed

#### Edits and photo records
- **Edits could be lost** after one failed save, while the catalog was in use by another program or damaged, after the clock was set back, in a crash during quick adjustments, and for photos on a memory card after a change of time zone. Saving is now tried again, and the app says so when it cannot read the catalog.
- Changing photos with a key while a slider, curve or mask handle was held also edited the next photo.
- A folder moved away and back showed the edits from before the move.
- Settings from a newer version in a photo's XMP were opened without a warning and overwritten by the next edit.
- When the XMP beside a RAW file was newer than the edits on this computer and differed from them (saved after editing on another computer, for example), the edits of this computer were shown without a word. The app now asks which to use.
- The note of a same-scene precise match disappeared after a restart.

#### Stability and speed
- The interface froze for seconds when browsing RAW folders and on the first AI removal.
- The app kept retrying, and slowed down, next to a photo that could not be opened.
- The app closing suddenly when a file window opened (Windows): one possible cause is removed. If it still happens on your computer, use Huewright's own file window, described above.
- The app waited forever for a graphics driver that did not answer, or when closing with work still running.
- A RAW file that was not copied completely used up all memory. The app now says that the file is incomplete.

#### RAW and image quality
- Some Fujifilm night photos had a green preview (exports were correct).
- Color noise, single colored dots, hot pixels and tinted shadows in high-ISO photos.
- False color on fine texture.

#### Portrait, AI and light effects
- Eye and mouth masks were misplaced on tilted faces, and distant people were not selected.
- Portrait V2 sliders lagged, and one photo's analysis could be applied to the next.
- One AI model that could not run made the whole preview and export fail.
- Strong height or leg sliders weakened the other reshaping sliders; the chest was misplaced on people turned sideways or away; and face retouching was misplaced on people lying down and on upside-down photos.
- Blemish removal took eyelashes, eyebrows and nostrils for blemishes.
- Scatter Density and Haze of Creative Rays had almost no effect.
- Without the depth model, or without the LaMa version that a stored repair needs, the photo had no preview at all. Now only that effect is left out, and the status line says what is missing and which model to install in the Model Library.
- When the fine subject model was damaged or missing, AI Subject, AI Background and AI Person masks silently used the coarser model. A ⚠️ beside the mask now says so.
- A large classical repair can show another texture in the fitted preview than in the export; the app now says to check it at 100%.

#### Export
- Grainy film scans were exported lighter than the preview after conversion.
- Batch export overwrote color matches made photo by photo. It now matches only photos that have none.

#### Interface
- The picture turned blurry while a slider was dragged and jumped on release.
- The mouse wheel changed sliders it passed over. It now only scrolls the panel.
- Misaligned grid view, and double-clicks that sometimes did not open the photo.
- The app jumped back to the first photo after one was removed from the list or filtered out. It now goes to the next photo, or the previous one at the end. Deleting works the same way.
- Reset Develop Adjustments also cleared Lens Blur and Creative Rays. Each category now has its own Reset.
- Some headings, notes and messages were untranslated in the English and Simplified Chinese interface.
- Very flat or very narrow photos had no thumbnail.
- In Focus view, F6, F7 and F8 did nothing at the first press.

### Changed
1. **RAW photos look different by default, including those you have already edited** (Legacy engine). Shadows are deeper, highlights brighter and colors more saturated, with Sharpening 40, Colour Noise Reduction 25, False Colour Suppression 50, Hot Pixel Removal 25 and lens corrections on.
   - To get close to the earlier look, set Look to "Before 3.0 (follows the camera JPEG's brightness)", set Lens Corrections to Off and set these four sliders to 0.
   - Older photos with masks, brush strokes or portrait edits get the vignetting correction only, so nothing moves out of place.
2. **Ctrl+E now exports with the previous settings.** The export dialog is on **Shift+E**.
3. **Delete now deletes photos** (it asks first, and the file stays on disk).
4. Fast Fuji RAW develop is on by default for full-size X-Trans photos, and the Mac app now uses several cores. Turn it off in the Compute menu to go back to the slower three-pass develop.
5. JPEG quality 99 and 100 use compression close to Lightroom's highest quality. A test photo at 100 is about 37% smaller. Quality 98 and below is unchanged.
6. The edit panel is regrouped into Profile, Light, Color, Effects, Detail and Mask. The Film Lab tab is now called Presets.
7. The old layout (folders on the left, tabs across the top) has been removed; only the new interface remains. Photos open on the Edited view, and the histogram shows the cropped and rotated picture.
8. Same-scene precise match is now on by default. Matches saved before have to be analyzed again once.
9. The app, its files and its folders are named Huewright and have a new icon. The first start copies your edits, settings and models from the ToneRelay folder to the new one; the old folder stays as it is.
10. Ratings and tags of photos can be undone with Ctrl+Z too.
11. Older edits with several reshaping sliders look stronger, because the sliders no longer weaken each other.
12. The most saturated colors (one of red, green or blue already at its limit) are no longer changed by an edit. Against earlier versions these colors differ by at most 4/255, nearer to the original, and by more only behind a very steep curve or levels.
13. The version is 3.0.0. Test builds were shown as 2.5 and 2.8; the look "Before 2.8" is now called "Before 3.0", and stored settings are unaffected.

## 2.4.0 · Build 20410

- Added Creative Rays (seven light modes, up to four lights, per-light colour temperature and colour wheel), optional AI colour matching (off by default) and the Lens Blur native CPU core with foreground/background blur and in/out-of-focus transition controls.
- Lens Blur is experimental in this release. It is not at Lightroom quality; hair and body edges can be blurred by mistake. Check edges at 100% before exporting.
- Collapsible folder, edit and filmstrip panels; Lightroom-style Develop panel order; much faster thumbnails for camera HEIF files.
- Portrait V2 (research) is opt-in: its tab is greyed until the user reads the research models' terms and agrees; only then are the models (about 216 MB, not in the installer) downloaded. Some of these models are limited to non-commercial research or evaluation (SegFormer-B2 clothes under the NVIDIA SegFormer licence); a later release will switch to clearly licensed models.
- Same content as 2.4.0-beta.3 (Build 20402); only the version identity changed.

## 2.3.3 · Build 20303

- Fixed FP32 RAW previews of 2×2 Bayer cameras (for example Sony and Canon). Red and blue were shifted about a quarter preview pixel, so previews looked soft and blocky next to the full-size result. Full-size development, exports, Legacy, Native CPU and X-Trans are unchanged.
- At fit-to-screen sizes the FP32 Bayer preview no longer changes visibly with the RAW noise slider; full-size development still applies it. The earlier preview exaggerated that effect.

## 2.3.2 · Build 20302

- Added optional RAW Lab Native C++ CPU development alongside the unchanged Legacy and FP32 choices. Existing defaults remain unchanged.
- A closed object-removal brush stroke now fills the enclosed area. This release removes lighting and volumetric-ray authoring while preserving previously saved edits. Glow, optical diffusion, Lens Blur, and the existing RAW engines remain.

## 2.3.1 · Build 20301
- Added four offline procedural volume-light presets, controllable shaft geometry, manual foreground protection and model-free canvas lights. Saved 2.3 lighting remains reproducible.
- Fixed LaMa tile overlap, transient inference recovery and repair confirmation. Failed or canceled repairs preserve the selection.
- Updated release discovery for verified four-file releases. 2.3 users must upgrade manually once.

## 2.3.0 RC 1 · Build 20300

- Added draggable light controls and a dedicated Tyndall tab.
- Added AI Removal & Repair, experimental people removal and optional MODNet alpha matting.
- Added GitHub update notifications, trilingual tool search, resizable side panels and Focus view.

## 2.2.0 RC 1 · Build 20200

- Native-grid X-Trans previews and stricter CFA and partial-highlight handling.
- Robust multi-reference scene matching and bounded monotone tone fits.
- Multi-light effects, depth-occluded shafts and optical diffusion.
- BiRefNet Lite, four Model Library profiles and AI mask combinations.
- Local portrait Dodge and Burn, photo ratings and tags, export sharpening and encoding options.
- Updated the bundled HEIF decoder to Pillow-HEIF 1.9.0 and added packaged 10- and 12-bit import checks.
- Native re-extracted ZIP tests and one-click physical hardware validation tools. Hardware acceptance is pending.

[繁體中文](CHANGELOG.zh-TW.md) · [简体中文](CHANGELOG.zh-CN.md)


## 2.1.0 · Build 20100

- Added an in-app Model Library with embedded and installed models, version switching, verified install, and rollback.
- Added Depth Anything V2–based point lighting to Light Studio. The edit can be saved and reversed, and is applied to previews and rendered exports.
- Added full offline release packaging for Apple Silicon, Intel Mac, and Windows x64. The full package selects Depth Anything V2 Small FP32 and LaMa FP32. Compact alternatives are included.

## Build 20009 — Native preview stability

- 防護 RAW/HIF 解碼與全尺寸預覽的緩衝區生命週期，跨解碼器與 GUI 之前取得 NumPy 所有的連續 RGB16。
- 100% 比較預覽的可視裁切改於 Qt 下一輪事件準備；paintEvent 只繪製已分離的 QImage，暫未準備時沿用一般預覽。
- 波形、RGB Parade、向量示波器改預先產生獨立 Qt 影像，不在視窗重繪時反覆建立 NumPy RGBA 圖。
- 增加本機 Python faulthandler 日誌；不自動上傳。
- 依 macOS EXC_BAD_ACCESS / NumPy array assignment / QWidget paintEvent 堆疊進行防護；未在目標 macOS 或 Windows 實機重現或驗證根因。
- 保留 Build 20008 累積更新、HIF、RAW Kelvin、即時拖曳和 As Shot 比較。

# ToneRelay 2.0.0-beta.1

基準為 1.8.1 身分已核對的桌面發行包。

- 新增逐張可選的 FP32 RAW 顯影。Bayer 與 X‑Trans 分流，保留 Bayer 邊緣導向、線性插值和 LibRaw AHD／Markesteijn 對照。高光遮罩標示部分截斷、全通道截斷和局部估算。
- 新增彩色／黑白負片密度轉正、片基點取樣、曝光及密度對比。可複製、批次套用、還原或匯出。
- 加入本機模型中心、SHA‑256 校驗、續傳、匯入和回滾。Depth Anything V2 Small 有 FP32 和 Q4 版本。近景、遠景與亮度遮罩可用於局部調色。
- 去雜毛新增範圍、髮型保護、背景融合、顆粒及保護筆刷。AI 去污點依遮罩採用局部插值或 LaMa，較大區域額外融合原尺寸區塊。
- 人像新增可獨立調整的黑眼圈與眼袋修飾。取樣同側鄰近皮膚，限制修飾於眼下皮膚。
- 參考追色支援一至八張照片的權重和跨場景共通色統計。原有單張和 LUT 追色方式照常運作。
- 增加工作區塊進度、階段剩餘時間估計、預覽取消及重試。保留編輯目錄、快捷鍵和各格式輸出。

各模組仍待完成的功能與測試條件記錄於 `docs/FEATURE_STATUS.md` 和 `docs/KNOWN_ISSUES.md`。

## Build 20006 — RAW 白平衡相容性修正

- 修正 RawPy `user_wb` 型別錯誤：Kelvin 係數統一使用四個 Python float 的 list，Legacy 與 FP32 LibRaw 呼叫邊界均明確轉型。
- 保留 Build 20005 全部累積功能，包括 HIF、As Shot 與 RAW Kelvin。
- 30 項嚴格型別模擬呼叫與 5 項色溫係數檢查通過；未使用 macOS 實機或真實 RAW 驗證。

## Build 20007 — RAW 色溫即時預覽（不清空畫布）

- 色溫拖曳改用既有的背景快速預覽工作執行緒，以最多 520 像素長邊的暫存 RGB 進行 Bradford 色適應近似。
- 鬆開滑桿後才以原有 RAW 顯影演算法精確解碼並完整渲染預覽；完成後一次替換，不再走切換照片的清屏流程。
- 保留縮放、平移、編輯記錄、既有局部修飾與匯出演算法。過期工作不會覆蓋較新的設定；失敗時保留畫面並報錯。
- 非 RAW 色溫調整及其他顯影參數的切換沿用舊流程。負片轉正模式不使用 RGB 色適應近似。
- 拖曳時的近似色彩、解析度與鬆手後的精確顯影可能不同。尚未驗證 macOS 實機的幀率與實拍 RAW。

## Build 20008 — RAW 白平衡原圖／效果圖比較修正

- 原圖預覽以相機 As Shot 白平衡獨立建立及快取；色溫拖曳與精確顯影只更新效果圖。
- 重開已儲存 Kelvin 編輯的 RAW 時獨立解碼原圖；原尺寸比較同樣區分原圖及效果圖。
- 保留原圖快取、縮放與分割線位置；過期原尺寸渲染不可發布。
- 比較基準只重設 RAW Kelvin，其他顯影設定（例如顯影引擎或負片模式）沿用既有行為。
- 通過 14 項使用實際修改函式的模擬流程測試；尚未在 macOS 實機及真實 RAW 驗證。

## 2.0.0-beta.2 · Build 20010

**繁體中文**。在 App 切換三語。新增光影工作室多尺度輝光、LaMa FP32 選用權重、單張與批次匯出浮水印及線性光縮圖。沿用 Build 20009 的 RAW 白平衡、原圖緩衝區與記憶體防護。

**简体中文**。应用内支持三种语言。增加多尺度辉光、可选 LaMa FP32 权重、单张与批量水印及线性光缩小。保留 Build 20009 的 RAW 白平衡、原图缓冲区和内存防护修正。

**English.** Added live language selection, multi-scale bloom, optional LaMa FP32, export watermarks, and linear-light output reduction. Kept the Build 20009 white-balance, original buffer, and memory-handling changes.
