"""Hold every value of `capture_info.read` against ExifTool, for all photos of the program's kinds in some folders.

    python benchmarks/capture_info32/compare.py --exiftool <folder>/exiftool <folder or file>...  [--list]

ExifTool (https://exiftool.org) is neither part of the program nor of the repository; it is only asked here. Numbers
count as equal within 0.1 %. A lens counts as equal when our name is one ExifTool gives, the case and the way the
aperture is written aside ('18-55mm F3.5-5.6' is '18-55mm f/3.5-5.6'). `--list` prints a line for every file. The exit
code is 1 when a value differs; what we leave out is listed and does not count as a difference.
"""
import argparse
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tone_relay import capture_info  # noqa: E402

KINDS = set(('.raf .arw .sr2 .srf .crw .cr2 .cr3 .nef .nrw .dng .orf .ori .rw2 .pef .srw .raw .rwl .3fr .fff .iiq .mos .x3f '
             '.dcr .kdc .mrw .erf .mef .gpr .heic .heif .hif .jpg .jpeg .tif .tiff .png .webp').split())
ASKED = ('Make Model LensModel LensInfo Lens LensID LensType LensSpec MinFocalLength MaxFocalLength MaxApertureAtMinFocal '
         'MaxApertureAtMaxFocal ISO RecommendedExposureIndex StandardOutputSensitivity ISOSpeed FocalLength FNumber '
         'ExposureTime ExposureCompensation DateTimeOriginal CreateDate ModifyDate').split()
OWN = 'ExifIFD', 'IFD0', 'SubIFD', 'SubIFD1'                # where a file states a value; the makers' notes come after
MAKERS = ('Canon', 'Nikon', 'Sony', 'Panasonic', 'Olympus', 'FujiFilm', 'Pentax', 'Casio', 'Kodak', 'Minolta', 'PhaseOne',
          'CanonRaw', 'SigmaRaw', 'KyoceraRaw', 'Composite')


def asked(exiftool, files, *options):
    command = ['perl', exiftool] if not str(exiftool).endswith('.exe') else [exiftool]
    found = subprocess.run([*command, '-j', '-G1', '-a', '-s', *options, *(f'-{name}' for name in ASKED), *map(str, files)],
                           capture_output=True, encoding='utf-8', errors='replace')
    return {Path(record['SourceFile']).resolve(): record for record in json.loads(found.stdout or '[]')}


def value_of(record, *names, groups=OWN + MAKERS):
    for name in names:
        for group in groups:
            value = record.get(f'{group}:{name}')
            if isinstance(value, str) and re.fullmatch(r'0 [1-9]\d*', value):       # Nikon's ISO: a flag, the number
                value = int(value[2:])
            if value not in (None, '', 0, 'undef', 'inf', '0 0'):
                return value
    return None


def plain(lens):
    """A lens's name without what only the way of writing makes different."""
    lens = re.sub(r'\s*f/?0(\.0)?$', '', str(lens).strip(), flags=re.IGNORECASE)            # ExifTool: '15-45mm f/0'
    lens = re.sub(r'(\d)\s*-\s*(\d)', r'\1-\2', re.sub(r'(\d)\.0\b', r'\1', lens))
    return re.sub(r'\s*(mm)\s*', r'\1 ', re.sub(r'\bf/?(?=\d)', 'f/', lens, flags=re.IGNORECASE)).strip().lower()


