#!/bin/bash
set -e
root="$(cd -- "$(dirname -- "$0")" && pwd -P)"
resources="$root/Huewright.app/Contents/Resources"
runtime="$resources/runtime/python/bin/python3.12"
if [ ! -x "$runtime" ] || [ ! -f "$resources/scripts/validate_hardware.py" ]; then
    printf '%s\n' 'Keep this command beside the extracted Huewright.app.'
    exit 1
fi
unset PYTHONHOME PYTHONPATH QT_PLUGIN_PATH
exec "$runtime" -B -s -X utf8 "$resources/scripts/validate_hardware.py" --reveal-report --raw-dir "$root/validation-raw" "$@"
