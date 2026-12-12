# Proposed backlog (not implemented)

- TR-000: baseline, source provenance, macOS/Windows crash reproduction and release route. Dependency for later work.
- TR-010: RAW pipeline contracts and regression fixtures; compare X-Trans FP32 preview detail against LibRaw reference while preserving fallback.
- TR-020: color pipeline and calibrated test plan for X-T5 / a7R V / 70D; explicit scene-linear space and precision, profile/LUT/export contracts.
- TR-030: AI model registry with pinned version, checksum, license, CPU fallback and optional resumable downloads; add one model at a time.
- TR-040: platform GPU capability and parity benchmarks: Apple Silicon Metal/Core ML, Windows RTX 3080 CUDA or appropriate supported provider, CPU baseline.
- TR-050: native UI workflow, large RAW responsiveness, cancellation, session recovery, catalog safety and batch exports.
- TR-060: reproducible build matrix, distribution checksums, stable/beta tags, clean installation/rollback, signed releases where applicable.

Each milestone becomes separate small tasks. Dependencies and priority can change after source audit. Do not rewrite core and GUI simultaneously without stable interfaces.
