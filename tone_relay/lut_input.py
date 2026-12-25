"""Read display-referred RGB 3D .cube look-up tables."""
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .color import apply_cube

@dataclass(frozen=True, eq=False)
class CubeLook:
    name: str
    table: np.ndarray
    low: np.ndarray
    high: np.ndarray

    @property
    def unit_range(self):
        return (self.low == 0).all() and (self.high == 1).all()

    def transform(self, rgb):
        value = (rgb - self.low) / (self.high - self.low)
        return apply_cube(value, self.table)

def _numbers(tokens, lineno):
    try:
        return np.array([float(token) for token in tokens], dtype=np.float32)
    except ValueError as error:
        raise ValueError(f'第 {lineno} 行不符合 3D .cube 格式。') from error


def read_cube(path):
    path = Path(path)
    if path.stat().st_size > 28*1024*1024:
        raise ValueError('此 .cube 檔案超過 28 MB。')
    low, high = np.zeros(3, np.float32), np.ones(3, np.float32)
    name, size, cursor, table = path.stem, None, 0, None
    # (A title or a comment in another encoding - GBK, Big5, Latin-1 - is no reason to refuse the table: the file's
    # name stands for a title that cannot be read.)
    with path.open('r', encoding='utf-8-sig', errors='replace') as f:
        for lineno, line in enumerate(f, start=1):
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            parts = line.split(maxsplit=1)
            if parts[0].upper() == 'TITLE':
                title = parts[1].strip().strip('"') if len(parts) == 2 else ''
                name = title if title and '\ufffd' not in title else name
                continue
            tokens = line.split('#', 1)[0].split()
            if not tokens:
                continue
            token = tokens[0].upper()
            if token == 'LUT_3D_SIZE' and len(tokens) == 2 and size is None:
                size = int(tokens[1]) if tokens[1].isdecimal() else 0
                if not 2 <= size <= 64:
                    raise ValueError('可載入每邊 2 到 64 格的 3D LUT。')
                table = np.empty((size ** 3,3), dtype=np.float32)
            elif token in ('DOMAIN_MIN','DOMAIN_MAX') and len(tokens) == 4:
                bound = _numbers(tokens[1:], lineno)
                if token == 'DOMAIN_MIN':
                    low = bound
                else:
                    high = bound
            elif token == 'LUT_3D_INPUT_RANGE' and len(tokens) == 3:
                low, high = (np.full(3, value, dtype=np.float32) for value in _numbers(tokens[1:], lineno))
            elif len(tokens) == 3 and table is not None and cursor < len(table):
                try:
                    table[cursor] = [float(x) for x in tokens]
                except ValueError as error:
                    raise ValueError(f'第 {lineno} 行的 RGB 節點格式不正確。') from error
                cursor += 1
            else:
                raise ValueError(f'第 {lineno} 行不符合 3D .cube 格式。')
    if table is None or cursor != len(table) or not np.isfinite(table).all():
        raise ValueError('此 .cube 的 RGB 節點缺漏或無效。')
    if not np.isfinite(low).all() or not np.isfinite(high).all() or np.any(high <= low):
        raise ValueError('此 .cube 的輸入範圍無效。')
    # The file advances red fastest, while the internal lattice is indexed RGB.
    rgb = np.ascontiguousarray(table.reshape((size,size,size,3)).transpose(2,1,0,3))
    rgb = rgb.clip(0,1)
    rgb.setflags(write=False)
    low.setflags(write=False)
    high.setflags(write=False)
    return CubeLook(name, rgb, low, high)
