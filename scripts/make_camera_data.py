"""Write tone_relay/assets/cameras.json: what Huewright knows about cameras that are newer than its decoder (3.0.1).

    python scripts/make_camera_data.py --decoder LibRaw-0.22.2 --later LibRaw-a8f6488f... --rawspeed cameras.xml \\
        --names repo.json

`--decoder`: the source of the LibRaw this release is built with. Its colour table and its list of cameras say which
cameras it knows; those are left to it. `--later`: the source of a later LibRaw, whose colour table has the matrices
of cameras that came after it (both tables: "All matrices are from Adobe DNG Converter unless otherwise noted").
`--rawspeed`: the camera list of darktable's decoder (data/cameras.xml of darktable-org/rawspeed), for the matrices of
cameras the later LibRaw does not have either (where both have one the numbers are the same: both are Adobe's), and
for its names. `--names`: raw.pixls.us' list, for names only. The names are those the files carry, so that an older camera
under a name LibRaw does not print is not taken for a new one.

What is known of single cameras beyond that is written in this file, below, with where it was seen.
"""
from argparse import ArgumentParser
import json
from pathlib import Path
import re
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tone_relay.cameras import DATA, FORMAT, XYZ_FROM_SRGB, key, maker_of       # noqa: E402

VERSION = '2026.12.27'
# Cameras the decoder knows, or takes for their predecessor, whose own matrix came later: they get it too (owner,
# 2026-12-27: every camera a newer colour was found for). By the names their files carry.
RENEWED = {'Panasonic': {model: 'DC-FZ80' for model in ('DC-FZ80', 'DC-FZ81', 'DC-FZ82', 'DC-FZ83', 'DC-FZ85')},
           'Olympus': {'OM-1 Mark II': 'OM-1 Mark II'}}
# No matrix of their own anywhere; the camera whose matrix they get. (The ZS300 has three names, one for a region.)
BORROW = {'Panasonic': {'DC-TZ300': 'DC-ZS300', 'DC-TX3': 'DC-ZS300'}}
# Developed from real files of the camera and compared with its own JPEG (docs/studio/NEW-CAMERAS-3.0.1.md); the
# others have the published numbers and were not seen. (The FZ80 as an FZ83: one camera, a name for each region.)
SEEN = {'Canon': ('EOS R50 V', 'EOS R6 Mark III', 'PowerShot V1'), 'Fujifilm': ('GFX 100RF', 'X-E5', 'X-T30 III'),
        'Nikon': ('Z50_2', 'Z5_2'), 'Olympus': ('OM-1 Mark II', 'OM-3', 'OM-5 Mark II'),
        'Panasonic': (*RENEWED['Panasonic'], 'DC-S1M2', 'DC-S1M2ES', 'DC-S1RM2'),
        'Sony': ('DSC-RX1RM3', 'ILCE-1M2', 'ILCE-7M5')}
# The sensor's level without light where LibRaw 0.22.2 reads another number (measured in the masked border).
BLACK = {'Canon': {'EOS R6 Mark III': 512, 'EOS C50': 512, 'PowerShot V1': 512}}
# The picture in a frame that is stated larger, by the size LibRaw 0.22.2 gives it. Sony: the later LibRaw's numbers
# (identify.cpp). They leave out, beside the empty lines, 4 to 36 columns that the camera fills with repeated values to
# complete its blocks; 3.0.0 showed these as short level streaks at the right edge. An empty list: the size comes with more
# than one margin (the A1 II's S files are 4332 or 4336 wide, the X-T30 III's and X-M5's 4175 or 4176 high), so the
# empty lines are counted on the file, as they are for a size that is not listed.
AREA = {'Sony': {'ILCE-7M5': {'7168x5120': [7028, 4688], '7040x4688': [7028, 4688],
                              '5120x3584': [4628, 3088], '4640x3088': [4628, 3088]},
                 'ILCE-1M2': {'8704x6144': [8660, 5784], '8672x5784': [8660, 5784], '6144x4096': [5636, 3768],
                              '5664x3768': [5636, 3768], '5632x4096': [5628, 3756], '4608x3072': []},
                 'DSC-RX1RM3': {'9728x6656': [9566, 6374]},
                 'ILCE-7RM6': {'10240x7168': [10002, 6668], '10016x6672': [10002, 6668],
                               '6656x4608': [6540, 4360], '6592x4372': [6540, 4360]}},
        'Fujifilm': {'X-T30 III': {'6264x4176': []}, 'X-M5': {'6264x4176': [], '5004x3348': [4998, 3348]}}}
