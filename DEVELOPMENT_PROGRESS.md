# ToneRelay Studio development progress

The project uses isolated, remote feature branches and an integration branch. Each feature checkpoint records its GitHub commit in [TASK_STATUS.json](TASK_STATUS.json). See the [handoff](HANDOFF.md) to recover after interruption.

## 2.3.0 Build 20300

The verified starting point is [2.2.0 RC 1](https://github.com/BC8051/ToneRelay-Studio/releases/tag/v2.2.0-rc.1) at `b4abf23158211f372497d688ac3bdf03abd508ff`. The 2.3 integration branch is [studio/2.3](https://github.com/BC8051/ToneRelay-Studio/tree/studio/2.3). The repository is public. Existing release tags remain the rollback points.

| Track | Owner | Remote branch | Validation planned |
| --- | --- | --- | --- |
| Editor and integration | root | `studio/2.3` | Keyboard navigation, trilingual UI, edit state and native package integration |
| Canvas light handles | gizmo | `feature/23-gizmo` | Qt pointer input, coordinate mapping and undo/redo |
| Volumetric lighting | shafts | `feature/23-shafts` | Real photo render and export differences |
| Removal workspace | removal | `feature/23-removal` | Confirmation, painted regions, candidate protection and 16-bit compositing |
| Local people inference | people | `feature/23-people` | Actual model inference, multi-instance masks and annotated examples |
| Update notifications | updates | `feature/23-updates` | Version channels, deferred checks, offline and rate limiting |
| Verification and packaging | release | `feature/23-release` | Public-source audit, ZIP re-extraction, platform receipt and manifest verification |

The v2.2 base was cloned from GitHub and its release commit matched. SHA-256-pinned X-T5, a7R V, 70D and two HEIF fixtures were staged. The Linux test environment was installed from `requirements.txt`. The first feature test receipts will be appended as their commits are saved.
