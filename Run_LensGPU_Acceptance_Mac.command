#!/bin/bash
# ToneRelay Lens Blur GPU acceptance (2.4.1 round). Keep beside the extracted ToneRelay.app.
set -e
root="$(cd -- "$(dirname -- "$0")" && pwd -P)"
resources="$root/ToneRelay.app/Contents/Resources"
runtime="$resources/runtime/python/bin/python3.12"
if [ ! -x "$runtime" ] || [ ! -f "$resources/scripts/lens_gpu_acceptance.py" ]; then
    printf '%s\n' 'Keep this command beside the extracted ToneRelay.app.'
    exit 1
fi
unset PYTHONHOME PYTHONPATH QT_PLUGIN_PATH
"$runtime" -B -s -X utf8 "$resources/scripts/lens_gpu_acceptance.py" --raw-dir "$root/validation-raw" --out "$root" "$@"
open "$root"
