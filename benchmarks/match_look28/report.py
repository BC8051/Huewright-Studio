"""Tables from a results/NAME.json:   python report.py results/A.json [results/B.json]   (two files: side by side)"""
import json
import sys
from collections import Counter, defaultdict

import numpy as np

REGIONS = ('all', 'shadows', 'midtones', 'highlights', 'neutrals', 'saturated')
HUES = ('sat_red', 'sat_yellow', 'sat_green', 'sat_cyan', 'sat_blue', 'sat_magenta')
ORDER = {'scene': 0, 'distribution': 1, 'aligned': 2, 'precise': 9}


def _mean(values):
    values = [v for v in values if v is not None]
    return float(np.mean(values)) if values else None


def _f(value, width=6, digits=0):
    return ' ' * (width - 1) + '-' if value is None else f'{value:{width}.{digits}f}'


def _get(row, region, field):
    return row.get('scores', {}).get(region, {}).get(field)


def _keys(rows, *names):
    seen = []
    for row in rows:
        key = tuple(row[n] for n in names)
        if key not in seen:
            seen.append(key)
    return sorted(seen, key=lambda k: tuple(ORDER.get(v, 5) if i == 0 else 0 for i, v in enumerate(k)))


def summary(rows):
    """{(mode, strength, case): {...}} over the looks other than identity."""
    out = {}
    real = [r for r in rows if r['look'] != 'identity']
    for mode, strength, case in _keys([r for r in real if r['status'] in ('ok', 'same-scene-paired', 'identity')
                                       and 'drift' not in r], 'mode', 'strength', 'case'):
        sel = [r for r in real if (r['mode'], r['strength'], r['case']) == (mode, strength, case) and 'scores' in r]
        asked = [r for r in real if (r['mode'], r['case']) == (mode, case) and r['strength'] in (strength, '-')]
        entry = dict(n=len(sel), refused=sum('scores' not in r for r in asked))
        for region in REGIONS:
            entry[region] = _mean([_get(r, region, 'share') for r in sel])
        entry['closed'] = _mean([_get(r, 'all', 'closed') for r in sel])
        entry['de'] = _mean([_get(r, 'all', 'de') for r in sel])
        entry['need'] = _mean([_get(r, 'all', 'need') for r in sel])
        shares = [_get(r, 'all', 'share') for r in sel if _get(r, 'all', 'share') is not None]
        entry['weak'] = 100 * float(np.mean(np.array(shares) < 50)) if shares else None
        out[(mode, strength, case)] = entry
    return out


