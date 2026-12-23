import numpy as np, cv2, glob
from PIL import Image, ImageDraw, ImageFont
z = np.load('/home/claude/out/sheets.npz'); font = [p for p in glob.glob('/usr/share/fonts/**/*', recursive=True) if 'CJK' in p and 'Regular' in p]
F = lambda s: ImageFont.truetype(font[0], s); W, H = 300, 230
rows = [('1250', 'roof', 430, 200), ('1250', 'garden', 420, 640), ('6400', 'roof', 430, 200), ('6400', 'garden', 420, 640)]
cols = [('2.5+s40', '現在的預設'), ('luma50+s40', '現有「亮度雜訊減少」50'), ('anch85+s40', '新模型（RawNIND）85%'), ('ref', '標準答案（無雜訊原圖）')]
S = Image.new('RGB', (4*W*2+50, 60+4*(H*2+10)), (24, 24, 24)); d = ImageDraw.Draw(S)
for i, (_, t) in enumerate(cols): d.text((20+i*(W*2+10), 14), t, font=F(28), fill=(240, 240, 240))
for r, (iso, n, y, x) in enumerate(rows):
    for c, (k, _) in enumerate(cols):
        a = z[f'{iso}|{n}|{k}'][y:y+H, x:x+W]; S.paste(Image.fromarray(np.repeat(np.repeat(a, 2, 0), 2, 1)), (10+c*(W*2+10), 60+r*(H*2+10)))
    d.rectangle((10, 60+r*(H*2+10), 150, 98+r*(H*2+10)), fill=(24, 24, 24)); d.text((18, 62+r*(H*2+10)), 'ISO '+iso, font=F(24), fill=(255, 210, 90))
S.save('/home/claude/out/Huewright_AI降噪候選對照_X-T5.png'); print(S.size)
