"""Display-referred film presets, print controls and portable look imports."""
from dataclasses import dataclass, replace
from functools import lru_cache
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
from xml.etree import ElementTree as ET
import zlib

import numpy as np

from .color import Color, GradeWheel, Match, apply_cube, build_cube, linear_to_srgb, srgb_to_linear
from .lr_profile import ALPHABET, RDF, _crs, ns
from .lut_input import CubeLook, read_cube

ASSETS = Path(__file__).with_name('assets') / 'film'
CATEGORIES = ('彩色負片', '電影底片', '正片', '黑白', '即影即有', '創意沖印', '自訂')
PAPERS = {
    'stock': '預設輸出',
    'endura': 'Kodak Portra Endura',
    'supra': 'Kodak Supra Endura',
    '2383': 'Kodak 2383 放映正片',
    'soft': '柔調相紙 · RGB 模擬',
    'warm': '暖調相紙 · RGB 模擬',
}
SPECTRAL_SOURCE = 'Spectral Film LUT · Jan Lohse · MIT'
XMP_SOURCE = 'Emulsion Presets · peva3 · MIT · XMP 色調轉譯'
LOOK_LIMIT = 28 * 1024 * 1024


@dataclass(frozen=True, eq=False)
class FilmPreset:
    key: str
    title: str
    category: str
    credit: str
    asset: str = ''
    default_paper: str = ''
    look: CubeLook | None = None
    grain: float = 0.
    grain_size: float = .40
    halation: float = 0.
    vignette: float = 0.
    # An imported .xmp whose content is slider settings only (no colour table): the translated settings, so the
    # preset can also be applied as editable sliders ("展開成滑桿") in place of one fixed look.
    settings: Color | None = None

    @property
    def expandable(self):
        return self.settings is not None

    @property
    def papers(self):
        return ('stock', 'endura', 'supra', '2383', 'soft', 'warm') if self.default_paper else ('stock', 'soft', 'warm')

    def lookup(self, paper):
        if self.look is not None:
            return self.look
        asset = self.asset
        if self.default_paper and paper in ('endura', 'supra', '2383') and paper != self.default_paper:
            asset = f'{self.key}-{paper}.npz'
        return _asset_look(asset)


def _spectral(key, title, category, *, paper='', grain=.10, halation=0.):
    return FilmPreset(key, title, category, SPECTRAL_SOURCE, key + '.npz', paper,
                      grain=grain, halation=halation)


BUILTINS = {
    preset.key: preset for preset in (
        FilmPreset('kodak2460-v1', 'Kodak 2460 Aero · Reference V1', CATEGORIES[0], '原版 64³ sRGB LUT',
                   'Kodak_2460_Aero_Reference_64_SRGB.cube'),
        FilmPreset('cinestill800t', 'CineStill 800T 風格', CATEGORIES[1], XMP_SOURCE, 'Cinestill-800T.xmp',
                   grain=.40, grain_size=.225, halation=.26, vignette=.075),
        _spectral('portra400', 'Kodak Portra 400', CATEGORIES[0], paper='endura', grain=.12),
        _spectral('gold200', 'Kodak Gold 200', CATEGORIES[0], paper='endura'),
        _spectral('ektar100', 'Kodak Ektar 100', CATEGORIES[0], paper='supra', grain=.06),
        _spectral('vision500t', 'Kodak Vision3 500T', CATEGORIES[1], paper='2383', grain=.13, halation=.07),
        _spectral('eterna500t', 'Fujifilm Eterna 500T', CATEGORIES[1], paper='2383', grain=.12),
        _spectral('provia100f', 'Fujichrome Provia 100F', CATEGORIES[2], grain=.06),
        _spectral('velvia50', 'Fujichrome Velvia 50', CATEGORIES[2], grain=.06),
        _spectral('kodachrome64', 'Kodachrome 64', CATEGORIES[2], grain=.08),
        _spectral('trix400', 'Kodak Tri-X 400', CATEGORIES[3], grain=.22),
        _spectral('portra160', 'Kodak Portra 160', CATEGORIES[0], paper='endura', grain=.08),
        _spectral('portra800', 'Kodak Portra 800', CATEGORIES[0], paper='endura', grain=.19),
        _spectral('ultramax400', 'Kodak Ultramax 400', CATEGORIES[0], paper='endura', grain=.12),
        _spectral('fuji400h', 'Fujifilm Pro 400H', CATEGORIES[0], paper='supra', grain=.12),
        _spectral('fuji_c200', 'Fujicolor C200', CATEGORIES[0], paper='endura'),
        _spectral('superia400', 'Fujifilm Superia X-TRA 400', CATEGORIES[0], paper='endura', grain=.12),
        _spectral('reala100', 'Fujifilm Superia Reala 100', CATEGORIES[0], paper='endura', grain=.08),
        _spectral('natura1600', 'Fujifilm Natura 1600', CATEGORIES[0], paper='supra', grain=.24),
        _spectral('agfa100', 'Agfa Vista 100', CATEGORIES[0], paper='endura', grain=.08),
        _spectral('vision250d', 'Kodak Vision3 250D', CATEGORIES[1], paper='2383', grain=.10),
        _spectral('vision50d', 'Kodak Vision3 50D', CATEGORIES[1], paper='2383', grain=.05),
        _spectral('vision200t', 'Kodak Vision3 200T', CATEGORIES[1], paper='2383', grain=.10),
        _spectral('eternavivid', 'Fujifilm Eterna 500T Vivid', CATEGORIES[1], paper='2383', grain=.12),
        _spectral('doublex', 'Kodak Double-X 5222', CATEGORIES[3], grain=.20),
        _spectral('fp100c', 'Fujifilm FP-100C', CATEGORIES[4], grain=.06),
        _spectral('instax', 'Fujifilm Instax Color', CATEGORIES[4], grain=.08),
        _spectral('ektachrome100d', 'Kodak Ektachrome 100D', CATEGORIES[2], grain=.06),
    )
}


