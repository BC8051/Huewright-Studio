# Installing, upgrading and going back

[繁體中文](INSTALL.zh-TW.md) · [简体中文](INSTALL.zh-CN.md) · **English**

## Huewright Studio 3.2.0 · Build 32000 (formerly ToneRelay)

What is new and changed: [3.2.0 release notes](RELEASE-3.2.0.en.md); for 3.1: [3.1.0 release notes](RELEASE-3.1.0.en.md). The new interface and features of 3.0, with a tutorial: [3.0.0 release notes](RELEASE-3.0.0.en.md).

### Download and open

Download the ZIP for your computer from [Releases](https://github.com/BC8051/Huewright-Studio/releases/latest). Each ZIP is the complete program and works offline once extracted.

| Computer | File | How to open |
| --- | --- | --- |
| Mac with Apple silicon (M series, macOS 13 or later) | `Huewright_3.2.0_Mac_AppleSilicon.zip` | Extract, then open `Huewright.app` |
| Mac with Intel (macOS 14 or later) | `Huewright_3.2.0_Mac_Intel.zip` | Extract, then open `Huewright.app` |
| Windows 10/11 (64-bit) | `Huewright_3.2.0_Windows_x64.zip` | Extract the whole folder, then open `Huewright.exe` |

- **macOS blocks the first launch**: the Mac app has an ad-hoc signature and is not notarized by Apple. Open System Settings › Privacy & Security, check that the app is Huewright, and click Open Anyway.
- **Windows blocks the first launch**: the Windows app is not code-signed. If "Windows protected your PC" appears, click More info and then Run anyway.

### Upgrading from 3.0 or 3.1

1. Quit Huewright. Back up its folder (see the table below) and the XMP files beside your photos.
2. Extract the ZIP to a new folder and open the new version. 3.0, 3.1 and 3.2 use the same folder, so your edits are there.
3. Version 3.1 saves edits, ratings, flags and tags in an `.xmp` beside each photo. Photos you edited before get theirs when you open their folder. The original photos are never changed. To turn this off, open Preferences (Ctrl+,) and clear "Save the settings beside each photo while editing (XMP)".

### Upgrading from 2.4.0 or earlier

1. Quit the old version. Back up its folder (see the table below) and the XMP files beside your photos.
2. Extract the ZIP to a new folder. Do not overwrite the old `ToneRelay.app` or folder.
3. Open Huewright. At the first start it copies the edits, settings, presets and models of the old version to its own folder; the old folder stays as it is. If they cannot be copied because the disk is full, it uses the old folder this time and tries again at the next start.
4. From then on, use the new version only. The copy is made once: edits made in the old version do not appear in the new one.

Versions from before the rename are not notified of this update. Download it manually.

### Where the data is

| Computer | Folder of 3.0, 3.1 and 3.2 | Folder of 2.4 and earlier |
| --- | --- | --- |
| Mac | `~/Library/Application Support/Huewright/Data` | `~/Library/Application Support/ToneRelay/拾色 RAW · ToneRelay` |
| Windows | `%LOCALAPPDATA%\Huewright\Data` | `%LOCALAPPDATA%\ToneRelay\拾色 RAW · ToneRelay` |

- `photo-edits.sqlite3`: the edit catalog, that is the edits, rating, flag and tag of every photo.
- `catalog-backups`: the daily backups of the edit catalog. The five newest are kept, with the date in their names.
- `xmp-history.sqlite3`: the earlier XMP versions.
- `models`: downloaded models.

Your original photos are not in this folder, and the app never rewrites them.

### Restoring the edit catalog from a backup

If the catalog is damaged, the app uses the backups by itself. To go back to a certain day by hand:

1. Quit Huewright.
2. Move `photo-edits.sqlite3` out of the `Data` folder, together with any file whose name begins with it (such as `photo-edits.sqlite3-journal`).
3. Copy that day's file from `catalog-backups` to `Data` and rename it `photo-edits.sqlite3`.
4. Open Huewright. Edits made after that day are not in it.

### Going back to the old version

- **Back to 3.1**: quit 3.2 and open 3.1. Your edits are still there, but the new features of 3.2 have no effect. Virtual copies, snapshots, albums and rules are not shown by 3.1 and are there again when you return to 3.2. If you go on editing a photo in 3.1, the settings only 3.2 has are lost for that photo.
- **Back to 3.0**: quit 3.1 and open 3.0. Your edits are still there, but the new features of 3.1 have no effect, so photos that use them will look different. You can leave the `.xmp` files where they are.
- **Back to 2.4 or earlier**: quit the new version and open the old one. Your edits from before the upgrade are still in its own folder. Restore XMP files that the new version has rewritten from your backup. The data of the new version stays in its own folder and can be used again later.

The sections below are the instructions of earlier versions. Their file names and steps apply to those versions only.

## ToneRelay Studio 2.3.1 · Build 20301

Choose the complete ZIP for your system in the [2.3.1 release notes](RELEASE-2.3.1.md). Users of 2.3 must download this version manually. Quit 2.3 and back up your catalog, settings, presets, XMP sidecars and models. Extract to a new directory and open ToneRelay.app or ToneRelay.exe from it. Roll back with the 2.3 installation and the pre-upgrade backup.

## ToneRelay Studio 2.3 RC 1 · Build 20300

Choose the ZIP for your platform on the [2.3 release page](https://github.com/BC8051/Huewright-Studio/releases/tag/v2.3.0-rc.1). Extract it to a new directory and open ToneRelay.app or ToneRelay.exe from the extracted package. Mac builds use ad-hoc signing and await notarization. Close the old app and back up the catalog, sidecars and models before upgrading. To roll back, open the older app with your pre-upgrade backups. Edit new repair regions in 2.3.

Use Help → Update Center to pause automatic checks or go offline. [Release notes](RELEASE-2.3.md) · [Acceptance status and limitations](STATUS-2.3.md)

## ToneRelay Studio 2.2 RC 1 · Build 20200

Download the full Apple Silicon, Intel Mac or Windows x64 ZIP from [GitHub Releases](https://github.com/BC8051/Huewright-Studio/releases/tag/v2.2.0-rc.1). Extract the entire ZIP, then launch ToneRelay.app on Mac or ToneRelay.exe on Windows. The application and 14 supported model variants work offline. The Mac packages carry ad-hoc signatures.

Close 2.1 and back up the local catalog, settings and custom models before upgrading. Keep a copy of the 2.1 application. To roll back, close 2.2, restore the pre-upgrade catalog backup and open 2.1. Resaving newer edits in the previous version drops fields that version does not support.

Open Light Studio for multiple lights, volumetric light and optical diffusion. See the [model guide](MODELS.en.md) and [device validation guide](VALIDATION-2.2.md).


## Build 20010

- **Mac Apple Silicon.** Fully extract the cumulative ZIP and open `Install_ToneRelay_All.command`. Select the folder containing a compatible `ToneRelay.app` or the original 1.8.1 Apple Silicon ZIP. The updater creates an app in Downloads. This preview is ad-hoc signed and pending notarization.
- **Windows x64.** Fully extract the cumulative ZIP and run `Install_ToneRelay_All.cmd`. Select the original extracted folder containing `ToneRelay.exe`, `runtime`, and `resources`, then open the new Build 20010 copy.
- The legacy Intel Mac channel remains available. See the development branch test report for package checks and outstanding native and GPU validation.

Use the Language menu to switch among Traditional Chinese, Simplified Chinese, and English. In single or batch export, set the long-edge limit or enable a text or graphic watermark. Size, opacity, inset, and position are adjustable for JPEG, PNG, TIFF, WebP, and PSD. DNG keeps the separate full-resolution output.

Use Compute → Local AI Model Center to install LaMa FP32 on demand. It runs offline after installation, and you can switch back to the bundled LaMa. Light Studio offers multi-scale bloom with a soft-knee control.

## Rollback

Back up the local edit database and settings before updating, and retain the previous app. Close Build 20010 and open Build 20009 to roll back the application. Both versions share the local edit database. Saving from an older build can remove newer fields. Close both versions before restoring the pre-upgrade backup.
