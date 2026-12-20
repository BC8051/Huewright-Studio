# Raw results for docs/studio/KNOWN-ISSUES-2.4.1.md

Linux x86-64, 2 vCPU, 7 GB, CPython 3.12, offscreen Qt, branch `fix/2.4.1-known-issues`.

- `audit_coco.json`: every slider of the window on COCO 872 (first pass). Portrait V2 rows are 0 here because
  BiRefNet Lite was not yet staged (Portrait V2 then reports "download models" and does nothing).
- `audit_xt5.json`: develop sliders (index 158–244) on the 40 MP X-T5 RAF, preview 1560 px.
- `people_base.json` / `people_after.json`: AI Person recall on pasted people, 2.4.0 vs this branch.
- `parser_compare_v1.json`: SegFormer-B2 vs MediaPipe parser agreement, 8 photos.
  `parser_compare_v2_three.json`: the same for 3 portraits after the arm/knee rules were added.
- The Portrait V2 per-slider latencies quoted in the record (10–11 s before, 0.16–0.26 s after) come from
  `benchmarks/known241_slider_audit.py ... --first 113 --last 126` on `tone_relay/assets/demo_source.jpg`
  (console output, not kept as a file).