def _add_emulsion_recipes():
    manifest = json.loads((ASSETS / 'emulsion.json').read_text(encoding='utf-8'))
    for asset, title, category, grain, size, vignette in manifest:
        key = 'emulsion-' + sha256(asset.encode()).hexdigest()[:20]
        BUILTINS[key] = FilmPreset(key, f'{title} · XMP', category, XMP_SOURCE, asset,
                                   grain=grain, grain_size=size, vignette=vignette)


_add_emulsion_recipes()


def _cube(title, table):
    values = np.ascontiguousarray(table, dtype=np.float32)
    low, high = np.zeros(3, np.float32), np.ones(3, np.float32)
    for array in (values, low, high):
        array.setflags(write=False)
    return CubeLook(title, values, low, high)


@lru_cache(maxsize=32)
def _asset_look(asset):
    path = ASSETS / asset
    if path.suffix == '.cube':
        return read_cube(path)
    if path.suffix == '.xmp':
        look = _read_xmp(path, balance_exposure=asset == 'Cinestill-800T.xmp')[0]
    else:
        with np.load(path, allow_pickle=False) as archive:
            look = _cube(path.stem, archive['table'].astype(np.float32) * (1 / 65535))
    return _highlight_shoulder(look, soften_midtones=asset == 'instax.npz')


def _highlight_shoulder(look, *, soften_midtones=False):
    """Keep a steep built-in look while restoring separation before an early white plateau."""
    axis = np.linspace(0, 1, 257, dtype=np.float32)
    luma = np.array((.2126, .7152, .0722), np.float32)
    ramp = look.transform(np.repeat(axis[:, None], 3, axis=1)) @ luma
    bright = np.flatnonzero(ramp >= .990)
    if not len(bright) or axis[bright[0]] >= .91:
        return look
    ceiling = float(axis[bright[0]])
    size = len(look.table)
    linear = np.linspace(0, 1, size, dtype=np.float32)
    grid = np.stack(np.meshgrid(linear, linear, linear, indexing='ij'), axis=-1)
    signal = grid @ luma
    if soften_midtones:
        x, y = (0., .24, .50, .75, 1.), (0., .23, .40, .56, ceiling)
    else:
        x, y = (0., .58, .75, 1.), (0., .58, .71, ceiling)
    # A non-unit grid is never generated for the built-in looks reaching this path.
    from .curves import evaluate_curve

    corrected = evaluate_curve(tuple(zip(x, y)), signal)
    ratio = np.divide(corrected, signal, out=np.ones_like(signal), where=signal > 1.e-6)
    return _cube(look.name, look.transform(grid * ratio[..., None]))


@lru_cache(maxsize=12)
def _printer_lights(asset_stem):
    with np.load(ASSETS / (asset_stem + '-lights.npz'), allow_pickle=False) as archive:
        return archive['delta'].astype(np.float32) * (1 / 32767)


