"""Does `fuji_settings` read what ExifTool reads?

    python compare.py <exiftool> [photo...]

First every number the two know: a JPEG is made for each, ExifTool prints what it means, and both have to say the same. Then the photos
that are given. ExifTool is a program of its own; it is neither shipped nor needed otherwise."""
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from test_capture_info32 import LONG_SIGNED, SHORT, directory, jpeg_of, tiff  # noqa: E402
from tone_relay import fuji_settings as fuji  # noqa: E402


def photo(tags):
    return jpeg_of(tiff('FUJIFILM', 'X-T5', note=lambda at: b'FUJIFILM\x0c\0\0\0' + directory(tags, 12)))


def told(exiftool, paths):
    """{path: ExifTool's tags of the maker's note, as it prints them}"""
    out = subprocess.run(['perl', exiftool, '-j', '-FujiFilm:all', *map(str, paths)], capture_output=True, text=True, check=False).stdout
    return {Path(item['SourceFile']): item for item in json.loads(out)}


def number(text):
    found = re.match(r'[-+]?\d+(\.\d+)?', str(text))
    return float(found[0]) if found else None


FILM_WORDS = {'provia': 'Provia', 'studio': 'F1/Studio Portrait', 'studio-a': 'F1a/', 'astia': 'Astia', 'studio-c': 'F1c/', 'velvia': 'F2/Fujichrome (Velvia)',
              'studio-ex': 'F3/', 'velvia-f4': 'F4/Velvia', 'pro-neg-std': 'Pro Neg. Std', 'pro-neg-hi': 'Pro Neg. Hi', 'classic-chrome': 'Classic Chrome',
              'eterna': 'Eterna', 'classic-neg': 'Classic Negative', 'bleach-bypass': 'Bleach Bypass', 'nostalgic-neg': 'Nostalgic Neg', 'reala': 'Reala ACE',
              'forte-chrome': 'Forte Chrome'}
GREY_WORDS = {'mono': 'None (B&W)', 'mono-r': 'B&W Red Filter', 'mono-ye': 'B&W Yellow Filter', 'mono-g': 'B&W Green Filter', 'sepia': 'B&W Sepia',
              'acros': 'Acros', 'acros-r': 'Acros Red Filter', 'acros-ye': 'Acros Yellow Filter', 'acros-g': 'Acros Green Filter'}
WORD = {fuji.OFF: 'Off', fuji.WEAK: 'Weak', fuji.STRONG: 'Strong', fuji.SMALL: 'Small', fuji.LARGE: 'Large'}
BALANCES = {'自動': 'Auto', '自動（白色優先）': 'Auto (white priority)', '自動（氛圍優先）': 'Auto (ambiance priority)', '日光': 'Daylight', '陰天': 'Cloudy',
            '日光螢光燈': 'Daylight Fluorescent', '晝白色螢光燈': 'Day White Fluorescent', '白色螢光燈': 'White Fluorescent', '暖白色螢光燈': 'Warm White Fluorescent',
            '居家暖白色螢光燈': 'Living Room Warm White Fluorescent', '白熾燈': 'Incandescent', '閃光燈': 'Flash', '水中': 'Underwater', '自訂 1': 'Custom', '自訂 2': 'Custom2',
            '自訂 3': 'Custom3', '自訂 4': 'Custom4', '自訂 5': 'Custom5', '色溫': 'Kelvin'}


