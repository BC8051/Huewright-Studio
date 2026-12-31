#!/bin/bash
# Run the whole test suite on this Mac: the steps of the `test` job of .github/workflows/qa-28.yml, for the days when no
# hosted Apple-silicon runner takes that job, and because a real Mac says more than a rented one.
#
#     git clone -b integration/3.2 https://github.com/BC8051/Huewright-Studio.git Huewright-3.2
#     cd Huewright-3.2
#     bash scripts/build_trial_mac.sh       # (the trial package, if it is wanted: before the tests)
#     bash scripts/test_on_mac.sh
#
# Result: mac-test/report.txt, a text without photos, names of files of yours or passwords. It is the file to hand on.
#
# Everything is written inside the clone (.test-venv, wheelhouse, fixtures, models, mac-test, all outside Git). The tests get a home
# folder of their own there; before the first test the script asks Qt where it would keep the program's data and stops when
# that is not inside it. Your photos and the edits of an installed Huewright are not touched, and the script checks that.
# Written for the bash 3.2 that macOS ships, without a Mac to try it on (2026-12-29). First run on a Mac by the owner (M4, macOS 27.3,
# 2026-12-31): it got as far as the suite, where a process of the tests ended for want of open files; see the limit below.
set -euo pipefail

root="$(cd -- "$(dirname -- "$0")/.." && pwd -P)"
cd "$root"
[ -d /opt/homebrew/bin ] && PATH="/opt/homebrew/bin:$PATH"
out="$root/mac-test"
report="$out/report.txt"
real_data="$HOME/Library/Application Support/Huewright"

say() { printf '\n== %s\n' "$*"; }
stop() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }

# --- this Mac -------------------------------------------------------------------------------------
[ "$(uname -s)" = Darwin ] || stop 'This script tests on a Mac.'
if [ "$(sysctl -in sysctl.proc_translated 2>/dev/null || echo 0)" = 1 ]; then
    stop 'This Terminal runs under Rosetta. Open Terminal without "Open using Rosetta" and try again.'
fi
xcode-select -p >/dev/null 2>&1 && clang --version >/dev/null 2>&1 ||
    stop 'The Xcode command line tools are missing. Run:  xcode-select --install   then run this script again.'
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || stop 'This folder is not a Git clone.'
if pgrep -f 'Huewright.*\.app/Contents' >/dev/null 2>&1; then
    stop 'Huewright is open. Quit it first: some tests start the program.'
fi

# The Terminal of macOS lets a program have 256 files open. Each thread of Qt takes two of them, and the closed windows of the tests keep
# their threads until the process ends: with 148 threads Qt could not make the pipe of the next one and ended the process (owner's M4,
# 2026-12-31). Only for this script and what it starts.
for files in 10240 8192 4096 2048; do ulimit -S -n "$files" 2>/dev/null && break; done || true
files="$(ulimit -S -n)"
[ "$files" = unlimited ] || [ "$files" -ge 2048 ] || stop "This Terminal allows only $files open files, and the limit could not be raised. Please hand on this line."

python="${PYTHON:-}"
if [ -z "$python" ]; then
    for candidate in python3.12 /opt/homebrew/bin/python3.12 /opt/homebrew/opt/python@3.12/bin/python3.12 \
            /Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12 /usr/local/bin/python3.12; do
        if command -v "$candidate" >/dev/null 2>&1; then python="$(command -v "$candidate")"; break; fi
    done
fi
[ -n "$python" ] || stop 'Python 3.12 was not found. Install it (brew install python@3.12, or the installer from python.org), or set PYTHON=/path/to/python3.12.'
"$python" -c 'import sys; raise SystemExit(sys.version_info[:2] != (3, 12))' || stop "$python is not Python 3.12."

missing=()
for tool in cmake ninja; do command -v "$tool" >/dev/null 2>&1 || missing+=("$tool"); done
command -v pkg-config >/dev/null 2>&1 || missing+=(pkgconf)
if [ "${#missing[@]}" -gt 0 ]; then stop "Missing build tools. Run:  brew install ${missing[*]}   then run this script again."; fi
free_gb="$(df -g "$root" | awk 'NR == 2 {print $4}')"
[ "${free_gb:-0}" -ge 10 ] || stop "Only ${free_gb:-?} GB free here; the tests need about 10 GB."

