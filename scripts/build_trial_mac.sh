#!/bin/bash
# Build the Apple-silicon development package on this Mac.
#
# The same steps, in the same order, as the packaging job of .github/workflows/beta-24.yml
# ("Build and verify downloaded Mac_AppleSilicon Beta"), for the days when no hosted macOS arm64
# runner takes that job. Run it from a Git clone of the branch to build:
#
#     git clone -b <branch> https://github.com/BC8051/Huewright-Studio.git
#     cd Huewright-Studio
#     bash scripts/build_trial_mac.sh
#
# Result: dist/Huewright_<version>_Mac_AppleSilicon.zip, ad-hoc signed, with the commit in BUILD_INFO.
# Not done here: the workflow's readback checks (scripts/verify_beta_24.py: clean startup, RAW, Lens
# Blur, Creative Rays, upgrade and rollback). A package built by this script is a trial build for
# the machine that built it, not a verified one.
#
# Everything is written inside the clone (.build-venv, seeds, weights, dist, all outside Git).
# Nothing is installed on the Mac unless you answer "y" to the Homebrew question below.
# Written for the bash 3.2 that macOS ships.
set -euo pipefail

root="$(cd -- "$(dirname -- "$0")/.." && pwd -P)"
cd "$root"
[ -d /opt/homebrew/bin ] && PATH="/opt/homebrew/bin:$PATH"      # Homebrew on Apple silicon, if the shell has not added it
target=Mac_AppleSilicon
log="$root/dist/build-local.log"

say() { printf '\n== %s\n' "$*"; }
stop() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }

# --- this Mac -------------------------------------------------------------------------------------
[ "$(uname -s)" = Darwin ] || stop 'This script builds the Mac package and must run on macOS.'
[ "$(uname -m)" = arm64 ] || stop 'This script builds the Apple-silicon package: run it on an Apple-silicon Mac, in a native (not Rosetta) Terminal.'
if [ "$(sysctl -in sysctl.proc_translated 2>/dev/null || echo 0)" = 1 ]; then
    stop 'This Terminal runs under Rosetta. Open Terminal without "Open using Rosetta" and try again.'
fi
xcode-select -p >/dev/null 2>&1 && clang --version >/dev/null 2>&1 ||
    stop 'The Xcode command line tools are missing. Run:  xcode-select --install   then run this script again.'

# --- the source to build --------------------------------------------------------------------------
git rev-parse --is-inside-work-tree >/dev/null 2>&1 ||
    stop 'This folder is not a Git clone. Clone the branch with git (see the top of this script); a downloaded ZIP of the source cannot be built.'
git diff --quiet --no-ext-diff HEAD -- ||
    stop 'There are local changes to tracked files; the package records one exact commit. Commit or discard them first (git status).'
commit="$(git rev-parse HEAD)"
branch="$(git rev-parse --abbrev-ref HEAD)"

# --- Python 3.12 (the version of the packaged runtime; the RawPy wheel is built for it) -------------
python="${PYTHON:-}"
if [ -z "$python" ]; then
    for candidate in python3.12 /opt/homebrew/bin/python3.12 /opt/homebrew/opt/python@3.12/bin/python3.12 \
            /Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12 /usr/local/bin/python3.12; do
        if command -v "$candidate" >/dev/null 2>&1; then python="$(command -v "$candidate")"; break; fi
    done
fi
[ -n "$python" ] || stop 'Python 3.12 was not found. Install it (brew install python@3.12, or the macOS installer from python.org), or set PYTHON=/path/to/python3.12.'
"$python" -c 'import sys; raise SystemExit(sys.version_info[:2] != (3, 12))' ||
    stop "$python is not Python 3.12."
[ "$("$python" -c 'import platform; print(platform.machine())')" = arm64 ] ||
    stop "$python is not an Apple-silicon (arm64) Python."

# --- build tools ----------------------------------------------------------------------------------
missing=()
command -v cmake >/dev/null 2>&1 || missing+=(cmake)
command -v ninja >/dev/null 2>&1 || missing+=(ninja)
command -v pkg-config >/dev/null 2>&1 || missing+=(pkgconf)
if [ "${#missing[@]}" -gt 0 ]; then
    command -v brew >/dev/null 2>&1 ||
        stop "Missing build tools: ${missing[*]}. Install Homebrew (https://brew.sh), then run:  brew install ${missing[*]}"
    printf '\nMissing build tools: %s\n' "${missing[*]}"
    read -r -p "Install them now with Homebrew (brew install ${missing[*]})? [y/N] " answer
    case "$answer" in
        y|Y) brew install "${missing[@]}" ;;
        *) stop "Run:  brew install ${missing[*]}   then run this script again." ;;
    esac
fi
for tool in git curl make patch codesign lipo otool install_name_tool; do
    command -v "$tool" >/dev/null 2>&1 || stop "Missing tool: $tool (part of the Xcode command line tools)."
done

free_gb="$(df -g "$root" | awk 'NR == 2 {print $4}')"
[ "${free_gb:-0}" -ge 12 ] || stop "Only ${free_gb:-?} GB free here; the build needs about 12 GB while it runs."

say "Building $target from $branch @ ${commit:0:7} with $("$python" --version)"
mkdir -p dist seeds
: > "$log"
exec > >(tee -a "$log") 2>&1
sw_vers
started="$(date +%s)"

# --- an environment of its own (the Mac's Python is left alone) -------------------------------------
say 'Python environment for the build (.build-venv)'
[ -x .build-venv/bin/python ] || "$python" -m venv .build-venv
py="$root/.build-venv/bin/python"
"$py" -m pip install --disable-pip-version-check --quiet numpy==2.3.5 opencv-python-headless==4.13.0.92

export TR_TARGET="$target" TONERELAY_OFFLINE=1 PYTHONUTF8=1

say 'Native RAW CPU runtime for this architecture (scripts/build_native_f.py)'
# build_native_f.py only writes to a new folder; the one an earlier build left in this clone is made again.
rm -rf "$root/seeds/native_f/$target"
"$py" scripts/build_native_f.py "$target" seeds

say 'RawPy for this Mac: OpenMP and the deterministic X-Trans schedule (scripts/build_rawpy_mac.py)'
"$py" scripts/build_rawpy_mac.py seeds

say 'Pinned 1.8.1 runtime seed (GitHub release v1.8.1; its SHA-256 is checked by the package builder)'
seed="seeds/ToneRelay_1.8.1_$target.zip"
if [ ! -s "$seed" ]; then
    curl --fail --location --retry 3 --retry-delay 5 --output "$seed.partial" \
        "https://github.com/BC8051/Huewright-Studio/releases/download/v1.8.1/ToneRelay_1.8.1_$target.zip"
    mv "$seed.partial" "$seed"
fi

say 'Pinned, licensed models (scripts/stage_models.py)'
"$py" scripts/stage_models.py weights

say 'Package: build, ad-hoc sign and hash (scripts/build_desktop.py)'
version="$("$py" -c 'import tone_relay as t; print(t.__version__)')"
"$py" scripts/build_desktop.py --seeds seeds --out dist --target "$target" --full-models weights --commit "$commit"

package="dist/Huewright_${version}_$target.zip"
[ -s "$package" ] || stop "The builder finished without $package; see $log."
say "Done in $(( ($(date +%s) - started) / 60 )) minutes"
printf '%s\n' "Package: $root/$package" "Commit:  $commit ($branch)" "SHA-256: $(shasum -a 256 "$package" | cut -d' ' -f1)" \
    "Log:     $log" '' 'Built on this Mac; the workflow readback checks were not run.'
open -R "$package" 2>/dev/null || true
