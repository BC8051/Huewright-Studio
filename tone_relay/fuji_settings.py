"""What a Fujifilm camera was set to when the photo was taken (3.2): film simulation, grain, colour, tone, white balance.

    found = fuji_settings.cached(path)          # `Settings`, or None: no photo of a Fujifilm camera, or it says nothing of it
    found.film                                  # 'velvia': a key of `FILMS`
    fuji_settings.rows(found)                   # [('軟片模擬', ('Velvia／鮮艷',), 'FILM SIMULATION'), ...] as the window shows them

Read from the camera's own note in a RAF or in a JPEG of the camera; the numbers and what they mean are those of ExifTool's table
(FujiFilm.pm, 13.71), and benchmarks/fuji_settings32/compare.py holds every one of them against ExifTool. **Nothing is guessed**: a tag
that is not there, or has a number the table does not know, leaves its row out.

These settings made the camera's JPEG. They are only shown; nothing in the development of the RAW goes by them. The words are the ones of
Fujifilm's manuals; a name whose Chinese form no manual at hand has stays as the camera writes it.

Like `capture_info`, whose memory and rules it shares: `read` and `cached` look into the file and belong on a worker, `remembered` does
not; none of them raises.
"""
from collections import OrderedDict
from dataclasses import dataclass
import os
import stat
from threading import Lock

from .capture_info import _FAILURES, KEPT, _opened, _Reader
from .eyes_camera import _note, _quietly

FILMS = {'provia': 'PROVIA／標準', 'velvia': 'Velvia／鮮艷', 'astia': 'ASTIA／柔和', 'classic-chrome': 'CLASSIC CHROME', 'reala': 'REALA ACE',
         'pro-neg-hi': 'PRO Neg. Hi', 'pro-neg-std': 'PRO Neg. Std', 'classic-neg': 'CLASSIC Neg.', 'nostalgic-neg': 'NOSTALGIC Neg.', 'eterna': 'ETERNA/CINEMA',
         'bleach-bypass': 'ETERNA BLEACH BYPASS', 'forte-chrome': 'Forte Chrome',
         'acros': 'ACROS', 'acros-ye': 'ACROS＋黃濾鏡', 'acros-r': 'ACROS＋紅濾鏡', 'acros-g': 'ACROS＋綠濾鏡',
         'mono': '黑白', 'mono-ye': '黑白＋黃濾鏡', 'mono-r': '黑白＋紅濾鏡', 'mono-g': '黑白＋綠濾鏡', 'sepia': '棕褐色',
         # the simulations of the FinePix cameras, by the names their menus had
         'studio': 'F1/Studio Portrait', 'studio-a': 'F1a/Studio Portrait', 'studio-c': 'F1c/Studio Portrait', 'studio-ex': 'F3/Studio Portrait Ex', 'velvia-f4': 'F4/Velvia'}
_FILM = {0x000: 'provia', 0x100: 'studio', 0x110: 'studio-a', 0x120: 'astia', 0x130: 'studio-c', 0x200: 'velvia', 0x300: 'studio-ex', 0x400: 'velvia-f4',
         0x500: 'pro-neg-std', 0x501: 'pro-neg-hi', 0x600: 'classic-chrome', 0x700: 'eterna', 0x800: 'classic-neg', 0x900: 'bleach-bypass',
         0xa00: 'nostalgic-neg', 0xb00: 'reala', 0xc00: 'forte-chrome'}
