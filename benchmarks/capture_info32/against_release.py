"""Is the metadata an export carries the same as in a released version, but for what that version lacked?

    python benchmarks/capture_info32/against_release.py --former <tree of v3.1.0> <folder or file>...

For every photo the packet, the EXIF block and the TIFF tags of an export are made with both trees (`read_metadata` and
`embed_export_metadata`; the pixels never pass through either). 'same': byte for byte. 'added': nothing that was there
has changed, and what is new is printed. 'filled': the former values came from the header LibRaw makes up for a preview
without one (a CR3: fractions of 1000000, no date, no lens), and the file's own took their place. 'CHANGED' is anything
else, and makes the exit code 1.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

KINDS = set(('.raf .arw .sr2 .srf .crw .cr2 .cr3 .nef .nrw .dng .orf .ori .rw2 .pef .srw .raw .rwl .3fr .fff .iiq .mos .x3f '
             '.dcr .kdc .mrw .erf .mef .gpr .heic .heif .hif .jpg .jpeg .tif .tiff .png .webp').split())
ASK = '''
import json, sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from tone_relay.export_metadata import embed_export_metadata, read_metadata
from tone_relay.adobe import rendered_packet
for line in sys.stdin.read().splitlines():
    found = read_metadata(Path(line))
    packet, exif, tags = embed_export_metadata(rendered_packet(), found, (3000, 4500))
    flat = {f'{part}:{key}': f'{value.numerator}/{value.denominator}' if hasattr(value, 'denominator') and not isinstance(value, int) else value
            for part, values in zip(('root', 'capture', 'text'), found) for key, value in values.items()}
    print('=' + json.dumps([line, flat, packet.hex(), (exif or b'').hex(), repr(tags)]))
'''


def answers(tree, files):
    found = subprocess.run([sys.executable, '-c', ASK, str(tree)], input='\n'.join(map(str, files)), capture_output=True,
                           text=True, cwd=tree, env={**os.environ, 'PYTHONPATH': str(tree)})
    lines = [json.loads(line[1:]) for line in found.stdout.splitlines() if line.startswith('=')]
    if len(lines) != len(files):
        sys.exit(found.stderr[-4000:])
    return {line[0]: line[1:] for line in lines}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--former', required=True, type=Path)
    parser.add_argument('places', nargs='+', type=Path)
    chosen = parser.parse_args()
    files = sorted({file.resolve() for place in chosen.places for file in (place.rglob('*') if place.is_dir() else [place])
                    if file.is_file() and file.suffix.lower() in KINDS})
    now, then = answers(Path(__file__).resolve().parents[2], files), answers(chosen.former.resolve(), files)
    counts = {}
    for file in map(str, files):
        after, before = now[file][0], then[file][0]
        kept = all(after.get(key) == value for key, value in before.items())
        state = 'same' if now[file] == then[file] else 'added' if kept and len(after) > len(before) else 'CHANGED'
        if state == 'CHANGED' and 'capture:36867' not in before and str(before.get('capture:33434')).endswith('/1000000'):
            state = 'filled'
        counts[state] = counts.get(state, 0) + 1
        if state != 'same':
            print(f'{state:8}{Path(file).name}: ' + ', '.join(
                f'{key} {before[key]!r} -> {value!r}' if key in before else f'{key} {value!r}'
                for key, value in after.items() if before.get(key) != value)
                + ''.join(f', {key} {before[key]!r} is gone' for key in before if key not in after))
    print(', '.join(f'{state} {count}' for state, count in sorted(counts.items())))
    return 'CHANGED' in counts


if __name__ == '__main__':
    sys.exit(main())
