"""The three figures of docs/studio/WIDE-GAMUT-3.2.md, from the maps that `lost.py --maps <folder>` left.

    python figures.py <folder with the maps> <folder for the figures>"""
import base64
from io import BytesIO
import os
from pathlib import Path
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QByteArray  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

from tone_relay import colour_spaces  # noqa: E402

BLUE, ORANGE, AQUA, INK, SOFT, GRID, AXIS = '#257de0', '#f47230', '#00b894', '#191919', '#666666', '#e7e7e7', '#c2c2c2'
FONT = "font-family='Noto Sans CJK TC, PingFang TC, Microsoft JhengHei, sans-serif'"


def text(x, y, words, size=22, colour=INK, anchor='start', weight=400):
    return f"<text x='{x}' y='{y}' font-size='{size}' fill='{colour}' text-anchor='{anchor}' font-weight='{weight}' {FONT}>{words}</text>"


def key(x, y, colour, words):
    return f"<rect x='{x}' y='{y - 17}' width='20' height='20' rx='4' fill='{colour}'/>" + text(x + 30, y, words, 22, SOFT)


def save(body, width, height, target):
    svg = f"<svg xmlns='http://www.w3.org/2000/svg' xmlns:xlink='http://www.w3.org/1999/xlink' width='{width}' height='{height}' viewBox='0 0 {width} {height}'><rect width='{width}' height='{height}' fill='#ffffff'/>{body}</svg>"
    image = QImage(width, height, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.TextAntialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    image.save(str(target), quality=88)
    print(target, os.path.getsize(target) // 1024, 'KB')


def picture(pixels, x, y, width):
    image = Image.fromarray(pixels)
    height = round(width * image.height / image.width)
    data = BytesIO()
    image.resize((width, height), Image.Resampling.LANCZOS).save(data, 'PNG')
    return f"<image x='{x}' y='{y}' width='{width}' height='{height}' xlink:href='data:image/png;base64,{base64.b64encode(data.getvalue()).decode()}'/>", height


def where(maps, target):
    body = text(40, 60, '現在被收掉的顏色，多半是「太亮」，不是「太鮮豔」', 32, weight=700)
    body += text(40, 100, '左：照片。右：同一張照片，標出收進 sRGB 後看得出差別（ΔE 大於 2）的地方。', 22, SOFT)
    body += key(40, 146, BLUE, '太亮：碰到白色的上限。換更大的色域也一樣') + key(560, 146, ORANGE, '太鮮豔：sRGB 裝不下。更大的色域留得住一部分')
    y = 176
    for name, said in (('OM-3', 'OM-3'), ('R6III-CRAW', 'R6 Mark III'), ('X-T5', 'X-T5')):
        data = np.load(maps / f'{name}.npz')
        made, bright, strong = data['made'], data['bright'], data['strong']
        shown = (made.mean(-1, keepdims=True) * .35 + 20).repeat(3, -1).astype(np.uint8)
        for mask, colour in ((bright, BLUE), (strong, ORANGE)):
            wide = mask
            if mask is strong:                      # (single pixels would vanish in the reduction)
                wide = mask | np.roll(mask, 1, 0) | np.roll(mask, 1, 1) | np.roll(mask, (1, 1), (0, 1))
            shown[wide] = [int(colour[at:at + 2], 16) for at in (1, 3, 5)]
        left, height = picture(made, 40, y, 650)
        right, _ = picture(shown, 710, y, 650)
        body += left + right + text(40, y + height + 30, said, 22, weight=600)
        body += text(710, y + height + 30, f'太亮 {100 * bright.mean():.2f}%　太鮮豔 {100 * strong.mean():.2f}%', 22)
        y += height + 56
    save(body, 1400, y, target)


def spaces(maps, target):
    """The colours that are too strong, in the diagram in which equal distances look about equal (CIE 1976 u', v')."""
    place = lambda xyz: (4 * xyz[..., 0] / (xyz @ [1, 15, 3]), 9 * xyz[..., 1] / (xyz @ [1, 15, 3]))
    left, top, side = 110, 150, 900
    at = lambda u, v: (left + u / .62 * side, top + (.62 - v) / .62 * side)
    body = text(40, 60, '裝不下的顏色落在哪裡', 32, weight=700) + text(40, 100, '灰點：11 張樣本裡「太鮮豔」的像素。三角形：各色域裝得下的範圍。有些點在圖外。', 22, SOFT)
    for step in range(0, 7):
        x, y = at(step / 10, 0)[0], at(0, step / 10)[1]
        body += f"<line x1='{x}' x2='{x}' y1='{top}' y2='{top + side}' stroke='{GRID}'/><line x1='{left}' x2='{left + side}' y1='{y}' y2='{y}' stroke='{GRID}'/>"
        body += text(x, top + side + 30, f'{step / 10:.1f}', 18, SOFT, 'middle') + text(left - 12, y + 6, f'{step / 10:.1f}', 18, SOFT, 'end')
    body += text(left + side / 2, top + side + 62, "u′（往右偏紅）", 20, SOFT, 'middle') + text(40, top - 14, "v′（往上偏黃綠）", 20, SOFT)
    to_xyz = colour_spaces.to_xyz(colour_spaces.SPACES['srgb'])
    dots, random = [], np.random.default_rng(1)
    for path in sorted(maps.glob('*.npz')):
        data = np.load(path)
        lab = data['lab'][data['strong']].astype(float)
        if len(lab):
            lab = lab[random.choice(len(lab), min(len(lab), 700), replace=False)]
            f = (lab[:, 0] + 16) / 116
            f = np.stack([f + lab[:, 1] / 500, f, f - lab[:, 2] / 200], -1)
            xyz = np.where(f > 6 / 29, f ** 3, (f - 4 / 29) * 3 * (6 / 29) ** 2) * [.95047, 1, 1.08883]
            dots.append(xyz[xyz.sum(-1) > .01])
    u, v = place(np.concatenate(dots))
    for one, two in zip(*at(u, v)):
        if left < one < left + side and top < two < top + side:
            body += f"<circle cx='{one:.1f}' cy='{two:.1f}' r='2.4' fill='{INK}' fill-opacity='.22'/>"
    names = {'srgb': ('sRGB（現在）', BLUE), 'p3': ('Display P3', ORANGE), 'adobe': ('Adobe RGB', AQUA)}
    for name in ('p3', 'adobe', 'srgb'):            # (sRGB and Adobe RGB share a side: the thinner line lies on top)
        colour, thick = names[name][1], 7 if name == 'adobe' else 3
        corners = [at(*place(np.array(column))) for column in colour_spaces.to_xyz(colour_spaces.SPACES[name]).T]
        body += f"<polygon points='{' '.join(f'{x:.1f},{y:.1f}' for x, y in corners)}' fill='none' stroke='{colour}' stroke-width='{thick}'/>"
    for index, (words, colour) in enumerate(names.values()):
        body += key(left + side + 40, top + 40 + 44 * index, colour, words)
    body += f"<circle cx='{left + side + 50}' cy='{top + 40 + 44 * 3 - 7}' r='6' fill='{INK}' fill-opacity='.45'/>" + text(left + side + 70, top + 40 + 44 * 3, '太鮮豔的像素', 22, SOFT)
    save(body, 1290, top + side + 90, target)


def flow(target):
    rows = (('RAW 解碼', 'LibRaw 輸出 ProPhoto 16 位元', '寬', '廣色域還在'), ('降噪、鏡頭校正', 'ProPhoto 線性', '寬', '廣色域還在'),
            ('色調（顯影風格）', 'raw_develop 三種風格各一段', '收', '第一次收進 sRGB：往灰色靠，直到裝得下'),
            ('照片畫面 Photo.image', 'sRGB 16 位元，之後全部用它', '窄', '人像、修復、遮罩、AI 模型都吃這個'),
            ('調色、追色、底片', '一個三維對照表，輸入輸出都是 0～1 的 sRGB', '收', '對照表外的顏色沒有定義'),
            ('打光、光暈、模糊、銳利、顆粒', '中間是浮點，最後寫回 16 位元 sRGB', '收', '最後一步夾在 0～1'),
            ('螢幕', '三處都標成 sRGB', '窄', 'P3 螢幕也只看得到 sRGB'), ('匯出', '3.2 可轉 P3、Adobe RGB', '窄', '顏色正確，但不會變多'))
    body = text(40, 60, '顏色在哪裡被收進 sRGB', 32, weight=700) + text(40, 100, '從上到下是一張 RAW 走過的路。', 22, SOFT)
    body += key(420, 100, BLUE, '廣色域還在') + key(610, 100, ORANGE, '在這裡收掉') + f"<rect x='800' y='83' width='20' height='20' rx='4' fill='{AXIS}'/>" + text(830, 100, '已經只剩 sRGB', 22, SOFT)
    y = 136
    for index, (name, how, state, said) in enumerate(rows):
        colour = {'寬': BLUE, '收': ORANGE, '窄': AXIS}[state]
        body += f"<rect x='40' y='{y}' width='1220' height='78' rx='8' fill='#f9f9f9'/><rect x='40' y='{y}' width='10' height='78' rx='4' fill='{colour}'/>"
        body += text(76, y + 34, f'{index + 1}. {name}', 24, weight=600) + text(76, y + 63, how, 19, SOFT) + text(680, y + 47, said, 22)
        y += 90
    save(body, 1300, y + 20, target)


if __name__ == '__main__':
    app = QGuiApplication(sys.argv[:1])
    given, out = map(Path, sys.argv[1:3])
    out.mkdir(parents=True, exist_ok=True)
    where(given, out / 'where.jpg')
    spaces(given, out / 'spaces.png')
    flow(out / 'flow.png')