# Black and white is no film mode to the camera but a kind of saturation; the film mode is not written then.
_GREY = {0x300: 'mono', 0x301: 'mono-r', 0x302: 'mono-ye', 0x303: 'mono-g', 0x310: 'sepia', 0x500: 'acros', 0x501: 'acros-r', 0x502: 'acros-ye', 0x503: 'acros-g'}
_COLOUR = {0x000: 0, 0x080: 1, 0x100: 2, 0x0c0: 3, 0x0e0: 4, 0x180: -1, 0x400: -2, 0x4c0: -3, 0x4e0: -4}
_SHARPNESS = {0x00: -4, 0x01: -3, 0x02: -2, 0x82: -1, 0x03: 0, 0x84: 1, 0x04: 2, 0x05: 3, 0x06: 4}
_NOISE = {0x000: 0, 0x180: 1, 0x100: 2, 0x1c0: 3, 0x1e0: 4, 0x280: -1, 0x200: -2, 0x2c0: -3, 0x2e0: -4}
OFF, WEAK, STRONG, SMALL, LARGE = '關', '弱', '強', '小顆粒', '大顆粒'
_EFFECT = {0: OFF, 32: WEAK, 64: STRONG}
_GRAIN = {0: (OFF,), 16: (WEAK, SMALL), 32: (WEAK,), 48: (STRONG, SMALL), 64: (STRONG,)}
_BALANCE = {0x000: '自動', 0x001: '自動（白色優先）', 0x002: '自動（氛圍優先）', 0x100: '日光', 0x200: '陰天', 0x300: '日光螢光燈', 0x301: '晝白色螢光燈', 0x302: '白色螢光燈',
            0x303: '暖白色螢光燈', 0x304: '居家暖白色螢光燈', 0x400: '白熾燈', 0x500: '閃光燈', 0x600: '水中', 0xf00: '自訂 1', 0xf01: '自訂 2', 0xf02: '自訂 3', 0xf03: '自訂 4',
            0xf04: '自訂 5', 0xff0: '色溫'}
_PRIORITY = {1: WEAK, 2: STRONG, 3: 'Plus'}


@dataclass(frozen=True)
class Settings:
    """None where the camera did not write it (or something nobody knows)."""
    film: str | None = None                 # a key of `FILMS`
    toning: tuple | None = None             # black and white only: (warm above 0, cool below; green above 0, magenta below)
    grain: tuple | None = None              # ('弱', '小顆粒'), ('關',)
    chrome: str | None = None               # '關', '弱', '強'
    chrome_blue: str | None = None
    smooth_skin: str | None = None
    range: int | None = None                # per cent: 100, 200, 400
    range_auto: bool = False                # the camera chose it
    priority: str | None = None             # D range priority, which takes the place of range and tone curve
    highlight: float | None = None
    shadow: float | None = None
    colour: int | None = None
    sharpness: int | None = None
    noise: int | None = None
    clarity: int | None = None
    balance: str | None = None              # the white balance the camera was set to
    kelvin: int | None = None
    shift: tuple | None = None              # (red, blue), in the steps of the menu


