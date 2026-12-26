# Studio preview installation and rollback

[繁體中文](INSTALL.zh-TW.md) · [简体中文](INSTALL.zh-CN.md) · **English**

## Huewright Studio 3.0.0 · Build 30000 (formerly ToneRelay)

Download the ZIP for your computer from [Releases](https://github.com/BC8051/Huewright-Studio/releases/latest): `Huewright_3.0.0_Mac_AppleSilicon.zip`, `Huewright_3.0.0_Mac_Intel.zip` or `Huewright_3.0.0_Windows_x64.zip`. Quit the old version and back up your catalog, settings, presets, XMP files and models. Extract the ZIP to a new folder and open `Huewright.app` or `Huewright.exe`. Leave the old `ToneRelay.app` or folder in place. Both use the same edit catalog and settings, so run one at a time.

The Mac app has an ad-hoc signature and is not notarized by Apple. If macOS blocks the first launch, open System Settings › Privacy & Security and click Open Anyway. Versions from before the rename are not notified of this update. To roll back, quit 3.0, open the old version and restore the backup. See the [3.0.0 release notes](RELEASE-3.0.0.en.md) for what is new, fixed and changed. The sections below keep the file names of their releases.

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