@dataclass(frozen=True)
class Film:
    preset: FilmPreset | None = None
    amount: float = 1.
    exposure: float = 0.
    paper: str = 'stock'
    cyan: float = 0.
    magenta: float = 0.
    yellow: float = 0.
    grain: float = 0.
    grain_size: float = .40
    halation: float = 0.
    vignette: float = 0.

    @classmethod
    def for_preset(cls, preset):
        return cls(preset=preset, grain=preset.grain, grain_size=preset.grain_size,
                   halation=preset.halation, vignette=preset.vignette)

    @property
    def active(self):
        return self.preset is not None and self.amount > 0.

    @property
    def unmodified_table(self):
        return self.amount == 1 and not (self.exposure or self.cyan or self.magenta or self.yellow
                                         or self.paper in ('warm', 'soft'))

    @property
    def look(self):
        return self.preset.lookup(self.paper)

    def transform(self, rgb):
        source = rgb
        if self.exposure:
            linear = srgb_to_linear(rgb)
            gain = 2 ** self.exposure
            mapped = linear * gain / (1 + max(0, gain - 1) * linear)
            rgb = linear_to_srgb(mapped.clip(0, 1))
        look = self.look
        output = look.transform(rgb)
        filters = (self.cyan, self.magenta, self.yellow)
        if any(filters):
            if self.preset.default_paper:
                slopes = _printer_lights(look.name)
                for channel, strength in enumerate(filters):
                    if strength:
                        # Positive filtration reduces the corresponding enlarger light.
                        offset = slopes[channel, int(strength < 0)]
                        output += abs(strength) * apply_cube(rgb, offset)
            else:
                # (clipped: the table's interpolation can end a rounding step outside 0..1, an imported one far
                # outside, and a negative number to the power .7 is no number at all)
                midtone = (4 * output.clip(0, 1) * (1 - output.clip(0, 1))) ** .7
                output -= midtone * np.array(filters, dtype=np.float32) * .09
        if self.paper == 'soft':
            output += .10 * (.50 - output) * np.sqrt(4 * output.clip(0, 1) * (1 - output.clip(0, 1)))
        elif self.paper == 'warm':
            midtone = 4 * output.clip(0, 1) * (1 - output.clip(0, 1))
            output += midtone * np.array((.028, .010, -.023), dtype=np.float32)
        return source + (output.clip(0, 1) - source) * self.amount

    def apply_optics(self, optics):
        if not self.active or not (self.grain or self.halation or self.vignette):
            return optics
        grain = self.grain * self.amount
        return replace(optics, grain=min(1., optics.grain + grain),
                       grain_size=((optics.grain * optics.grain_size + grain * self.grain_size) /
                                   (optics.grain + grain)) if grain else optics.grain_size,
                       halation=min(1., optics.halation + self.halation * self.amount),
                       vignette=min(1., optics.vignette + self.vignette * self.amount))


def import_preset(path):
    path = Path(path)
    if path.stat().st_size > LOOK_LIMIT:
        raise ValueError('預設檔超過 28 MB。')
    fingerprint = sha256(path.read_bytes()).hexdigest()
    if path.suffix.lower() == '.cube':
        look = read_cube(path)
        title, credit = look.name, '自訂 · sRGB 3D LUT'
        grain = vignette = 0.
        size = .40
    elif path.suffix.lower() == '.xmp':
        look, grain, size, vignette, settings = _read_xmp(path)
        title = look.name
        credit = '自訂 · XMP 預設集（可展開成滑桿）' if settings is not None else '自訂 · XMP 色調轉譯'
    else:
        raise ValueError('請選擇 sRGB 3D .cube 或 Lightroom／Camera Raw 的 .xmp。')
    return FilmPreset('user-' + fingerprint, title[:128], CATEGORIES[-1], credit, look=look,
                      grain=grain, grain_size=size, vignette=vignette,
                      settings=settings if path.suffix.lower() == '.xmp' else None)


def preset_files(paths):
    """The .cube and .xmp files among `paths`; folders are searched (sorted, at most 2000 files)."""
    found = []
    for path in map(Path, paths):
        try:
            if path.is_dir():
                found.extend(sorted(item for item in path.rglob('*')
                                    if item.suffix.lower() in ('.cube', '.xmp') and item.is_file()))
            elif path.suffix.lower() in ('.cube', '.xmp') and path.is_file():
                found.append(path)
        except OSError:
            continue
    return tuple(dict.fromkeys(found))[:2000]