def differences(mine, theirs):
    """What the two do not agree on, for one photo."""
    wrong = []

    def same(name, value, expected):
        if value != expected:
            wrong.append((name, value, expected))
    kind, film = theirs.get('Saturation'), theirs.get('FilmMode')
    grey = next((key for key, word in GREY_WORDS.items() if word == kind), None)
    same('film', mine.film, grey or next((key for key, word in FILM_WORDS.items() if film and (word == film or word in film and word not in ('F4/Velvia',))), None))
    for name, tag in (('sharpness', 'Sharpness'), ('noise', 'NoiseReduction'), ('clarity', 'Clarity'), ('highlight', 'HighlightTone'), ('shadow', 'ShadowTone')):
        same(name, getattr(mine, name), number(theirs[tag]) if tag in theirs else None)
    same('colour', mine.colour, number(kind) if kind is not None and not grey else None)
    for name, tag in (('chrome', 'ColorChromeEffect'), ('chrome_blue', 'ColorChromeFXBlue'), ('smooth_skin', 'SmoothSkinEffect')):
        same(name, WORD.get(getattr(mine, name)), theirs.get(tag))
    rough, size = theirs.get('GrainEffectRoughness'), theirs.get('GrainEffectSize')
    parts = None if rough is None else tuple(str(rough).split('/'))
    if parts and parts != ('Off',) and size in ('Small', 'Large'):
        parts = parts[0], size
    same('grain', mine.grain and tuple(WORD[part] for part in mine.grain), parts)
    same('balance', BALANCES.get(mine.balance), theirs.get('WhiteBalance'))
    if theirs.get('WhiteBalance') == 'Kelvin':
        same('kelvin', mine.kelvin, theirs.get('ColorTemperature'))
    if 'WhiteBalanceFineTune' in theirs:
        red, blue = (int(part) for part in re.findall(r'[-+]\d+', theirs['WhiteBalanceFineTune']))
        same('shift', mine.shift, (red, blue) if max(abs(red), abs(blue)) <= 9 else (red / 20, blue / 20))
    level = theirs.get('DRangePriorityFixed') or theirs.get('DRangePriorityAuto')
    same('priority', WORD.get(mine.priority, mine.priority), level if 'DRangePriority' in theirs else None)
    if not mine.priority:
        standard = {'Standard (100%)': 100, 'Wide1 (230%)': 230, 'Wide2 (400%)': 400}.get(theirs.get('DynamicRangeSetting'))
        automatic = theirs.get('AutoDynamicRange')
        same('range', mine.range, theirs.get('DevelopmentDynamicRange') or (automatic and int(automatic.rstrip('%'))) or standard)
    return wrong


def every_number():
    """{name: tags}: a photo for each number, those that nobody knows among them."""
    made = {}
    tables = ((0x1401, SHORT, [*fuji._FILM, 0xd00]), (0x1003, SHORT, [*fuji._GREY, *fuji._COLOUR]), (0x1001, SHORT, fuji._SHARPNESS), (0x100e, SHORT, fuji._NOISE),
              (0x1002, SHORT, fuji._BALANCE), (0x1048, LONG_SIGNED, fuji._EFFECT), (0x104e, LONG_SIGNED, fuji._EFFECT), (0x104a, LONG_SIGNED, fuji._EFFECT),
              (0x1047, LONG_SIGNED, fuji._GRAIN), (0x100f, LONG_SIGNED, range(-5000, 5001, 1000)), (0x1040, LONG_SIGNED, range(-64, 33, 8)),
              (0x1041, LONG_SIGNED, range(-64, 33, 8)), (0x1403, SHORT, (100, 200, 400, 800)), (0x140b, SHORT, (100, 200, 400)), (0x1402, SHORT, (0x100, 0x200, 0x201)))
    for tag, kind, values in tables:
        for value in values:
            made[f'{tag:04x}-{value}'] = {tag: (kind, (value,))}
    for size in (16, 32):
        for rough in (32, 64):
            made[f'grain-{rough}-{size}'] = {0x1047: (LONG_SIGNED, (rough,)), 0x104c: (SHORT, (size,))}
    for red, blue in ((0, 0), (3, -5), (-9, 9), (20, -40), (-180, 180), (0, 100)):
        made[f'shift-{red}-{blue}'] = {0x1002: (SHORT, (0,)), 0x100a: (LONG_SIGNED, (red, blue))}
    made['kelvin'] = {0x1002: (SHORT, (0xff0,)), 0x1005: (SHORT, (5600,))}
    for tag, level in ((0x1444, 1), (0x1444, 2), (0x1444, 3), (0x1445, 1), (0x1445, 2)):
        made[f'priority-{tag:x}-{level}'] = {0x1443: (SHORT, (tag - 0x1444,)), tag: (SHORT, (level,))}
    return made


def main(exiftool, photos):
    failed = 0
    with TemporaryDirectory() as folder:
        names = every_number()
        paths = {}
        for index, (name, tags) in enumerate(names.items()):
            paths[Path(folder) / f'{index:03d}.jpg'] = name
            (Path(folder) / f'{index:03d}.jpg').write_bytes(photo(tags))
        theirs = told(exiftool, paths)
        for path, name in paths.items():
            for difference in differences(fuji.read(path) or fuji.Settings(), theirs[path]):
                failed += 1
                print(name, difference)
        print(f'{len(paths)} numbers, {failed} differ')
    if photos:
        theirs = told(exiftool, photos)
        for path in map(Path, photos):
            wrong = differences(fuji.read(path) or fuji.Settings(), theirs[path])
            failed += len(wrong)
            print(path.name, 'the same' if not wrong else wrong, ' | '.join(f'{title} {" ".join(part if isinstance(part, str) else " ".join(part) for part in parts)}' for title, parts, _ in fuji.rows(fuji.read(path))))
    return failed


if __name__ == '__main__':
    sys.exit(bool(main(sys.argv[1], sys.argv[2:])))
