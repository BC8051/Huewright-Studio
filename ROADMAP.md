# Huewright Studio roadmap

Run the GitHub test matrix for every integration branch. Keep native results, artifacts, exact model versions and known reproduction gaps in the release record.

1. Preserve Build 20009, verify original/edited RAW buffers, set up reproducible builds and add actual export and UI improvements.
2. Extend Light Studio from multiscale bloom to halation, diffusion, volumetric rays, flare and mask-aware optical effects. Evaluate on repeatable crops.
3. Qualify larger alpha matte, restoration and segmentation models. Pin training/weight provenance, architecture, provider and usable RAM/VRAM budgets.
4. Improve camera profiles and RAW denoise/demosaic with Sony a7R V, Fujifilm X-T5 and Canon 70D. Audit visible hue, detail and highlight clipping.
5. Develop geometry-based relight, layer editing, optical calibration, film simulation and catalog features on top of the resulting process boundaries.
6. Release native installers and updates after platform/driver and rollback gates. Track tethering, SDK and format compatibility by actual device tests.

See [completion and blockers](DEVELOPMENT_STATUS.md) and [engineering harness](harness/README.md).