def text(data):
    rows, info = data['rows'], data['info']
    lines = []
    add = lines.append
    add(f"== commit {info['commit']}{' (uncommitted changes)' if info['dirty'] else ''} · default mode {info['default_mode']} · "
        f"defaults tone/chroma/skin {info['defaults']['tone']}/{info['defaults']['chroma']}/{info['defaults']['skin']} · "
        f"photos {len({r['photo'] for r in rows})} · looks {len({r['look'] for r in rows}) - 1} + identity")
    add('\n[1] Share of the known look that arrived, % (mean over photos x looks; 100 = all of it, 0 = nothing)')
    add('mode          strength      case    n  ref |   all  shad   mid  high  neut   sat | closed  dE00->ideal (untouched) | <50%')
    for (mode, strength, case), e in summary(rows).items():
        if strength in ('default x2',):
            continue
        add(f"{mode:13s} {strength:13s} {case:6s}{e['n']:4d}{e['refused']:5d} |" +
            ''.join(_f(e[r]) for r in REGIONS) + f" | {_f(e['closed'])}  {_f(e['de'], 6, 1)}      ({_f(e['need'], 5, 1)})"
            f"       | {_f(e['weak'], 4)}")
    add('    ref = references the mode refused (an error message instead of a result); <50% = part of the runs in which less than half arrived')

    add('\n[2] Share per look, % (all pixels), strength default / full')
    modes = [m for m in info['modes']]
    head = 'look              case   |' + ''.join(f'{m[:12]:>15s}' for m in modes) + '        precise'
    add(head)
    looks = [l for l in dict.fromkeys(r['look'] for r in rows) if l != 'identity']
    for look in looks:
        for case in ('same', 'crop', 'other'):
            cells = []
            for mode in modes:
                pair = []
                for strength in ('default', 'full'):
                    pair.append(_mean([_get(r, 'all', 'share') for r in rows if (r['look'], r['case'], r['mode'], r['strength'])
                                       == (look, case, mode, strength)]))
                cells.append(f"{_f(pair[0], 6)} /{_f(pair[1], 5)}  " if pair[0] is not None else '      refused  ')
            precise = [r for r in rows if (r['look'], r['case'], r['mode']) == (look, case, 'precise')]
            paired = [r for r in precise if r['status'] == 'same-scene-paired']
            cell = (f"{_f(_mean([_get(r, 'all', 'share') for r in paired]), 6)} ({len(paired)}/{len(precise)} paired)"
                    if precise else '')
            add(f'{look:17s} {case:6s} |' + ''.join(cells) + cell)

    add('\n[3] Identity: the reference has NO look. dE00 the program moved the photo (mean / 95th pct of the per-photo means)')
    add('    same = the photo itself, crop = another crop of it (both must stay near 0); other = an unedited different photo (information)')
    ident = [r for r in rows if r['look'] == 'identity' and 'drift' not in r]
    for mode, strength, case in _keys([r for r in ident if 'scores' in r], 'mode', 'strength', 'case'):
        sel = [_get(r, 'all', 'moved') for r in ident if (r['mode'], r['strength'], r['case']) == (mode, strength, case)
               and 'scores' in r]
        refused = sum((r['mode'], r['case']) == (mode, case) and 'scores' not in r and r['strength'] in ('-', strength)
                      for r in ident)
        add(f'{mode:13s} {strength:13s} {case:6s} moved {_f(_mean(sel), 6, 2)}  max {_f(max(sel), 6, 2)}   (n {len(sel)}, refused {refused})')

    add('\n[4] Applied twice at the default strength (result becomes the original, same reference again)')
    add('mode          case   | drift dE00 2nd-1st | share after 1st -> after 2nd')
    for mode, case in _keys([r for r in rows if 'drift' in r], 'mode', 'case'):
        sel = [r for r in rows if 'drift' in r and (r['mode'], r['case']) == (mode, case) and r['look'] != 'identity']
        first = [r for r in rows if (r['mode'], r['case'], r['strength']) == (mode, case, 'default') and r['look'] != 'identity']
        ident2 = [r['drift'] for r in rows if 'drift' in r and (r['mode'], r['case']) == (mode, case) and r['look'] == 'identity']
        add(f"{mode:13s} {case:6s} | {_f(_mean([r['drift'] for r in sel]), 8, 2)}           | "
            f"{_f(_mean([_get(r, 'all', 'share') for r in first]))} -> {_f(_mean([_get(r, 'all', 'share') for r in sel]))}"
            f"      (identity reference: drift {_f(_mean(ident2), 5, 2)})")

    skin = [r for r in rows if 'skin' in r.get('scores', {})]
    if skin:
        add('\n[5] Skin on the portraits (skin-coloured pixels inside the person matte): dE00')
        add('mode          strength      case   | look moves skin by | program moved skin | left to ideal | share % || unedited other photo as reference: skin moved')
        for mode, strength, case in _keys(skin, 'mode', 'strength', 'case'):
            sel = [r for r in skin if (r['mode'], r['strength'], r['case']) == (mode, strength, case)]
            real = [r for r in sel if r['look'] != 'identity']
            ident = [r for r in sel if r['look'] == 'identity']
            add(f"{mode:13s} {strength:13s} {case:6s} | {_f(_mean([_get(r, 'skin', 'need') for r in real]), 10, 1)}         |"
                f" {_f(_mean([_get(r, 'skin', 'moved') for r in real]), 10, 1)}         | {_f(_mean([_get(r, 'skin', 'de') for r in real]), 8, 1)}      |"
                f" {_f(_mean([_get(r, 'skin', 'share') for r in real]), 6)}  || {_f(_mean([_get(r, 'skin', 'moved') for r in ident]), 6, 2)}")

    add('\n[6] Saturated colours by hue, share % (default strength, case other / same)')
    add('mode          |' + ''.join(f'{h[4:]:>14s}' for h in HUES))
    for mode in modes:
        cells = []
        for hue in HUES:
            pair = [_mean([_get(r, hue, 'share') for r in rows if (r['mode'], r['strength'], r['case']) == (mode, 'default', case)
                           and r['look'] != 'identity']) for case in ('other', 'same')]
            cells.append(f'{_f(pair[0], 6)} /{_f(pair[1], 5)} ')
        add(f'{mode:13s} |' + ''.join(cells))

    add('\n[7] Same-photo precise route (the research checkbox): what it decided')
    for case in ('same', 'crop'):
        for kind in ('look', 'identity'):
            sel = [r for r in rows if r['mode'] == 'precise' and r['case'] == case and (r['look'] == 'identity') == (kind == 'identity')]
            add(f"{case:5s} reference with {'a look ' if kind == 'look' else 'no look'}: " +
                ', '.join(f'{k} {v}' for k, v in Counter(r['status'][:60] for r in sel).most_common()))

    add('\n[8] Time of one analysis (fit) on a 768 px photo, seconds: median / worst')
    for mode in modes + ['precise']:
        sel = [r['seconds'] for r in rows if r['mode'] == mode and r['strength'] in ('default', 'own', '-') and r['seconds']]
        if sel:
            add(f'{mode:13s} {np.median(sel):6.3f} / {max(sel):6.3f}')

    refused = Counter((r['mode'], r['case'], r['status'][:90]) for r in rows if 'scores' not in r and r['mode'] != 'precise')
    if refused:
        add('\n[9] Refusals and errors')
        for (mode, case, status), count in sorted(refused.items(), key=lambda kv: -kv[1]):
            add(f'{count:5d}  {mode:13s} {case:6s} {status}')
    return '\n'.join(lines)


