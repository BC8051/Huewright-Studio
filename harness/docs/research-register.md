# RAW and AI research register

Migrate the existing 2026-12-11 RAW research survey into versioned records, not a single giant prompt. Use separate entries per decoder, sensor, method or model. Papers, implementation, model weights and test evidence are distinct.

For each candidate:
- ID / name / purpose / paper DOI or URL / publication date
- Upstream source URL and pinned commit/release, weight digest if applicable
- License for code, weights, data, redistribution and commercial use (record separately; unknown means blocked for distribution)
- Input/output: RAW packing vs CFA sampling vs ISP; precision, range, color space, dimensions, hardware/providers
- Integration surface and fallback; expected costs and failure cases
- Reproducible benchmark and fixtures, baseline comparison, measured output, qualitative review
- Status: SURVEYED / REPRODUCED / EXPERIMENTAL / INTEGRATED / VERIFIED / REJECTED
- Owner, open issues and last review date

Initial research tracks (proposed): multi-brand RAW containers, Bayer/X-Trans/special CFA, camera calibration, FP32/HDR, AI denoise, inpainting, matting, portrait retouch, optional GPU execution. A research candidate is not proof of implemented functionality.
