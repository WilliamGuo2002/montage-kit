# 找鼓点：给一首歌（或录屏），算出速度、重拍位置，并画一张带拍号的波形图
import os, sys
import numpy as np
from PIL import Image, ImageDraw
from common import *

def main(path):
    if not os.path.isfile(path): raise KitError(f'找不到文件：{path}')
    print('正在分析，稍等……'); r = analyze(path)
    d, T = r['drops'][0], r['beat']
    print(f"\n速度：{r['bpm']} BPM（一拍 {T:.4f} 秒）\n最可能的重拍：第 {d} 秒")
    if len(r['drops']) > 1: print('其他可能：' + '、'.join(f'{x} 秒' for x in r['drops'][1:]))
    if r['empty']: print('鼓点空掉的拍（适合放静音或停顿）：第 ' + '、'.join(map(str, r['empty'][:12])) + ' 拍')
    print(f"\n把这几行抄进配置的“音乐”里：\n  重拍在第几秒: {d}\n  BPM: {r['bpm']}")
    x, sr = r['x'], r['sr']; per, W, H = 12, 1800, 170; rows = int(np.ceil(r['dur'] / per))
    im = Image.new('RGB', (W, rows * H + 10), (24, 26, 34)); g = ImageDraw.Draw(im); px = W / per; mx = np.abs(x).max() + 1e-6
    for q in range(rows):
        y = q * H + 95
        for i in range(W):
            s = x[int((q * per + i / px) * sr):int((q * per + (i + 1) / px) * sr)]
            if len(s): h = float(np.abs(s).max() / mx) * 58; g.line([(i, y - h), (i, y + h)], fill=(90, 150, 235))
        for s in range(per): g.text((s * px + 2, y + 58), f'{q * per + s}s', font=font(15), fill=(150, 150, 150))
    n = int(np.floor(-d / T))
    while d + n * T < r['dur']:
        t = d + n * T
        if t >= 0:
            q = int(t // per); i = (t - q * per) * px; y = q * H + 95; c = (255, 70, 60) if n == 0 else (250, 170, 40) if n % 4 == 0 else (90, 90, 90)
            g.line([(i, y - 66), (i, y + 58)], fill=c, width=3 if n == 0 else 1)
            if n % 2 == 0 or n == 0: g.text((i + 2, y - 86), f'{n}拍', font=font(17), fill=c)
        n += 1
    out = os.path.splitext(path)[0] + '_鼓点图.png'; im.save(out); print(f'\n鼓点图：{out}\n红线是重拍（第 0 拍），橙线每 4 拍一条。')

if __name__ == '__main__':
    try: main(sys.argv[1]) if len(sys.argv) > 1 else print('把音乐文件拖到 beats.bat 上。')
    except KitError as e: print('\n[出错了]', e)
