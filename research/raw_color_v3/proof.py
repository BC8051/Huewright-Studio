"""Private benchmark contact sheet. Only measured outputs. Never stage the resulting files in Git."""
from pathlib import Path
import argparse

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from .evaluate import private, score, PRIVATE
from .guard import weights, ablation


def sheet(source, destination, fontdir):
    result, ref, renders = private(source)
    original = renders['original']
    locked = ablation(original,[ref],weights(original))
    if result['fit']['auto'] or not np.array_equal(locked['scene22'],renders['scene22']):
        raise ValueError('Unexpected evidence or baseline')
    examples = [('原圖','截圖中的目標照片',original),
                ('現行追色','Scene 2.2，強度 1，膚色保護 0.4',renders['scene22']),
                ('原型 B　人物保護','保留現行追色，另保護人物區域',locked['repository']),
                ('原型 A　手動預覽','學習式估計，這組照片停用自動套用',renders['protected_preview'])]
    canvas=Image.new('RGB',(2040,1540),'#11191d')
    draw=ImageDraw.Draw(canvas)
    ink,muted,teal='#f5f6f3','#c0cbd0','#74dfce'

    def label(x,y,message,size=24,fill=ink,bold=False):
        font=ImageFont.truetype(str(fontdir/('NotoSansCJK-'+('Bold' if bold else 'Regular')+'.ttc')),size,index=3)
        draw.text((x,y),message,font=font,fill=fill,anchor='lt')

    def view(x,y,image,wh):
        # The metric path remains RGB16. Only the figure is quantized for viewing.
        display = Image.fromarray(np.rint(image/257).astype(np.uint8))
        canvas.paste(display.resize(wh,Image.Resampling.LANCZOS),(x,y))

    label(52,40,'TONERELAY   /   RAW + COLOR RESEARCH                                         01     /     CROSS-SCENE',23,teal,True)
    label(50,92,'森林的冷色調，會不會染到粉色假髮？',53,ink,True)
    label(52,189,'參考照的色相高度集中，和人像的亮度差距很大。原型 A 只供手動檢視，原型 B 用來單獨驗證人物保護。',26,muted)
    view(1580,30,ref,(410,251))
    label(1421,245,'森林參考照 →',22,teal,True)
    draw.line((50,309,1990,309),fill='#405158',width=2)
    for i,(title,sub,img) in enumerate(examples):
        x=50+490*i
        label(x,339,title,32,teal if i==2 else ink,True)
        label(x,393,sub,21,muted)
        view(x,439,img,(470,348))
        view(x,802,img[27:177,261:496],(470,300))
        view(x,1117,img[192:260,469:704],(470,136))
        info=score(original,img,PRIVATE)['roi']
        label(x,1284,'臉部  %.2f     假髮  %.2f     白衣  %.2f'%tuple(info[k]['p95'] for k in ['face','wig','white']),22,ink,True)
        label(x,1330,'樹葉  %.2f     牆面  %.2f'%tuple(info[k]['p95'] for k in ['leaves','wall']),22,muted)
    draw.line((50,1390,1990,1390),fill='#405158',width=2)
    label(50,1420,'上排為全圖，中排與下排為 2 倍局部放大。數字是各取樣區相對原圖的 ΔE00 第 95 百分位，愈大表示改變愈多。',24,ink)
    label(50,1471,'來源為使用者提供的截圖，假設為 sRGB。沒有指定成品，這些數字只量測色彩變化，無法判定風格準確度或完整髮絲邊界。',23,muted)
    with destination.open('xb') as f:
        canvas.save(f,format='PNG')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('input',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--fontdir',type=Path,default=Path('/usr/share/fonts/opentype/noto'))
    args=p.parse_args()
    cv2.setNumThreads(2)
    sheet(args.input,args.output,args.fontdir)