# What a maker's cameras of the last years have, by the bits of the white level: the last resort, used only where the
# reported level is impossible, nothing masked says otherwise and the picture has nothing darker.
BLACKS = {'Canon': {'14': 512}, 'Sony': {'14': 512}, 'Panasonic': {'14': 512}, 'Olympus': {'12': 254},
          'Nikon': {'14': 1008, '12': 252}, 'Fujifilm': {'14': 1022}}
# Packings the decoder cannot read (raw_container.packing) and the cameras they were seen from.
PACKINGS = {'sony-hq': 'Sony A7 V: Compressed, Compressed HQ', 'nikon-he': 'Nikon: High Efficiency, High Efficiency*'}
# Which cameras a maker's mean is made of: those with sensors of the last years.
RECENT = {
    'Canon': r'^EOS (R|M50|M6 Mark II|90D|850D|250D|C50)|^EOS-1D X Mark III|^PowerShot (V10|G5 X Mark II|G7 X Mark III)',
    'Nikon': r'^(Z|D780|D6$|D850|D7500|D5600)',
    'Fujifilm': r'^(X-(T3|T4|T5|H2|S[12]0|Pro3|E4|E5|M5)|X100V|GFX)',
    'Sony': r'^(ILCE-(1|7|9|6[1-9])|ILME|ZV|DSC-RX(100M[67]|0))',
    'Panasonic': r'^DC-', 'Olympus': r'^(OM-|E-M(1|10|5)|E-P7|E-PL10|PEN-F)', 'Leica': r'^(M1|SL|Q|CL)'}
# In the lists of names, but newer than the decoder: not known to it.
NEWER = {'Canon': ('EOS C50', 'EOS R50 V', 'EOS R6 Mark III', 'EOS R6 V', 'EOS R8 Mark II', 'PowerShot V1'),
         'Fujifilm': ('GFX 100RF', 'X-E5', 'X-T30 III', 'X-T6'),
         'Hasselblad': ('X2D II 100C',),
         'Nikon': ('Z50_2', 'Z5_2', 'Z5_2C', 'ZR', 'COOLPIX P1100', 'Z 50 II', 'Z 5 II'),
         'Olympus': ('OM-3', 'OM-5MarkII', 'PEN'),
         'Panasonic': ('DC-L10', 'DC-S1M2', 'DC-S1M2ES', 'DC-S1RM2', 'DC-TX3', 'DC-TZ300', 'DC-ZS300'),
         'Ricoh': ('GR IV', 'GR IV Monochrome'), 'Sigma': ('BF',),
         'Sony': ('DSC-RX10M5', 'DSC-RX1RM3', 'ILCE-1M2', 'ILCE-7M5', 'ILCE-7RM6')}


def table(source):
    """[(maker, model, matrix numbers)] of a LibRaw source's colour table, in its order."""
    text = (source / 'src/tables/colordata.cpp').read_text(encoding='latin-1')
    text = text[:text.index('simple_coeff(int')]
    text = re.sub(r'//[^\n]*', '', re.sub(r'/\*.*?\*/', '', text, flags=re.S))
    rows = re.findall(r'\{\s*LIBRAW_CAMERAMAKER_(\w+)\s*,\s*"([^"]*)"\s*,[^,]+,[^,]+,\s*\{([^}]*)\}\s*\}', text)
    return [(maker, model, [int(n) for n in numbers.split(',') if n.strip()]) for maker, model, numbers in rows]


