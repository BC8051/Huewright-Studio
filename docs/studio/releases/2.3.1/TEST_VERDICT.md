# ToneRelay Studio 2.3.1 final archive checks

Tested source commit `efdd39fc59dd14e0837b0224196430b6296f400e`. Build 20301.

[Source regression](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49050795941) · [Native download tests and logs](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49050795940)

| Archive | Hosted native OS | Architecture | Validation duration |
| --- | --- | --- | --- |
| Mac_AppleSilicon | macOS-15.8.3-arm64-arm-64bit | arm64 | 241.3 s |
| Mac_Intel | macOS-15.8.3-x86_64-i386-64bit | x86_64 | 301.1 s |
| Windows_x64 | Windows-2022Server-10.0.20348-SP0 | AMD64 | 246.7 s |

The final ZIPs were downloaded, hashed, extracted and tested on their target OS. The packaged app opened and closed, loaded the embedded weights, developed RAW and HEIF, rendered and exported edits, and replayed a catalog profile saved by Build 20300. Build 20300 also replayed the saved backup. The source ZIP was checked against the source file list.

Apple M4 and RTX 3080 device acceptance remains open. Mac ZIPs use ad-hoc signatures and await Developer ID notarization. The release remains a draft. The detailed CI artifacts are retained for 30 days. The versioned index records source, verdict and hashes.
