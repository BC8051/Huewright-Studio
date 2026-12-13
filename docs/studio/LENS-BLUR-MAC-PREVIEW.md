# ToneRelay 2.3.1 Build 20301 · Lens Blur Preview

Apple Silicon only. Extract into a separate folder and start its ToneRelay.app;
do not replace an installed application. This is a complete offline test build,
not the 2.3.1 release draft. The window and About say **Lens Blur Preview**.
Packaged models do not require a separate download.

Normal launch saves the catalog, preferences and user models under
`~/Library/Application Support/ToneRelay-Lens-Blur-Preview`. Crash logs go to
`~/Library/Logs/ToneRelay-Lens-Blur-Preview`. No production catalog migration,
no automatic update checks. Open a copy of a RAW and export to a test folder.
Record **BUILD_INFO.json**, the ZIP SHA-256, macOS version and observed behavior.
The app is ad-hoc signed for verification, not Developer ID signed/notarized.

## Handoff
The base is studio/2.3.1 at efdd39fc, with the existing 13 Lens Blur commits
through 411ae27c. Review PR 13 and the existing Lens Blur handoff for earlier
tests. This branch packages only an Actions artifact; it never uploads to the
draft or changes Release metadata. Treat hosted Qt tests as runner evidence.
Unfinished: same-image Lightroom Classic quality comparison, physical Apple M4
and RTX 3080 acceptance, and formal distribution signing. Do not merge before
Billy validates the workflow and image quality.
