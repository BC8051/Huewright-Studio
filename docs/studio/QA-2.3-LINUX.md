# 2.3 Linux integration acceptance

The integrated Build 20300 editor ran on Linux x86-64 with Qt offscreen and the SHA-256-verified 14 bundled model variants. The same tested application source is on the Studio integration branch. See the separately generated native receipts for actual Mac and Windows packages.

- The unit suite ran 113 tests, with zero failures or skips when the weights were available. A clean-checkout test with only the pinned subject fixture also exercised the editor and grouped-reference regression.
- The source-level package verification procedure processed real 10-bit HIF and 12-bit HEIF files. X-T5, a7R V and 70D ran the FP32 decoder and exported full-size 16-bit ICC TIFFs. SHA-256 of each original matched after export.
- The packaged workflow ran locally against source and pinned weights. Three languages, tool search, panel sizes, real depth inference, dragging, persisted settings, undo/redo, exact same-size TIFF, model switching/rollback, offline update simulation and confirm-first two-person removal passed. MODNet was verified separately through offline install and background-tool inference.
- The short acceptance run passed 17/17 requested checks. It loaded 500 synthesized JPEG catalog entries, switched photos 2,390 times and executed 239 edit/undo/redo cycles in 180.05 seconds. It canceled the three-RAW batch after the first successful export. Peak process RSS was 3.36 GB decimal after full-size RAW operations and the stress loop. This is Linux CPU evidence. The 100 distinct RAW and 120-minute targets remain open.
- Full 40 MP and 61 MP ROI restoration, structure limitations, learned matte trials and pilot person recall are documented separately.

[Short acceptance measurements](../../benchmarks/results/device-validation23-linux.json)
