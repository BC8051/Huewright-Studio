# Native QA record (duplicate per platform and build)

Source commit / package version / SHA-256:
OS version, architecture, CPU, GPU, RAM, driver/runtime:
Install type (clean / upgrade), previous version:
Authorized sample manifest (camera/format/variant, digest):

| Check | Result (PASS/FAIL/BLOCKED) | Evidence |
|---|---|---|
| Clean startup and close | NOT RUN | |
| Open representative full-size RAWs | NOT RUN | |
| Adjust exposure, WB, crop, LUT; undo/redo | NOT RUN | |
| Switch existing engines; preserve edit state | NOT RUN | |
| Export TIFF/JPEG/DNG where supported; readback | NOT RUN | |
| Repeated open/edit/export/close | NOT RUN | |
| Batch render, cancel, resume | NOT RUN | |
| AI inference / missing-model fallback | NOT RUN | |
| CPU vs selected GPU provider, same settings | NOT RUN | |
| Reported crash reproduction / regression | NOT RUN | |
| Source originals unchanged | NOT RUN | |
| Upgrade, recovery and rollback | NOT RUN | |

Attach logs with private paths and identifiers reviewed. Record elapsed time and memory measurements, not just subjective responsiveness. A missing device is BLOCKED. No final release approval until applicable gates are satisfied.