def lens_names(printed):
    """(names the file states, names ExifTool looks up by a number, the range as a name)."""
    stated = [printed.get(f'{group}:LensModel') for group in OWN + MAKERS] + [printed.get('Panasonic:LensType')]
    ranges = [printed.get(f'{group}:{name}') for name in ('LensInfo', 'Lens', 'LensSpec') for group in OWN + MAKERS + ('XMP-aux',)]
    for group in ('FujiFilm', 'Olympus'):
        short, long, wide, tele = (printed.get(f'{group}:{name}') for name in
                                   ('MinFocalLength', 'MaxFocalLength', 'MaxApertureAtMinFocal', 'MaxApertureAtMaxFocal'))
        if short:
            focal = f'{short}-{long}mm' if long != short else f'{short}mm'
            ranges += [focal, *([f'{focal} f/{wide}-{tele}' if tele != wide else f'{focal} f/{wide}'] if wide else [])]
    if spec := printed.get('Sony:LensSpec'):                 # 'FE 24-70mm F2.8 GM': what stands beside the range is left out
        ranges += re.findall(r'[\d.-]+mm F[\d.-]+', str(spec))
    looked_up = [printed.get('Composite:LensID')]
    clean = lambda names: [str(name).strip() for name in names if name and str(name).strip(' -') and str(name) != 'n/a']
    return clean(stated), clean(looked_up), clean(ranges)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--exiftool', required=True)
    parser.add_argument('--list', action='store_true')
    parser.add_argument('places', nargs='+', type=Path)
    chosen = parser.parse_args()
    files = sorted({file.resolve() for place in chosen.places for file in (place.rglob('*') if place.is_dir() else [place])
                    if file.is_file() and file.suffix.lower() in KINDS})
    exact, printed = asked(chosen.exiftool, files, '-n'), asked(chosen.exiftool, files)
    counts, wrong, missing, times = {}, [], [], []
    for file in files:
        began = perf_counter()
        ours = capture_info.read(file)
        times.append(1000 * (perf_counter() - began))
        record, words = exact.get(file, {}), printed.get(file, {})
        theirs = {
            'make': value_of(record, 'Make', groups=OWN), 'model': value_of(record, 'Model', groups=OWN),
            'iso': value_of(record, 'ISO'), 'focal': value_of(record, 'FocalLength'), 'aperture': value_of(record, 'FNumber'),
            'shutter': value_of(record, 'ExposureTime'),
            'bias': next((record[f'{group}:ExposureCompensation'] for group in OWN + MAKERS
                          if f'{group}:ExposureCompensation' in record), None),
            'taken': value_of(record, 'DateTimeOriginal', 'CreateDate', groups=OWN) or value_of(record, 'ModifyDate', groups=('IFD0',))}
        if theirs['iso'] == 65535:
            theirs['iso'] = max(65535, int(record.get('IFD0:ISO') or 0), *(int(record.get(f'ExifIFD:{name}') or 0) for name in ASKED[13:16]))
        for name, answer in theirs.items():
            mine = getattr(ours, name)
            if name == 'taken':
                mine, answer = capture_info.taken_text(mine), str(answer or '')[:19]
                mine, answer = mine or None, None if answer.startswith(('0000', ' ')) or not answer else answer
            elif isinstance(answer, str):
                answer = answer.strip() or None
            same = (mine == answer if not isinstance(answer, (int, float)) or mine is None
                    else abs(mine - answer) <= 1e-3 * max(abs(answer), 1e-9))
            state = 'none' if mine is None and answer is None else 'same' if same else 'left out' if mine is None else 'WRONG'
            counts.setdefault(name, {}).setdefault(state, 0)
            counts[name][state] += 1
            if state == 'WRONG':
                wrong.append(f'{file.name}: {name}: {mine!r}, ExifTool {answer!r}')
            elif state == 'left out':
                missing.append(f'{file.name}: {name}: ExifTool {answer!r}')
        stated, looked_up, ranges = lens_names(words)
        if ours.lens is None:
            state = ('none' if not stated and not looked_up and not ranges else 'fixed lens' if ours.fixed_lens else 'left out')
        else:
            state = ('same' if plain(ours.lens) in map(plain, stated) else
                     'range' if plain(ours.lens) in map(plain, ranges) else 'WRONG')
        counts.setdefault('lens', {}).setdefault(state, 0)
        counts['lens'][state] += 1
        (wrong if state == 'WRONG' else missing if state == 'left out' else []).append(
            f'{file.name}: lens: {ours.lens!r}, ExifTool {stated or ranges or looked_up}')
        if chosen.list:
            print(f'{file.name:26} {ours.camera or "-":34} fixed={ours.fixed_lens!s:5} | {ours.lens or "-"} | '
                  + ' '.join(filter(None, (capture_info.iso_text(ours.iso), capture_info.focal_text(ours.focal),
                                           capture_info.aperture_text(ours.aperture), capture_info.shutter_text(ours.shutter),
                                           capture_info.bias_text(ours.bias), capture_info.taken_text(ours.taken)))))
    print(f'{len(files)} files; {median(times):.2f} ms a file in the middle, {max(times):.1f} at most')
    for name, states in counts.items():
        print(f'  {name:9}' + ', '.join(f'{state} {count}' for state, count in sorted(states.items())))
    print('\n'.join(['left out:'] + [f'  {line}' for line in missing] if missing else ['nothing left out']))
    print('\n'.join(['DIFFERENT:'] + [f'  {line}' for line in wrong] if wrong else ['nothing differs']))
    return bool(wrong)


if __name__ == '__main__':
    sys.exit(main())
