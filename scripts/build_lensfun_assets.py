"""Make the lens data the program ships from Lensfun's database (3.2, tone_relay/lens_database.py).

    python scripts/build_lensfun_assets.py <a clone of https://github.com/lensfun/lensfun> [--check]

Reads `data/db/*.xml` only; Lensfun's library is not used. The database is licensed under CC BY-SA 3.0 (its text:
`docs/cc-by-sa-3.0.txt` there). What this writes is an adaptation and is under the same licence; the three files lie together in
`tone_relay/assets/lensfun`:

    lenses.json.gz      the numbers
    SOURCE.txt          where they are from, which version, what was changed, the hash
    LICENSE-CC-BY-SA-3.0.txt

What is changed: distortion and vignetting are kept, the lateral chromatic aberration, crops, fields of view and the names in other
languages are left out; of the vignetting measured at several distances the farthest is kept; the numbers are written in another
form and not altered. `--check`: nothing is written, the files have to be those this makes.
"""
import argparse
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / 'tone_relay' / 'assets' / 'lensfun'
DISTORTION = {'poly3': ('k1',), 'poly5': ('k1', 'k2'), 'ptlens': ('a', 'b', 'c')}
VIGNETTING = {'pa': ('k1', 'k2', 'k3')}


def number(text):
    value = float(text)
    return int(value) if value == int(value) else value


def names(element, tag):
    """The names without a language first, then the English ones: both are how cameras write them."""
    found = [(item.get('lang') or '', ' '.join((item.text or '').split())) for item in element.findall(tag)]
    return list(dict.fromkeys(text for _, text in sorted(found, key=lambda one: one[0] != '') if text and _ in ('', 'en')))


def read(folder):
    cameras, mounts, lenses, skipped = [], {}, [], {}
    for path in sorted((folder / 'data' / 'db').glob('*.xml')):
        root = ET.parse(path).getroot()
        for mount in root.iter('mount'):
            if mount.find('name') is not None:
                mounts[mount.findtext('name').strip()] = [other.text.strip() for other in mount.findall('compat')]
        for camera in root.iter('camera'):
            cameras.append([names(camera, 'maker'), names(camera, 'model'), camera.findtext('mount', '').strip(),
                            number(camera.findtext('cropfactor', '1'))])
        for lens in root.iter('lens'):
            aspect = lens.findtext('aspect-ratio', '1.5')
            aspect = number(aspect) if ':' not in aspect else round(float(aspect.split(':')[0]) / float(aspect.split(':')[1]), 6)
            for calibration in lens.findall('calibration'):
                bends, light = [], {}
                for item in calibration.findall('distortion'):
                    if item.get('model') not in DISTORTION:
                        skipped[item.get('model')] = skipped.get(item.get('model'), 0) + 1
                        continue
                    bends.append([number(item.get('focal')), item.get('model'),
                                  *(number(item.get(name, '0')) for name in DISTORTION[item.get('model')])])
                for item in calibration.findall('vignetting'):
                    if item.get('model') not in VIGNETTING:
                        skipped[item.get('model')] = skipped.get(item.get('model'), 0) + 1
                        continue
                    key = number(item.get('focal')), number(item.get('aperture'))
                    distance = float(item.get('distance', '1000'))
                    if key not in light or distance > light[key][0]:
                        light[key] = distance, [number(item.get(name, '0')) for name in VIGNETTING['pa']]
                if not bends and not light:
                    continue
                lenses.append({'maker': names(lens, 'maker')[0], 'names': names(lens, 'model'),
                               'mounts': [mount.text.strip() for mount in lens.findall('mount')],
                               'crop': number(calibration.get('cropfactor') or lens.findtext('cropfactor', '1')),
                               'aspect': number(calibration.get('aspect-ratio')) if calibration.get('aspect-ratio') else aspect,
                               'distortion': sorted(bends), 'vignetting': [[*key, *light[key][1]] for key in sorted(light)]})
    return cameras, mounts, lenses, skipped


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('lensfun', type=Path)
    parser.add_argument('--check', action='store_true')
    options = parser.parse_args()
    commit, when = subprocess.check_output(['git', '-C', str(options.lensfun), 'log', '-1', '--format=%H %cs'], text=True).split()
    cameras, mounts, lenses, skipped = read(options.lensfun)
    data = json.dumps({'lensfun': commit, 'cameras': cameras, 'mounts': mounts, 'lenses': lenses}, ensure_ascii=False, separators=(',', ':')).encode()
    packed = io.BytesIO()
    with gzip.GzipFile(filename='', mode='wb', fileobj=packed, mtime=0, compresslevel=9) as stream:
        stream.write(data)
    source = f'''Lens data of the Lensfun project

Source:   https://github.com/lensfun/lensfun, data/db, commit {commit} ({when})
Authors:  the contributors of the Lensfun database (the names are in that repository's history)
Licence:  Creative Commons Attribution-ShareAlike 3.0 Unported, https://creativecommons.org/licenses/by-sa/3.0/
          (LICENSE-CC-BY-SA-3.0.txt). lenses.json.gz is an adaptation and is under the same licence.
Changes:  made by scripts/build_lensfun_assets.py of Huewright Studio: distortion and vignetting only, of the vignetting the
          farthest distance, written as JSON; the numbers are not altered.
Contents: {len(lenses)} calibrations of {len({(lens['maker'], lens['names'][0]) for lens in lenses})} lenses, {len(cameras)} cameras
SHA-256:  {sha256(data).hexdigest()} (lenses.json, unpacked)

Lensfun's library is not part of Huewright Studio.
'''
    files = {'SOURCE.txt': source.encode(), 'LICENSE-CC-BY-SA-3.0.txt': (options.lensfun / 'docs' / 'cc-by-sa-3.0.txt').read_bytes()}
    print(f'{len(lenses)} calibrations, {len(cameras)} cameras, {len(data)} bytes, {len(packed.getvalue())} packed; left out: {skipped}')
    if options.check:
        wrong = [name for name, content in files.items() if (TARGET / name).read_bytes() != content]
        if gzip.decompress((TARGET / 'lenses.json.gz').read_bytes()) != data:       # (another zlib packs it otherwise)
            wrong.append('lenses.json.gz')
        sys.exit(f'not what this makes: {wrong}' if wrong else 0)
    TARGET.mkdir(parents=True, exist_ok=True)
    for name, content in {**files, 'lenses.json.gz': packed.getvalue()}.items():
        (TARGET / name).write_bytes(content)


if __name__ == '__main__':
    main()