def listed(source):
    """[(maker, model)] of a LibRaw source's list of supported cameras, every name a line gives."""
    text = (source / 'src/tables/cameralist.cpp').read_text(encoding='latin-1')
    text = re.sub(r'//[^\n]*', '', re.sub(r'/\*.*?\*/', '', text, flags=re.S))
    names = []
    for line in re.findall(r'"([^"\n]+)"', text):
        make, _, rest = re.sub(r'\([^)]*\)', '', line).strip().partition(' ')
        if make.upper() == 'OM':
            make, rest = 'OM SYSTEM', rest.replace('Digital Solutions ', '')
        if make.upper() == 'PHASE':
            make, rest = 'PHASE ONE', rest.replace('One ', '')
        names += [(make, part) for part in re.split(r'\s*/\s*|,\s*', rest) if part]
    return names


def other_names(path):
    text = path.read_text(encoding='utf-8')
    if path.suffix == '.xml':
        names = re.findall(r'<Camera make="([^"]*)" model="([^"]*)"', text)
        return names + [(make, model) for make, block in re.findall(r'<Camera make="([^"]*)"[^>]*>(.*?)</Camera>', text, re.S)
                        for model in re.findall(r'<Alias[^>]*>([^<]*)<', block)]
    return [(row[0], row[1]) for row in json.loads(text)['data']]


def rawspeed(path):
    """[(maker, model, matrix numbers)] of rawspeed's camera list."""
    found = {}
    for make, model, block in re.findall(r'<Camera make="([^"]*)" model="([^"]*)"[^>]*>(.*?)</Camera>',
                                         path.read_text(encoding='utf-8'), re.S):
        numbers = [int(n) for row in re.findall(r'<ColorMatrixRow[^>]*>([^<]*)<', block)[:3] for n in row.split()]
        if maker_of(make) and len(numbers) == 9:
            found.setdefault((maker_of(make), re.sub(r'(?i)^(nikon|canon|pentax|leica|ricoh|sigma) +', '', model)), numbers)
    return [(maker, model, numbers) for (maker, model), numbers in found.items()]


def mean(matrices):
    """The mean of some XYZ-to-camera matrices, each at the same green, as nine integers."""
    scaled = []
    for numbers in {tuple(numbers) for numbers in matrices}:
        matrix = np.array(numbers, np.float64).reshape(3, 3)
        scaled.append(matrix / (matrix @ XYZ_FROM_SRGB).sum(1)[1])
    middle = np.mean(scaled, 0) * np.mean([(np.array(n, float).reshape(3, 3) @ XYZ_FROM_SRGB).sum(1)[1] for n in matrices])
    return [int(round(value)) for value in middle.ravel()]


