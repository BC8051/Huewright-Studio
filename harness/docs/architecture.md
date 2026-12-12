# Proposed module boundaries

This is a target map, NOT a claim about the current directory tree. Inspect the actual source before changing layout. Prefer adapters and gradual migration to a rewrite.

- RAW ingest / decode: metadata, LibRaw/rawpy adapter, camera and CFA identification, black/white levels, corruption and fallback.
- Image core: typed buffers, scene-linear precision and explicit color-space metadata; demosaic, highlight reconstruction, tone and export pipeline.
- Color science: camera profiles, white balance, working/output spaces, LUT interpolation, ICC/DNG metadata and reference fixtures.
- AI inference: model registry, task adapters, masks, deterministic settings, cancellation, provider capability, memory and CPU fallback.
- Platform compute: capability probing and CPU/Metal/Core ML/CUDA/DirectML adapters where supported; never claim availability from installed library names alone.
- App/UI: preview scheduling, editor state, undo/redo, import/export, catalog, preferences, recovery and accessibility. No platform-specific code in the core unless justified.
- QA/release: unit, image regression, native smoke, crash reports, benchmarks and signed/verified release manifests.

Agree stable interfaces and test boundaries before parallel work. Proposed contracts: RawDecodeResult, ImageBuffer (dtype, shape, color space), RenderRequest, RenderResult, ModelManifest, ComputeCapabilities. Names are illustrative, not an instruction to rename existing symbols. Preserve public interfaces or implement explicit compatibility and migration.
