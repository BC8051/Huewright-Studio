# ToneRelay Studio 2.3.0 final archive checks

Tested source commit `0993c18d616a12d338710dd32d84f76c2177f2c9`. Build 20301.

[Source regression](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49117004433) · [Native download tests and logs](https://github.com/BC8051/ToneRelay-Studio/actions/runs/49117004432)

| Archive | Hosted native OS | Architecture | Validation duration |
| --- | --- | --- | --- |
| Mac_AppleSilicon | macOS-15.8.3-arm64-arm-64bit | arm64 | 357.7 s |
| Mac_Intel | macOS-15.8.3-x86_64-i386-64bit | x86_64 | 668.0 s |
| Windows_x64 | Windows-2022Server-10.0.20348-SP0 | AMD64 | 367.5 s |

The final ZIPs were downloaded, hashed, extracted and tested on their target OS. The packaged app opened and closed, loaded the embedded weights, developed RAW and HEIF, rendered and exported edits, and replayed a catalog profile saved by Build 20300. Build 20300 also replayed the saved backup. The source ZIP was checked against the source file list.

Apple M4 and RTX 3080 device acceptance remains open. Mac ZIPs use ad-hoc signatures and await Developer ID notarization. The release remains a draft. The detailed CI artifacts are retained for 30 days. The versioned index records source, verdict and hashes.