def make(decoder, later, speed, names):
    ours, theirs, others = table(decoder), table(later), rawspeed(speed)
    makers = {maker_of(name) for name in ('Nikon', 'Canon', 'Fujifilm', 'Sony', 'Panasonic', 'Olympus', 'Leica', 'Pentax',
                                          'Ricoh', 'Sigma', 'Hasselblad', 'Samsung', 'Kodak', 'Minolta', 'Phase One',
                                          'Leaf', 'Mamiya', 'Epson', 'Casio')}
    newer = {maker: {key(model) for model in models} for maker, models in NEWER.items()}
    prefixes, known = {maker: [] for maker in makers}, {maker: set() for maker in makers}
    for maker, model, _numbers in ours:
        if maker in makers:
            if key(model) not in prefixes[maker]:
                prefixes[maker].append(key(model))
            known[maker].add(key(model))
    for brand, model in (*listed(decoder), *(pair for path in (speed, *names) for pair in other_names(path))):
        maker = maker_of(brand)
        if maker and key(model, brand) not in newer.get(maker, ()):
            known[maker].add(key(model, brand))
    cameras = {}

    def entry(maker, model):
        return cameras.setdefault(maker, {}).setdefault(key(model), {'name': model})

    have = {(maker, model) for maker, model, _numbers in ours}
    for maker, model, numbers in theirs:
        if (maker, model) not in have and key(model) in newer.get(maker, ()) and len(numbers) == 9:
            entry(maker, model).update(matrix=numbers, level='usable')
    for maker, model, numbers in others:
        name = key(model)
        if name in newer.get(maker, ()) and 'matrix' not in cameras.get(maker, {}).get(name, {}):
            entry(maker, model).update(matrix=numbers, level='usable', source='rawspeed')
    for maker, models in RENEWED.items():
        for model, name in models.items():
            entry(maker, model).update(matrix=next(n for m, other, n in theirs if m == maker and other == name),
                                       level='usable')
    for maker, models in BORROW.items():
        for model, lender in models.items():
            entry(maker, model).update(borrow=lender, level='borrowed')
    for maker, models in SEEN.items():
        for model in models:
            entry(maker, model)['level'] = 'verified'
    for maker, models in BLACK.items():
        for model, level in models.items():
            entry(maker, model)['black'] = level
    for maker, models in AREA.items():
        for model, sizes in models.items():
            if key(model) in known[maker]:      # a camera the decoder knows, but for its margin
                entry(maker, model).update(matrix='libraw', level='verified')
            entry(maker, model)['area'] = sizes
    renewed = {maker: {key(model) for model in models} for maker, models in RENEWED.items()}
    for maker, items in cameras.items():        # nothing of a camera the decoder knows changes that is not meant to
        assert not {name for name, item in items.items() if item.get('matrix') != 'libraw'} & known[maker] - renewed.get(
            maker, set()), maker
    averages = {maker: mean([n for m, model, n in (*ours, *theirs) if m == maker and len(n) == 9 and any(n)
                             and re.search(pattern, model)]) for maker, pattern in RECENT.items()}
    averages['*'] = mean(list(averages.values()))
    return {
        'format': FORMAT, 'version': VERSION,
        'source': 'Colour matrices from Adobe DNG Converter, as in the tables of LibRaw (0.22.2 and commit '
                  'a8f6488f4403ea3bd8d7ec6b16e904b2e82b89b3) and, where marked, rawspeed (data/cameras.xml, develop, '
                  '2026-12-27); written by scripts/make_camera_data.py',
        'cameras': {maker: dict(sorted(items.items())) for maker, items in sorted(cameras.items())},
        'averages': averages, 'blacks': BLACKS, 'packings': PACKINGS,
        'prefixes': {maker: items for maker, items in sorted(prefixes.items())},
        'known': {maker: sorted(items) for maker, items in sorted(known.items())}}


def dump(value):
    """JSON with one line a camera or a list: readable, and a change shows as the line it is."""
    lines = ['{']
    for index, (name, item) in enumerate(value.items()):
        end = ',' if index < len(value) - 1 else ''
        if isinstance(item, dict) and name != 'blacks' and name != 'packings':
            lines.append(f' {json.dumps(name)}: {{')
            for place, (inner, content) in enumerate(item.items()):
                comma = ',' if place < len(item) - 1 else ''
                if name == 'cameras':
                    lines.append(f'  {json.dumps(inner)}: {{')
                    lines += [f'   {json.dumps(k)}: {json.dumps(v)}{"," if n < len(content) - 1 else ""}'
                              for n, (k, v) in enumerate(content.items())]
                    lines.append(f'  }}{comma}')
                else:
                    lines.append(f'  {json.dumps(inner)}: {json.dumps(content, separators=(",", ":"))}{comma}')
            lines.append(f' }}{end}')
        else:
            lines.append(f' {json.dumps(name)}: {json.dumps(item)}{end}')
    return '\n'.join([*lines, '}', ''])


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--decoder', type=Path, required=True)
    parser.add_argument('--later', type=Path, required=True)
    parser.add_argument('--rawspeed', type=Path, required=True)
    parser.add_argument('--names', type=Path, nargs='*', default=())
    parser.add_argument('--output', type=Path, default=DATA)
    options = parser.parse_args()
    text = dump(make(options.decoder, options.later, options.rawspeed, options.names))
    json.loads(text)
    options.output.write_text(text, encoding='utf-8', newline='\n')
    print(options.output, len(text), 'bytes')
