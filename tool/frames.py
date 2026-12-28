# 看素材：把视频变成一张带秒数的截图表 + 波形，方便找时间点。用法：frames.py 视频 [开始秒 结束秒]
import os, sys
import numpy as np
from PIL import Image, ImageDraw
from common import *

def main(path, a=None, b=None):
    if not os.path.isfile(path): raise KitError(f'找不到文件：{path}')
    dur, size, has = media_info(path)
    if a is None and dur > 20 and sys.stdin.isatty():
        v = input(f'视频长 {dur:.0f} 秒。只看其中一段就输入“开始 结束”（比如 65 80），看全部直接回车：').replace('，', ' ').replace(',', ' ').split()
        if len(v) == 2: a, b = v
    val = lambda v, d: d if v in (None, '') else sec(v if ':' in str(v) else float(v)) if re.fullmatch(r'[\d:.]+', str(v)) else sec(str(v))
    a = val(a, 0.); b = min(val(b, dur), dur); L = b - a
    if L <= 0: raise KitError('结束时间要大于开始时间。')
    C, w = 6, 320; parts = []
    if size:
        h = int(w * size[1] / size[0]) // 2 * 2; N = min(60, max(12, int(L * 4))); st = L / N
        r = run_ff(['-ss', a, '-t', L, '-i', path, '-vf', f'fps={N / L:.6f}:start_time=0:round=up,scale={w}:{h}', '-frames:v', N, '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'])
        fr = np.frombuffer(r.stdout, np.uint8); fr = fr[:len(fr) // (w * h * 3) * (w * h * 3)].reshape(-1, h, w, 3)
        S = Image.new('RGB', (C * w, int(np.ceil(len(fr) / C)) * h)); d = ImageDraw.Draw(S)
        for i, f in enumerate(fr):
            x, y = i % C * w, i // C * h; S.paste(Image.fromarray(f), (x, y)); draw_text(d, (x + 8, y + h - 18), f'{a + i * st:.2f}', 26, 'lm', (255, 230, 60))
        parts.append(S)
    if has:
        x = read_audio(path, a, L, ch=1, sr=22050); W, H = C * w, 200; S = Image.new('RGB', (W, H), (24, 26, 34)); d = ImageDraw.Draw(S); m = np.abs(x).max() + 1e-6
        for i in range(W):
            s = x[int(i / W * len(x)):int((i + 1) / W * len(x)) + 1]
            if len(s): v = float(np.sqrt(np.abs(s).max() / m)) * 75; d.line([(i, 90 - v), (i, 90 + v)], fill=(90, 150, 235))
        step = next(s for s in (.1, .2, .5, 1, 2, 5, 10, 30, 60, 300) if L / s <= 24)
        for q in np.arange(np.ceil(a / step) * step, b, step): i = (q - a) / L * W; d.line([(i, 0), (i, 170)], fill=(110, 110, 110)); d.text((i + 2, 172), f'{q:.4g}', font=font(20), fill=(255, 230, 60))
        parts.append(S)
    im = Image.new('RGB', (max(p.width for p in parts), sum(p.height for p in parts))); y = 0
    for p in parts: im.paste(p, (0, y)); y += p.height
    out = os.path.splitext(path)[0] + (f'_{a:g}-{b:g}' if L < dur - .01 else '') + '_看素材.jpg'; im.save(out, quality=88)
    print(f'时长 {dur:.2f} 秒\n已生成：{out}\n图上的黄字就是秒数，直接抄进配置。想看细一点，再加开始和结束秒数。')

if __name__ == '__main__':
    try: main(*sys.argv[1:4]) if len(sys.argv) > 1 else print('把视频拖到 frames.bat 上。')
    except KitError as e: print('\n[出错了]', e)
