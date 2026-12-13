# ToneRelay Studio 2.3.1 engineering record

| Item | Verified reference |
| --- | --- |
| Upgrade and rollback baseline | `v2.3.0-rc.1` (Build 20300), `3207ad4fba3358561beeba64c0365b20d090f32f` |
| 2.3 handoff and integration base | `studio/2.3`, `ef2d57fca4a7f65989dd3b456c698191d7b1ae69` |
| New integration branch | `studio/2.3.1` |
| Release identity | `v2.3.1`, Build 20301 |

The integration base adds checkpoint records to the published 2.3 source. Build 20009 remains the historical source anchor in [BASELINE.json](../../BASELINE.json). The Build 20200 baseline remains the [verified v2.1 tree](DEVELOPMENT-2.2.md).

The private lighting reference supplied for 2.3.1 defines four visual checks. Forest shafts should be irregular and interrupted by trees. Interior window light should start at the window and recede into the room. Backlit portraits need a thin veil with face and hair detail. Cinematic volume needs distinct shafts and a gradual falloff. The base effect works without model downloads or inference. Optional cached depth and masks can refine occlusion. Use public, licensed photos for published comparisons.

| Track | Scope and acceptance |
| --- | --- |
| Procedural light | Verify model-free operation, normalized canvas coordinates, preview and export consistency, legacy replay, licensed real-photo comparisons and 40/61 MP resource measurements. |
| Spot and object repair | Reproduce a failure through the editor, preserve the selection on failure, validate the real ONNX contract, test retry, undo, reopened edits and precise output boundaries. |
| Updates | Support the compact four-package release and existing manifest-based cache. Validate version/build, channels, platform, API metadata, retry and offline mode. 2.3 users upgrade manually once. |
| Packaging | Three complete native ZIPs and a pinned rebuildable source ZIP. Download each final ZIP from the draft for native testing. Keep checksums, provenance, licensing and permanent test conclusions in Git. |

## Release criteria

- Run the scoped tests as each track lands. Run all source and GUI regressions at the packaged SHA. Keep failed and skipped checks in the record.
- Test the final downloaded archives on Apple Silicon, Intel Mac and Windows x64. Cover a fresh profile and an actual Build 20300 profile, signed launch where applicable, licensed model availability, RAW and HEIF input, lighting, removal, export and clean shutdown.
- Record real M4 and RTX 3080 acceptance, including the hardware and backend, exact archive hashes and known limitations. Hosted runner results alone cannot close this gate. Record signing identity and notarization state.
- Preserve the existing tags and release assets. The 2.3.1 draft accepts exactly the three platform ZIPs and the source ZIP as uploaded assets. Automatic GitHub source snapshots are separate.
- Keep the source SHA separate from subsequent evidence commits. Verify release assets against the staged SHA and test receipts before publishing. Restore from the original 2.3 installation and a saved copy of its catalog/settings if a rollback is needed.

Follow [the checkpoint ledger](../../TASK_STATUS.json) and [handoff](../../HANDOFF.md) for current results.
