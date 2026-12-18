# Visual lighting controls · 2.3 development checkpoint

Base `b4abf23158211f372497d688ac3bdf03abd508ff`. This track adds editing controls to the existing Canvas. Integrate with StudioControls and the lighting engine from the shafts track, plus the desktop hook on the integration branch. The feature branch alone does not activate the new panel. `gizmo-strings23.json` records the added text for the shared translation catalog.

## Editing

In Lighting, add a lamp or open the shaft tab and apply a preset. The selected numbered pin is gold. **S** represents a legacy single light. Drag a pin to move the light, the circle to adjust its size, the square to change distance, and the arrow to aim non-point lamps. Directional light comes from infinity, so dragging its pin adjusts direction. A spot has an extra handle on the side of the cone. The shaft endpoint changes length and direction together. The fan edge sets spread, the smaller round control sets beam width and the square sets scattering density. Hover to read the control name. The guide checkbox hides the overlay for comparison.

Press Escape during a drag to cancel. A completed edit uses one history entry. Positions are in oriented photo coordinates. Off-frame sources remain reachable at the viewport edge. When pins coincide, use the light selector to choose one. At extreme zoom, clipped secondary handles can overlap a pin. Use the synchronized panel fields or zoom out in that case. The size ring is a compact indicator. Actual falloff depends on subject depth.

## Evidence

On the assembled development tree, run the following with Qt offscreen, replacing the scale factor with 1.5 and 2 for the high-DPI checks.

```sh
QT_QPA_PLATFORM=offscreen QT_SCALE_FACTOR=1 python -m unittest discover -s tests -p test_light_gizmo23.py -v
```

Linux x86-64, Python 3.12.16, PySide6 6.10.2 and ONNX Runtime 1.23.2 CPU. The desktop integration worktree and peer modules were overlaid in an isolated test directory. All four tests passed at each scale with the demo photo and local depth weights. Without the depth assets, three UI tests passed and the inference test was skipped. Geometry tests explicitly enable the editor for synchronous checks and make no claim of model output.

Coverage includes EXIF orientation 6, 100% zoom, pan, pointer and slider synchronization, off-frame movement, selection, before and split modes, legacy and directional lights, seven shaft presets, cancellation and history. The model-dependent case exercised a real live preview revision, reuse of depth across lamp edits, changed image pixels, exact Undo/Redo, equality of the 16-bit TIFF to the preview at the small test resolution, and persistence after closing and reopening the catalog. No model or photo is added by this track.

Native macOS and Windows device scaling, physical GPUs, monitor changes, crop transforms outside the existing displayed photo, large RAW performance, and final installer tests still need verification. To disable the controls in a development build, remove the desktop hook and its import. Existing rendering and saved edits use the lighting engine independently of the overlay.