# --- what the tests need --------------------------------------------------------------------------
mkdir -p "$out"
commit="$(git rev-parse HEAD)"
say "Testing $(git rev-parse --abbrev-ref HEAD) @ ${commit:0:7} with $("$python" --version)"
[ -x .test-venv/bin/python ] || "$python" -m venv .test-venv
py="$root/.test-venv/bin/python"
export PYTHONUTF8=1 PYTHONPATH="$root"
if ! "$py" -c 'import rawpy' >/dev/null 2>&1; then
    say 'RawPy for this Mac (built from source)'
    "$py" -m pip install --disable-pip-version-check --quiet numpy==2.3.5
    "$py" scripts/build_rawpy_mac.py wheelhouse
    "$py" -m pip install --disable-pip-version-check --quiet --no-index --no-deps --find-links wheelhouse rawpy==0.28.0
fi
say 'Python packages'
"$py" -m pip install --disable-pip-version-check --quiet -r requirements.txt
# --- a home folder for the tests ------------------------------------------------------------------
listing() { [ -d "$real_data" ] && find "$real_data" -type f -exec stat -f '%m %z %N' {} + 2>/dev/null | sort | shasum -a 256 || echo none; }
before="$(listing)"
home="$out/home"
rm -rf "$home"          # (left there when an earlier run was stopped)
mkdir -p "$home/Library/Application Support" "$home/Library/Preferences"
in_home() { env HOME="$home" CFFIXED_USER_HOME="$home" QT_QPA_PLATFORM=offscreen "$@"; }
place="$(in_home "$py" -c 'from PySide6.QtCore import QStandardPaths as Q; print(Q.writableLocation(Q.StandardLocation.GenericDataLocation))')"
case "$place" in
    "$home"/*) ;;
    *) stop "The tests would use $place, where an installed Huewright keeps its data. Nothing was run. Please hand on this line." ;;
esac

# --- named tests alone, five times (after one whole run, which made the cores and fetched the models) ---------------------
#     bash scripts/test_on_mac.sh test_compare32.Window.test_they_are_what_the_single_view_shows
if [ "$#" -gt 0 ]; then
    only="$out/only.txt"
    : > "$only"
    for round in 1 2 3 4 5; do
        outcome=passed
        (cd tests && in_home env PYTHONPATH="$root:$root/tests" TONERELAY_PORTRAIT_V2_MODELS="$root/models/portrait_v2" TR_RAW_QA="$root/fixtures" \
            HUEWRIGHT_MODAL_LIMIT=600 "$py" -X faulthandler -m unittest -v "$@") > "$out/only-round.log" 2>&1 || outcome=FAILED
        echo "round $round: $outcome"
        { echo "== round $round: $outcome"; sed "s|$root|.|g; s|$HOME|~|g" "$out/only-round.log" | tail -60; } >> "$only"
    done
    rm -rf "$home" "$out/only-round.log"
    printf '\nResult: %s\n' "$only"
    open -R "$only" 2>/dev/null || true
    exit 0
fi

# --- cores, models, photos -------------------------------------------------------------------------
say 'Native cores'
for core in lens rays color; do "$py" "scripts/build_${core}_native.py" --check; done
"$py" scripts/build_raw_unpack.py --check
say 'Models and test photos (some GB the first time)'
"$py" scripts/fetch_ci_subject.py
mkdir -p source-zip
if [ ! -s source-zip/ToneRelay_2.3.3_Source.zip ]; then
    curl --fail --location --retry 3 --retry-delay 5 --output source-zip/partial \
        https://github.com/BC8051/Huewright-Studio/releases/download/v2.3.3/ToneRelay_2.3.3_Source.zip
    mv source-zip/partial source-zip/ToneRelay_2.3.3_Source.zip
fi
"$py" scripts/stage_test_assets.py --source-zip source-zip/ToneRelay_2.3.3_Source.zip --portrait-models models/portrait_v2
samples=there
"$py" scripts/fetch_raw_qa.py fixtures || samples='NOT there: raw.pixls.us did not answer; the tests that need them are skipped'
newer=there
"$py" scripts/fetch_new_cameras.py "$root/fixtures/new-cameras" A7V-lossless X-T30III.RAF X-E5-lossy R6III-CRAW V1-CRAW OM-3 \
    Z50II S1II.RW2 R8-HDR-PQ || newer='NOT there: raw.pixls.us did not answer; their tests are not run'

# --- the tests -------------------------------------------------------------------------------------
run="$out/run-$(date +%Y%m%d-%H%M%S)"
started="$(date +%s)"
say 'The whole suite. Please leave the Mac awake; the program is not shown.'
suite=0
in_home caffeinate -i env TONERELAY_PORTRAIT_V2_MODELS="$root/models/portrait_v2" TR_RAW_QA="$root/fixtures" \
    "$py" harness/tools/verify.py --project . --output "$run" --timeout 17000 --parts 32 --keep-going --part-timeout 2400 || suite=$?
mkdir -p "$run"
cameras='not run'
if [ "$newer" = there ]; then
    say 'RAW files of new cameras'
    cp fixtures/X-T5.RAF fixtures/new-cameras/ 2>/dev/null || true
    cameras=passed
    (cd tests && in_home env TR_RAW_NEW="$root/fixtures/new-cameras" TR_RAW_LENS="$root/fixtures/new-cameras" "$py" -m unittest -v \
        test_new_cameras301.Samples test_frame_change301.Files test_frame_change301.Warmth test_beside31.Raw \
        test_capture_info32.Samples test_ori32.TheFile test_ori32.TheWindow test_lens_makers31) \
        > "$run/new-cameras.log" 2>&1 || cameras=FAILED
fi

# --- the report ------------------------------------------------------------------------------------
RUN="$run" SUITE="$suite" SAMPLES="$samples" NEWER="$newer" CAMERAS="$cameras" COMMIT="$commit" ROOT="$root" \
    MINUTES="$(( ($(date +%s) - started) / 60 ))" MAC="$(sysctl -n machdep.cpu.brand_string), $(( $(sysctl -n hw.memsize) / 1073741824 )) GB, macOS $(sw_vers -productVersion)" \
    "$py" - > "$report" <<'E'
import os, re
from pathlib import Path
run = Path(os.environ['RUN'])
get = os.environ.get
log = run / 'unit.log'
text = log.read_text(encoding='utf-8', errors='replace') if log.is_file() else ''
newer = run / 'new-cameras.log'
more = newer.read_text(encoding='utf-8', errors='replace') if newer.is_file() else ''
print('Huewright test report\n')
print('Mac:', get('MAC'))
print('Commit:', get('COMMIT'))
print('Minutes:', get('MINUTES'))
print('Suite:', 'passed' if get('SUITE') == '0' else 'NOT passed (failed or skipped tests, see below)')
print('RAW samples:', get('SAMPLES'))
print('RAW files of new cameras:', get('NEWER'), '- tests', get('CAMERAS'))
ran = [int(number) for number in re.findall(r'^Ran (\d+) tests? in', text, re.M)]
print(f'Tests run: {sum(ran)} in {len(ran)} processes')
print('\nFailures')
root, shown = get('ROOT'), 0
for block in re.split(r'\n={20,}\n', text + '\n' + more):
    if block.startswith(('FAIL:', 'ERROR:')):
        shown += 1
        print('-' * 80, block.split('\n\n----')[0][:2500].replace(root, '.'), sep='\n')
print('none' if not shown else f'{shown} in all')
print('\nProcesses that ended without a report, or ran out of time (their other tests did not run)')
ended = re.findall(r'^hung part: (.*?)^-- end of hung part', text, re.M | re.S)
for block in ended:
    print('-' * 80, block[-6000:].replace(root, '.').replace(os.path.expanduser('~'), '~'), sep='\n')
print(f'{len(ended)} in all' if ended else 'none')
print('\nSkipped')
skipped = sorted(set(re.findall(r"\.\.\. skipped (.+)$", text, re.M)))
print('\n'.join(skipped).replace(root, '.') or 'none')
print('\nTimes measured on this Mac')
times = [line.strip() for line in text.splitlines() if re.search(r'timing:|full-size V2 frame', line)]
print('\n'.join(times).replace(root, '.') or 'none')
E
after="$(listing)"
if [ "$before" = "$after" ]; then echo 'Data of the installed Huewright: untouched' >> "$report"
else echo 'Data of the installed Huewright: CHANGED while the tests ran (was the program open?)' >> "$report"; fi
rm -rf "$home"

say "Done in $(( ($(date +%s) - started) / 60 )) minutes"
head -12 "$report"
printf '\nReport: %s\n' "$report"
open -R "$report" 2>/dev/null || true
