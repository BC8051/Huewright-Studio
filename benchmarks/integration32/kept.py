"""What the program keeps beside the catalog, damaged: colour templates, skies, the stored export versions, the choices of the card import, the rules for new photos.

    PYTHONPATH=. python benchmarks/integration32/kept.py [number of each=1000]

One of several files or entries is damaged (damaged.py: bits, cuts, values that cannot be): nothing may crash, and the others are there and are what they were."""
import json
import logging
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from damaged import ODD, Report, _places, _put
from tone_relay import card_import, colour_template, export_presets, file_names, open_rules, sky_store
from tone_relay.social_layout import Frame


def damage(text, rng):
    data = bytearray(text)
    how = ('bits', 'cut', 'other', 'value', 'value', 'value')[rng.integers(6)]
    if how == 'bits':
        for _ in range(rng.integers(1, 4)):
            data[rng.integers(len(data))] ^= 1 << int(rng.integers(8))
    elif how == 'cut':
        data = data[:rng.integers(len(data))]
    elif how == 'other':
        data = [b'', b'null', b'[]', b'{}', b'[' * 200_000, b'"x"', b'\xff\xfe', b'1e999', b'{"parts": {}}', bytes(300)][rng.integers(10)]
    else:
        whole = json.loads(text)
        places = [path for path in _places(whole) if path]
        for _ in range(rng.integers(1, 4)):
            try:
                _put(whole, places[rng.integers(len(places))], ODD[rng.integers(len(ODD))], rng)
            except (KeyError, IndexError, TypeError):
                pass
        data = json.dumps(whole).encode('utf-8', 'surrogatepass')
    return how, bytes(data)


def templates(root, number, report):
    rng, store = np.random.default_rng(1), colour_template.Templates(root / 'templates')
    light = np.linspace(.1, .9, len(colour_template.QUANTILES))
    for index in range(3):
        colours = colour_template.Colours(light, rng.uniform(-.1, .1, (len(colour_template.TONES), 2)), np.tile(np.diag([.01, .02]), (len(colour_template.TONES), 1, 1)))
        store.save(colour_template.Template(f't{index}', {'hair': colours, 'clothes': colour_template.Palette(np.array([[.5, .1, .1], [.7, 0, .05]]), np.array([.4, .6]))}))
    first = store.all()[0]
    file = store._file(first[1])
    good = file.read_bytes()
    for index in range(number):
        how, data = damage(good, np.random.default_rng(index))
        file.write_bytes(data)
        try:
            found, problems = store.all()
            for one in found:
                colour_template.write(one)
        except Exception:                       # noqa: BLE001
            report.crash('templates', how, f'seed {index}')
            continue
        report.check('templates: the others are there', {first[0].id, first[2].id} <= {one.id for one in found} and len(found) + len(problems) == 3)
        report[f'templates: {"read" if len(found) == 3 else "left out, and said"}'] += 1


def skies(root, number, report):
    with patch.object(sky_store, 'folder', lambda: root / 'skies'), patch('tone_relay.scene.model_file', lambda: None):
        kept = []
        for index in range(3):
            file = root / f'sky{index}.png'
            Image.fromarray(np.random.default_rng(index).integers(0, 255, (700, 900, 3), np.uint8)).save(file)
            kept.append(sky_store.add(file))
        about = root / 'skies' / f'{kept[1].photo}.json'
        good, picture = about.read_bytes(), about.with_suffix('.jpg').read_bytes()
        for index in range(number):
            rng = np.random.default_rng(index)
            how, data = damage(good, rng)
            sky_store._HELD.clear()
            about.write_bytes(data)
            if index % 5 == 0:
                about.write_bytes(good)
                how, broken = 'picture', bytearray(picture)
                broken[rng.integers(len(broken))] ^= 16
                about.with_suffix('.jpg').write_bytes(broken)
            try:
                found = {one.photo for one in sky_store.listed()}
                try:
                    sky_store.load(kept[1].edit())
                    report['skies: read'] += 1
                    report.check('skies: a damaged picture is not used', how != 'picture', f'seed {index}')
                except sky_store.SkyError:
                    report['skies: said that it is not there'] += 1
                    if index % 40 == 0:         # (the same file is added again)
                        sky_store.add(root / 'sky1.png')
                        sky_store.load(kept[1].edit())
                        report['skies: there again after it was added again'] += 1
            except Exception:                   # noqa: BLE001
                report.crash('skies', how, f'seed {index}')
            else:
                report.check('skies: the others are there', {kept[0].photo, kept[2].photo} <= found, f'seed {index}')
            about.with_suffix('.jpg').write_bytes(picture)


def settings(number, report):
    presets = (*export_presets.BUILT_IN, export_presets.copy_of(export_presets.BUILT_IN[1], 'mine'))
    presets = (*presets, export_presets.replace(presets[1], key='f', frame=Frame(.05), watermark={'text': 'x'}, space=sorted(export_presets.SPACES)[0]))
    rule = open_rules.Rule('r', denoise=20)
    choice = card_import.Choice(Path('/card'), Path('/photos'), role='r')
    kinds = {'export versions': (export_presets.to_json(presets), export_presets.from_json, lambda found: [one.formats() for one in found if one.known] and export_presets.to_json(found)),
             'a rule for new photos': (open_rules.rule_text(rule), open_rules.read_rule, open_rules.rule_text),
             'a rule for names': (json.dumps(presets[1].rule.to_data()), file_names.NameRule.from_json, lambda found: found.to_data()),
             'choices of the card import': (choice.to_json(), lambda text: card_import.Choice.from_json(text, Path('/card')), lambda found: found.to_json())}
    for name, (good, read, use) in kinds.items():
        for index in range(number):
            how, data = damage(good.encode(), np.random.default_rng(index))
            try:
                found = read(data.decode('utf-8', 'replace'))
                report[f'{name}: {"none" if found is None else "read"}'] += 1
                if found is not None:
                    use(found)
            except Exception:                   # noqa: BLE001
                report.crash(name, how, f'seed {index}')


def main(number=1000):
    report = Report()
    with TemporaryDirectory() as folder:
        templates(Path(folder), int(number), report)
        skies(Path(folder), int(number), report)
    settings(int(number), report)
    report.tell()


if __name__ == '__main__':
    logging.disable(logging.CRITICAL)
    main(*sys.argv[1:])
