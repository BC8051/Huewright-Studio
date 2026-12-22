# RAW export speed (Studio 2.5)

Record: [docs/studio/RAW-EXPORT-SPEED-2.5.md](../../docs/studio/RAW-EXPORT-SPEED-2.5.md).

- `stages.py PHOTO.RAF --threads 1 2 --passes 3 1 [--batch 4 --workers 1 2] [--json out.json]`: the product's
  `export_photo` (JPEG, no edits) with its stages timed; `--batch` exports copies through `process_batch`.
- `passes_compare.py FOLDER OUT`: three-pass against one-pass develop of every RAF in a folder: times, differences,
  and 200 % crops of the places that differ most. Keep `OUT` out of Git when the photos are private.
- `libraw_stages.cpp`: LibRaw's own stages from its progress callbacks (build line in the file).
- `results-linux-2vcpu-patched.json`: `stages.py` on the public X-T5 sample (`scripts/fetch_raw_qa.py`), Linux
  x86-64, 2 vCPU, RawPy 0.28.0 built from source with the wavefront patch. One run per row on a shared VM: read the
  proportions, not the last digit.

To measure with the patched LibRaw on Linux, build the wheel as `HANDOFF.md` describes for
`feature/xtrans-parallel-2.5` and put it first on `PYTHONPATH`.
