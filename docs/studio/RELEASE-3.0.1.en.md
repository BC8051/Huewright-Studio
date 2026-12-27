# Huewright Studio 3.0.1 · Build 30001

[繁體中文](RELEASE-3.0.1.md) · [简体中文](RELEASE-3.0.1.zh-CN.md) · **English**

This version fixes RAW files only: the colors of new cameras, black borders, and files wrongly called damaged. Features and controls are the same as in 3.0.0. The new interface and features of 3.0, with a tutorial, are in the [3.0.0 release notes](https://github.com/BC8051/Huewright-Studio/blob/v3.0.0/docs/studio/RELEASE-3.0.0.en.md).

> **Upgrading from 2.4.0 or earlier**: the default look of RAW photos, some shortcuts and exporting have changed. Please read [what changed in 3.0.0](https://github.com/BC8051/Huewright-Studio/blob/v3.0.0/docs/studio/RELEASE-3.0.0.en.md#changed) first.
>
> **Upgrading from 3.0.0**: photos from the cameras below will have different colors than in 3.0.0. The colors of cameras that were right (the X-T5, 70D and a7R V, for example) do not change at all. Photos that had white dots in the sky also change a little in brightness, whichever camera took them.

## Fixed

- **Wrong colors from new cameras.** The X-E5, GFX100RF, X-T30 III, Nikon Z50 II and Z5 II, OM-3, Panasonic S1R II and S1 IIE, Sony A7 V and RX1R III now use their own colors. They were off, and nothing said so.
- **Magenta pictures from the Canon R6 Mark III and PowerShot V1.** Their black level was read wrongly.
- **Black (or green) borders at the right and the bottom** of lossless files from the A7 V, A1 II and RX1R III, and of files from the X-T30 III and X-M5.
- **Sony Compressed and Compressed HQ, and Nikon High Efficiency (HE and HE★) did not open.** 3.0.0 called them incomplete or damaged. They open and can be edited now. Tried with files from the A7 V, Z8, Z9, Z f, Z6 III, Z5 II and Z50 II. Opening one takes about half a second longer than a lossless file.
- **RAW files from the Panasonic S1, S1H, S1R, S5, G9, LX3, FZ28 and FX150 and the Leica D-LUX 4 did not open.** 3.0.0 called them incomplete or damaged. The files were fine, and they open now.
- **Canon CR3 files taken with HDR PQ on did not open.** Their built-in preview is HEVC, not JPEG. They open now.
- **Fine white dots in the sky.** With the default Legacy engine and the Standard look, some photos showed fine white dots in a large, even sky or on a plain wall. Huewright now checks each photo and corrects only those where the dots can be seen. Their brightness also comes closer to the camera's JPEG.

## Changed

- **Cameras Huewright does not know** use the average colors of the maker's other cameras, and Edit › Detail says so. Until now their photos were shown with wrong colors.
- **Newer colors** for the R50 V, S1 II, A1 II, OM-5 II, OM-1 II and Panasonic FZ80 / FZ82 / FZ83 / FZ85. The difference is small and invisible in most photos.
- **RAW files that cannot be unpacked** show the camera's JPEG and the reason. They are no longer always called damaged.

## Your earlier edits

- Where a border is gone, masks, brush strokes, repairs, lights and the crop are moved to the new frame. They stay on the same things in the photo.
- A custom color temperature is converted to the new number. The photo looks almost exactly as warm as before; extreme values such as 2500 K may differ a little.
- If you ran Color Match on a photo with wrong colors, analyze it again.

## Known limitations

- Sony Compressed and Nikon HE were tried only with the cameras listed above. Such files from other cameras may not open. Native F cannot unpack these two; use FP32 or Legacy.
- If a file cannot be unpacked, convert it to DNG with Adobe DNG Converter first (we have not tested this), or set the camera to lossless compression.
- Textured surfaces such as wallpaper or concrete can still show small white patches; FP32 renders them more smoothly. Very noisy skies can also keep some dots.
- Canon HDR PQ files have no JPEG preview to match. They can look dark with Legacy; raise Exposure or use FP32.

## Cameras we could not check with a real photo

- X-T6, Canon C50, Nikon ZR, Sony A7R VI and RX10 V, OM System PEN, Panasonic L10 / ZS300, Hasselblad X2D II. They use their published colors, but we had no files from them. Edit › Detail says so.

## Installing and going back
1. Close the earlier version. Back up the photo catalog and your XMP files.
2. Unzip into a **new folder** and open `Huewright.app` or `Huewright.exe`. Your earlier edits are used automatically.
3. If you go back to 3.0.0, masks on A7 V, A1 II, RX1R III, X-T30 III and X-M5 photos edited in 3.0.1 will be out of place. Restore the backup from step 1.
