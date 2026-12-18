# Build 20200 engineering record

Development starts from the exact v2.1 tree at commit 27e3073d276f197d27872d58af31ea7785e6a54b. The released desktop archives and SHA-256 receipts were checked against the GitHub release records. At review, studio/2.1 was three commits ahead of studio/phase-1. The 2.1 source had five commits absent from main, while main had one README-only commit linking the original 1.8.1 source. Those links are carried into the release-candidate PR. Earlier commits, tags and downloads remain available.

| Workstream | Integrated scope and reproducible evidence | Next validation or engineering scope |
| --- | --- | --- |
| RAW | Native-grid X-Trans preview, edge-adaptive sampling, CFA validation and partial-highlight guards. The RAW research database and RAW benchmark cover actual cameras and decoder fallbacks. | ColorChecker calibration, per-ISO sensor coefficients, AI demosaic/denoise and full HDR, additional format depth and varied exposures. |
| Color | Robust multi-reference consensus, bounded monotonic tones and protection against unsupported color transfer. [Evidence](COLOR-2.2.md) | Camera DCP/ICC calibration, semantic correspondence, measured gamut and HDR profiles. |
| Lighting | Four editable lights, five approximate types, scene scopes, subject-occluded light shafts and three optical diffusion styles. [Evidence](LIGHTING-2.2.md) | Scene geometry for more material and shadow detail, lens/anamorphic flare, bokeh and generative relight. |
| AI and masking | BiRefNet Lite, four profiles, actual provider reporting, fallback and combinations with AI mattes. [Evidence](AI-2.2.md) | SAM prompting, alpha matting, multi-person/region work and additional model qualification. |
| Portrait | Separate guided local Dodge and Burn based on the existing model-driven skin masks, with a luminance adjustment that preserves fine texture. | Real varied cosplay and bright wigs, side poses, garment constraints, reflections and multi-person edits. |
| Catalog | Local ratings, tag and filter persistence independent of source files and grade copy/paste. | Virtual copies, snapshots, lens database, AI culling, HDR, panorama and stacking. |
| Export | Linear-light sharpening modes, encoding options, safe metadata and precise TIFF validation. [Evidence](EXPORT-2.2.md) | More output profiles and physical paper/device proofing. |
| GPU and QA | Offline hardware reports, actual ORT node provider tracing, CPU fallback and cancellation/stress tooling. [Guide](VALIDATION-2.2.md) | Physical M4, RTX 3080 and full GPU pressure tests. |
| Release | Native archive build, re-extraction, same-commit source regression matrix and GitHub digest verification. | Developer ID notarization and full desktop-device acceptance. Release state must remain prerelease while physical evidence is pending. |

Full-frame checks use verified CC0 sensor fixtures from [raw.pixls.us](https://raw.pixls.us/). Controlled color comparisons are tests of the algorithm on known changes. Sensor calibration and agreement with commercial editors require their own measurements. The hosted native logs, raw benchmark records, and release checksum file identify the exact build and platform. Source tests and final packaged tests are tracked separately.

The one-click device tools create isolated profiles and report executed hardware. The Linux rehearsal of the final editor loaded a 500-image synthetic catalog, exercised continuous edit, undo and redo for three minutes, and cancelled a three-RAW batch after one valid output. The two-hour workflow, 100 distinct RAW batch and broad real portrait set remain pending. Synthetic catalog stress validates the UI queue and storage behavior for that dataset. User photos and reports stay on the device unless the user shares them.

`pip-audit` identified CVE-2026-28231 in the Pillow-HEIF 1.2.0 seed. The current packaging step removes that distribution, including its recorded native libraries, and restores a hash-locked 1.9.0 wheel for the target ABI. A second `pip-audit` query found no advisories against the independently locked Python package versions for the three targets. This check covers Python package advisories. The final-ZIP smoke checks an upstream 10-bit camera HIF and 12-bit HEIF fixture through the editor's actual 16-bit import path. [Security advisory](https://github.com/advisories/GHSA-5gjj-6r7v-ph3x)

## Build and rollback

Use the release-candidate workflow or restore the pinned v1.8.1 desktop runtimes, SHA-verified shared assets, and model weights with the build scripts. Extract the full archive before launching. For a rollback, close 2.2 and reopen the separately saved v2.1 application. Restore a pre-upgrade catalog copy to return to the exact earlier edit state. See the installation guides.

The Intel runner reproduced the older LibRaw 0.21.4 decoder's invalid CFA index on the pinned X-T5 RAF. In a Linux comparison using the same decoder, the Sony a7R V visible frame also differed from the current decoder. For Intel builds run `python scripts/build_intel_rawpy.py seeds` before `build_desktop.py`. This compiles the pinned RawPy 0.28.0 source and bundled LibRaw 0.22.2 on native macOS with Xcode Command Line Tools. JPEG, Little CMS and Jasper source archives have exact SHA-256 pins. The packaged smoke continues to require actual FP32 and the expected full dimensions for all three RAWs.
