# Building and staging a Studio release

Use `build-20009` as the verified rollback reference. A feature PR must include the app and harness tests, native evidence as available, and the complete source changes. Keep physical GPU results separate from GitHub-hosted offscreen verification.

## Developer builds

1. Clone the GitHub branch. The original source archive is protected by `SOURCE_ASSETS.json`. Run `python scripts/materialize_assets.py <path-to-original-2.0.0-beta.1-Source.zip>` to recover the original bundled assets.
2. Place exact 1.8.1 platform archives in `seeds`. Run `python scripts/build_desktop.py --seeds seeds --out dist --target Mac_AppleSilicon` on macOS or use `--target Windows_x64` for Windows. A Linux host with the existing rcodesign verifier can assemble and inspect macOS bytes. Apple notarization and native target testing are separate steps.
3. Run `python scripts/build_cumulative.py --out dist` to generate both cumulative preview archives. The patch inherits large verified assets from the original runtime. To generate a source archive with those assets, use `python scripts/build_desktop.py --out dist --target source`.
4. Run `python harness/tools/verify.py --project . --output local-qa --raw /path/to/authorized/sample.CR2`. Pass the same candidate to the native QA gates before publication.

The Studio verification workflow stages its cumulative packages as GitHub artifacts and as a private draft release after the platform matrix passes. The native package workflow accepts an authorized private seed release and stages standalone platform archives; the seed release must contain the original source archive and exact runtime ZIPs. Native build files should only be promoted after comparing the hashes and checking the signatures, launch, RAW processing and rollback on actual target machines.

GitHub's ordinary Git limit is 100 MiB per file. Release assets must each be under 2 GiB. LFS caps depend on plan and LFS storage/transfer quotas. Large AI weights remain model-specific, opt-in, pinned downloads. [Normal Git](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github) · [Release assets](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases) · [LFS limits](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-git-large-file-storage)