def _table_from_xmp(value, name):
    chars = {char: index for index, char in enumerate(ALPHABET)}
    encoded = ''.join(value.split())
    try:
        buffer = bytearray()
        for start in range(0, len(encoded), 5):
            block = encoded[start:start+5]
            if len(block) <= 1:
                raise ValueError
            number = sum(chars[char] * (85 ** index) for index, char in enumerate(block))
            buffer.extend(number.to_bytes(len(block) - 1, 'little'))
        declared, = struct.unpack_from('<I', buffer)
        if not 92 <= declared <= 16 + 6 * 64**3 + 28:
            raise ValueError
        decoder = zlib.decompressobj()
        binary = decoder.decompress(buffer[4:], declared + 1)
        if len(binary) != declared or not decoder.eof or decoder.unused_data:
            raise ValueError
        kind, version, dims, n = struct.unpack_from('<4I', binary)
        if (kind, version, dims) != (1, 1, 3) or not 2 <= n <= 64:
            raise ValueError
        stop = 16 + 6 * n**3
        if len(binary) != stop + 28 or struct.unpack_from('<2I', binary, stop) != (0, 1):
            raise ValueError
    except (ValueError, KeyError, OverflowError, struct.error, zlib.error) as error:
        raise ValueError('這份 XMP 的色表不是支援的 Adobe sRGB RGB 色表。') from error
    delta = np.frombuffer(binary, '<u2', 3*n**3, 16).reshape(n, n, n, 3)
    axis = ((np.arange(n) * 65535 + (n - 1) // 2) // (n - 1)).astype(np.uint16)
    identity = np.stack(np.meshgrid(axis, axis, axis, indexing='ij'), axis=-1)
    table = (identity + delta).astype(np.float32) * (1 / 65535)
    return _cube(name, table)


def _read_xmp(path, *, balance_exposure=False):
    # Reuse Huewright's Adobe exposure and point-curve mappings.
    from .adobe import _description, _native_grade

    try:
        root = ET.fromstring(path.read_bytes().strip(b'\x00 \t\r\n'))
    except ET.ParseError as error:
        raise ValueError('此 XMP 檔案無法解析。') from error

    desc = _description(root)
    settings = {}
    for element in desc.iter():
        settings.update(element.attrib)
        if element.tag.startswith(_crs('')) and element.text and not len(element):
            settings[element.tag] = element.text.strip()

    def number(key, low, high, default=0.):
        try:
            value = float(settings.get(_crs(key), default))
            return min(high, max(low, value)) if math.isfinite(value) else default
        except ValueError:
            return default

    name = desc.findtext(f'{_crs("Name")}/{ns(RDF, "Alt")}/{ns(RDF, "li")}')
    name = (name or desc.get(_crs('Name')) or path.stem)[:128]
    grade = _native_grade(desc, Color())
    if balance_exposure:
        grade = replace(grade, exposure=0., shadows=min(grade.shadows, .23))
    hsl = tuple(tuple(number(adjust + hue, -100, 100) / 100
                      for adjust in ('HueAdjustment', 'SaturationAdjustment', 'LuminanceAdjustment'))
                for hue in ('Red', 'Orange', 'Yellow', 'Green', 'Aqua', 'Blue', 'Purple', 'Magenta'))
    wheels = (
        GradeWheel(number('ColorGradeShadowHue', 0, 360, number('SplitToningShadowHue', 0, 360)),
                   number('ColorGradeShadowSat', 0, 100, number('SplitToningShadowSaturation', 0, 100)) / 100,
                   number('ColorGradeShadowLum', -100, 100) / 100),
        GradeWheel(number('ColorGradeMidtoneHue', 0, 360), number('ColorGradeMidtoneSat', 0, 100)/100,
                   number('ColorGradeMidtoneLum', -100, 100)/100),
        GradeWheel(number('ColorGradeHighlightHue', 0, 360, number('SplitToningHighlightHue', 0, 360)),
                   number('ColorGradeHighlightSat', 0, 100, number('SplitToningHighlightSaturation', 0, 100)) / 100,
                   number('ColorGradeHighlightLum', -100, 100) / 100),
        GradeWheel(number('ColorGradeGlobalHue', 0, 360), number('ColorGradeGlobalSat', 0, 100)/100,
                   number('ColorGradeGlobalLum', -100, 100)/100),
    )
    if (settings.get(_crs('ConvertToGrayscale'), '').lower() == 'true'
            or settings.get(_crs('Treatment'), '').lower() == 'black & white'):
        grade = replace(grade, saturation=-1.)
    if any(wheel.saturation or wheel.luminance for wheel in wheels):
        grade = replace(grade, wheels=wheels, blending=number('ColorGradeBlending', 0, 100, 50)/100,
                        balance=number('ColorGradeBalance', -100, 100, number('SplitToningBalance', -100, 100))/100)
    grade = replace(grade, hsl=hsl)
    fingerprint = settings.get(_crs('RGBTable'), '')
    table = settings.get(_crs('Table_' + fingerprint)) if fingerprint else None
    if fingerprint and not table:
        raise ValueError('此 XMP 引用外部色表，請匯入包含內嵌色表的版本。')
    look = _table_from_xmp(table, name) if table else None
    grain = number('GrainAmount', 0, 100)/100
    size = number('GrainSize', 0, 100, 40)/100
    vignette = -number('PostCropVignetteAmount', -100, 0)/100
    if look is None and grade == Color() and not (grain or vignette):
        raise ValueError('此 XMP 沒有可轉譯的色調設定或內嵌 sRGB 色表。')
    # Slider settings without an embedded table can be handed over as sliders; with a table the file stays one look.
    settings = grade if look is None and grade != Color() else None
    if look is None or grade != Color():
        table = build_cube(Match(lut=look) if look else None, 1., 1., 0., grade)
        look = _cube(name, table)
    return look, grain, size, vignette, settings