def _shift(red, blue):
    """In steps of the menu, -9 to 9. The newer cameras write 20 for each of them."""
    if max(abs(red), abs(blue)) <= 9:
        return red, blue
    return (red // 20, blue // 20) if not red % 20 and not blue % 20 and max(abs(red), abs(blue)) <= 180 else None


def _signed(value):
    """An `int8s` that stands in a field of another kind."""
    value &= 0xff
    return value - 256 if value > 127 else value


def _of(note):
    first = lambda tag: next(iter(note.numbers(tag)), None)
    kind = first(0x1003)
    film = _GREY.get(kind) or _FILM.get(first(0x1401))
    grain = _GRAIN.get(first(0x1047))
    size = {16: SMALL, 32: LARGE}.get(first(0x104c))
    if grain and grain != (OFF,) and size:
        grain = grain[0], size
    highlight, shadow = (None if value is None or abs(value) > 128 else -value / 16 + 0. for value in (first(0x1041), first(0x1040)))
    clarity = first(0x100f)
    balance = first(0x1002)
    shift = note.numbers(0x100a)
    toning = tuple(_signed(value) if value is not None else 0 for value in (first(0x1049), first(0x104b)))
    priority = _PRIORITY.get(first(0x1445)) or _PRIORITY.get(first(0x1444)) if first(0x1443) is not None else None
    chosen, automatic = first(0x1403), first(0x140b)
    setting = {0x100: 100, 0x200: 230, 0x201: 400}.get(first(0x1402))
    known = lambda value: value if value in (100, 130, 170, 200, 230, 300, 400, 800) else None
    return Settings(
        film=film, toning=toning if kind in _GREY and any(toning) else None, grain=grain, chrome=_EFFECT.get(first(0x1048)), chrome_blue=_EFFECT.get(first(0x104e)),
        smooth_skin=_EFFECT.get(first(0x104a)), range=None if priority else known(chosen) or known(automatic) or setting,
        range_auto=not priority and known(chosen) is None and known(automatic) is not None, priority=priority, highlight=highlight, shadow=shadow,
        colour=None if kind in _GREY else _COLOUR.get(kind), sharpness=_SHARPNESS.get(first(0x1001)), noise=_NOISE.get(first(0x100e)),
        clarity=clarity // 1000 if clarity is not None and not clarity % 1000 and abs(clarity) <= 5000 else None,
        balance=_BALANCE.get(balance), kelvin=first(0x1005) if balance == 0xff0 else None, shift=_shift(*shift) if len(shift) == 2 else None)


def read(path):
    """`Settings`, or None. It may take a few milliseconds, and as long as the drive likes: for a worker."""
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return None
        with open(path, 'rb', buffering=0) as opened:
            file = _opened(_Reader(opened, os.fstat(opened.fileno()).st_size))
            maker, note = _quietly(_note, file, file.bytes(0, 16)) or ('', None)
            found = _of(note) if maker == 'fujifilm' else None
    except _FAILURES:
        return None
    return found if found is not None and found != Settings() else None


# ---- remembered, as in capture_info ----------------------------------------------------------------------------------------

_kept, _lock = OrderedDict(), Lock()


def cached(path):
    try:
        state = os.stat(path)
    except (OSError, ValueError):
        return None
    path, stamp = os.fspath(path), (state.st_size, state.st_mtime_ns, state.st_ino, state.st_ctime_ns)
    with _lock:
        kept = _kept.get(path)
        if kept is not None and kept[0] == stamp:
            _kept.move_to_end(path)
            return kept[1]
    found = read(path)
    with _lock:
        _kept[path] = stamp, found
        while len(_kept) > KEPT:
            _kept.popitem(last=False)
    return found


def remembered(path):
    """(whether `cached` was asked about this file, what it said last). Asks nothing of the disk: for the interface thread."""
    with _lock:
        kept = _kept.get(os.fspath(path))
    return kept is not None, None if kept is None else kept[1]


# ---- as the window shows them ------------------------------------------------------------------------------------------------

def step(value):
    """+2, 0, −1.5: with the sign the menus write."""
    if not value:
        return '0'
    return ('+' if value > 0 else '−') + f'{abs(value):g}'


def rows(found):
    """[(the menu's name, the value in parts, the menu's name in English)]: only what is known, in the order of the menu. A part is a text, or a
    word and its number."""
    if found is None:
        return []
    made = []

    def add(title, english, *parts):
        if parts and all(part is not None for part in parts):
            made.append((title, tuple(parts), english))
    add('軟片模擬', 'FILM SIMULATION', FILMS.get(found.film))
    if found.toning:
        warm, green = found.toning
        add('單色', 'MONOCHROMATIC COLOR', *((name, step(value)) for name, value in (('冷暖', warm), ('洋紅綠', green)) if value))
    add('顆粒效果', 'GRAIN EFFECT', *(found.grain or (None,)))
    add('彩色效果', 'COLOR CHROME EFFECT', found.chrome)
    add('色彩漸變特效藍色', 'COLOR CHROME FX BLUE', found.chrome_blue)
    if found.smooth_skin not in (None, OFF):
        add('光滑肌膚效果', 'SMOOTH SKIN EFFECT', found.smooth_skin)
    balance = [found.balance] if found.kelvin is None else [f'{found.kelvin} K']
    if found.balance and found.shift and any(found.shift):
        balance += ('紅', step(found.shift[0])), ('藍', step(found.shift[1]))
    add('白平衡', 'WHITE BALANCE', *balance)
    add('D範圍優先順序', 'D RANGE PRIORITY', found.priority)
    if found.range:
        add('動態範圍', 'DYNAMIC RANGE', *(('自動',) if found.range_auto else ()), f'DR{found.range}')
    if found.highlight is not None and found.shadow is not None and not found.priority:
        add('色調曲線', 'TONE CURVE', ('亮部', step(found.highlight)), ('陰影', step(found.shadow)))
    for title, english, value in (('色彩', 'COLOR', found.colour), ('銳利度', 'SHARPNESS', found.sharpness), ('高ISO降噪', 'HIGH ISO NR', found.noise),
                                  ('清晰度', 'CLARITY', found.clarity)):
        add(title, english, None if value is None else step(value))
    return made