def restrict(data, other):
    """The rows of `data` for the photos and looks that `other` has too (a quick run against the full baseline)."""
    photos, looks = {r['photo'] for r in other['rows']}, {r['look'] for r in other['rows']}
    return dict(info=data['info'], rows=[r for r in data['rows'] if r['photo'] in photos and r['look'] in looks])


def _ident(rows, mode, strength, case, region='all'):
    return _mean([_get(r, region, 'moved') for r in rows if r['look'] == 'identity' and 'drift' not in r
                  and (r['mode'], r['strength'], r['case']) == (mode, strength, case)])


def compare(a, b):
    a, b = restrict(a, b), restrict(b, a)
    sa, sb = summary(a['rows']), summary(b['rows'])
    lines = [f"before = {a['info']['commit']}   after = {b['info']['commit']}   (share of the look, % ; dE00 to the ideal)",
             'mode          strength      case   |  all before -> after | shad | mid | high | neut | sat | dE before -> after']
    for key in sb:
        e, p = sb[key], sa.get(key)
        def pair(field, digits=0):
            return f"{_f(p[field] if p else None, 5, digits)} ->{_f(e[field], 5, digits)}"
        lines.append(f'{key[0]:13s} {key[1]:13s} {key[2]:6s} | {pair("all")} | {pair("shadows")} | {pair("midtones")} | '
                     f'{pair("highlights")} | {pair("neutrals")} | {pair("saturated")} | {pair("de", 1)}')
    lines.append('')
    lines.append('identity reference: dE00 moved (same / crop / other)  and skin moved by an unedited other photo, before -> after')
    for mode, strength in dict.fromkeys((k[0], k[1]) for k in sb):
        if strength not in ('default', 'full'):
            continue
        cells = ['%s ->%s' % (_f(_ident(a['rows'], mode, strength, case), 5, 2), _f(_ident(b['rows'], mode, strength, case), 5, 2))
                 for case in ('same', 'crop', 'other')]
        skin = '%s ->%s' % (_f(_ident(a['rows'], mode, strength, 'other', 'skin'), 5, 2), _f(_ident(b['rows'], mode, strength, 'other', 'skin'), 5, 2))
        lines.append(f'{mode:13s} {strength:13s} | ' + ' | '.join(cells) + ' || skin ' + skin)
    lines.append('')
    lines.append('applied twice (default strength): drift dE00, before -> after')
    for mode, case in _keys([r for r in b['rows'] if 'drift' in r], 'mode', 'case'):
        def drift(rows, identity):
            return _mean([r['drift'] for r in rows if 'drift' in r and (r['mode'], r['case']) == (mode, case)
                          and (r['look'] == 'identity') == identity])
        lines.append(f"{mode:13s} {case:6s} | looks {_f(drift(a['rows'], False), 5, 2)} ->{_f(drift(b['rows'], False), 5, 2)}"
                     f" | identity {_f(drift(a['rows'], True), 5, 2)} ->{_f(drift(b['rows'], True), 5, 2)}")
    return '\n'.join(lines)


if __name__ == '__main__':
    loaded = [json.load(open(p)) for p in sys.argv[1:]]
    print(text(loaded[0]) if len(loaded) == 1 else compare(*loaded))
