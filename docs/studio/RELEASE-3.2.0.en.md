# Huewright Studio 3.2.0 · Build 32000

[繁體中文](RELEASE-3.2.0.md) · [简体中文](RELEASE-3.2.0.zh-CN.md) · **English**

This version adds photo management (virtual copies, albums, snapshots, filters, two photos side by side, importing from a memory card, client selection), exporting several versions at once with layouts for social media, and retouching one person of several, character colors, eye makeup, sky replacement and scene effects. It also fixes more than ten problems of 3.1.0.

Tutorial with pictures: [README](https://github.com/BC8051/Huewright-Studio/blob/v3.2.0/README.en.md#tutorial).

> **Before you upgrade**
>
> - **Photos you edited before export to the same files.** Every new feature does nothing until you turn it on.
> - **The preview in the window differs from 3.1.0 in two cases**: photos that use AI denoise together with an AI mask, and photos with Creative Rays. In 3.1.0 their preview did not match the export; now the preview shows what is exported. The exported files are the same as before.
> - **Unedited RAW files from an OM-3 with the 17mm F1.2 get their distortion corrected**, so they look different than in 3.1.0.
> - **Virtual copies, snapshots, albums and the rules for newly opened photos are kept in this computer's catalog only.** They are not written to the `.xmp` beside the photo and do not travel to another computer.
> - **3.1.0 and 3.0.1 can open folders that 3.2 has used**, but they do not show these. If you go on editing a photo in the older version, the settings only 3.2 has are lost for that photo (the older version tells you first).
> - **Upgrading from 3.0 or earlier**: please read ["Before you upgrade" for 3.1.0](https://github.com/BC8051/Huewright-Studio/blob/v3.1.0/docs/studio/RELEASE-3.1.0.en.md) first.

## New

### Photo management
- **Virtual copies** (Photo › Create Virtual Copy, **Shift+M**): several versions of one photo, each with its own edits, stars and name, without a second file.
- **Albums** (on the left, **Ctrl+N**): photos from different folders in one list. No file is moved. A photo whose file is gone is marked "Not found".
- **Steps and snapshots** ("Steps" on the left): click any step to go back to it. A snapshot you name is kept, also after you close the program.
- **Filter and sort** (under the grid): by capture time, ISO, focal length, camera, lens and rating.
- **Similar photos**: a burst is gathered into one group that you can fold. "Mark Eyes That May Be Shut" is off by default.
- **Rules for newly opened photos** (Photo › Rules for Newly Opened Photos…): for example "ISO 3200 and above: AI denoise 40". They apply only to photos without edits and without settings of their own. There are no rules until you make one.
- **Edits follow renamed photos**: after photos of a burst are renamed, exchange names or move to another folder, each keeps its own edits.

### Culling
- **Side by Side** (**Alt+C**): two or more selected photos next to each other, zoomed and moved together. Each can be shown at its own eyes, and you can rate them right there.
- **Capture data**: under the histogram you see ISO, focal length, aperture and shutter speed, and below them camera, lens and exposure compensation. Canon CR3 files are read too.
- **Even Out Faces When Pasting** (in the Copy Settings window): when you paste to a whole set, exposure and temperature are adjusted a little for each photo by the brightness and skin tone of its main face. The ordinary sliders are changed, so you can see and change the result, and one undo takes it all back.

### Importing and delivering
- **Import from Memory Card** (File › Import from Memory Card…): copies, renames by a rule, can make a second copy elsewhere, and reads every file back to compare it. An import that was interrupted can go on. Nothing on the card is deleted or written; videos are not copied, only counted.
- **Client Selection** (File › Client Selection…): makes a web page that opens offline, with a number printed on each photo. Your client ticks photos and sends you the numbers; "Paste Client Selection…" marks those photos as picks. Nothing is uploaded anywhere.
- **Several versions in one export**: save format, long edge, sharpening, watermark, folder and file name as a named set, tick a few and export them all with one click. Each photo is worked out once.
- **Layouts for social media**: a border in white or a color of your choice, padding to 4:5, 1:1 or 9:16, collages of 2 to 9 photos, and before/after pictures, all with a live preview. They are added on export only and do not change the photo's edits.
- **Edit in Photoshop…**: writes a 16-bit TIFF with the current edits and opens it. When you save, the result appears beside the original photo. If Photoshop is not found you can choose another program.
- **Color Space**: export in Display P3 or Adobe RGB, with the profile embedded. There is also "Smooth gradients", off by default.

### Portrait
- **One person of several**: click a person in the photo, and skin, features, makeup, face shape, body and Color Match for parts apply to that person only. The person is remembered by the place in the photo. Faces are not recognized.
- **Character Colors**: save the colors of hair, skin and clothes from a finished photo under a name, and apply them to another photo or a whole batch with one click. A template holds colors only, no photo, and can be exported for others.
- **Eye Makeup**: eye shadow, eyeliner, lashes and iris color, for one eye or both, and for one person only if you wish.
- **Face Form**: one slider that changes light and shade only, not the shape of the face.

### The picture
- **Replace Sky**: use a sky photo of your own. Color temperature and brightness of the whole picture follow it, and the amount can be set. A gap that was missed can be added with a click. No sky pictures come with the program.
- **Scene Effects**: petals, snow, sparks and rain, all drawn by the program. Set amount, size, direction, blur and color. They are placed in front of and behind things by depth, and keep off faces by default. The same photo gives the same result every time.
- **Blue, Orange and Green Mist Style** (Optics › Optical Diffusion): imitations of blue, orange and green soft filters. Blue softens strongly and gives shadows a little blue; orange tints the whole photo warm orange and keeps blacks solid; green tints it pale green. Strength 50 is about one filter, 100 about two stacked. Color Ring adds a ring of colored light around a single strong light such as the sun and is off by default. They are modeled on measurements of published comparison photos, not on data from a filter maker, and are not promised to be identical.

### Lenses and cameras
- **Lens corrections**: new for Olympus / OM System and Canon, with your own `.lcp` files, with the Lensfun database (1,480 lenses), and with manual distortion and manual vignetting.
- **Fujifilm camera settings**: click the camera line of a Fujifilm photo to see the film simulation, grain, white balance shift and other settings it was taken with.
- **Use the Colors of the Camera JPEG**: adjusts the colors toward the camera's own JPEG inside the RAF. It is applied only when you click, and can be undone. It is not Fujifilm's own color.
- **Trackpad gestures**: pinch to zoom, slide with two fingers to move the photo. The mouse wheel works as before.

## Improved

- **Color Match for parts**: when the window comes to rest it is worked out once more in the background, so edges are closer to the export.
- When a lens correction changes, masks, repairs, lights and the crop move with the picture, in the same undo step.
- Pressing **B** with several masks no longer pauses.

## Fixed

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

## Known limitations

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

## Installing and going back
1. Close the old version and back up your catalog and the XMP files beside your photos.
2. Unzip into a **new folder** and open `Huewright.app` or `Huewright.exe`. Your edits are used as they are.
3. If you go back to 3.1.0 your edits are still there, but the new features of 3.2 do nothing, and photos that used them look different. Virtual copies, snapshots, albums and rules are not shown by the older version and are there again when you return to 3.2.
